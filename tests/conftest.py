from contextlib import closing
import secrets

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import connect, token_hash
from tests.fixtures.documents import EXPERIENCE, REFERENCE, make_pdf

ACCOUNTS = {
    "customer": ("customer", "organisation-a"),
    "outsider": ("customer", "organisation-b"),
    "manager": ("relationship_manager", "staff"),
    "analyst": ("analyst", "staff"),
    "unassigned": ("analyst", "staff"),
    "approver": ("approver", "staff"),
    "admin": ("administrator", "staff"),
}


@pytest.fixture
def request_api(tmp_path, monkeypatch):
    monkeypatch.delenv("BID_DEMO_DB", raising=False)
    monkeypatch.setenv("BID_DB", str(tmp_path / "test.sqlite3"))
    tokens = {actor: secrets.token_urlsafe(32) for actor in ACCOUNTS}

    with TestClient(app) as client:
        with closing(connect()) as db, db:
            db.executemany(
                "INSERT INTO users (id, name, org, role, token_hash) VALUES (?, ?, ?, ?, ?)",
                [(actor, actor, org, role, token_hash(tokens[actor]))
                 for actor, (role, org) in ACCOUNTS.items()],
            )

        def request(method, path, actor=None, *, status=200, **kwargs):
            headers = {"Authorization": f"Bearer {tokens[actor]}"} if actor else {}
            response = client.request(method, f"/api/v1{path}", headers=headers, **kwargs)
            assert response.status_code == status, f"{method} {path}: {response.text[:300]}"
            return response

        yield request


@pytest.fixture
def new_case(request_api):
    def create(*, tier="business", assigned=True):
        case = request_api("POST", "/cases", "customer", status=201,
                           json={"title": "Synthetic council procurement", "tier": tier}).json()
        path = f"/cases/{case['id']}"
        if assigned:
            request_api("PUT", path + "/assignment", "admin",
                        json={"relationship_manager": "manager", "analyst": "analyst",
                              "approver": "approver", "due_date": "2027-03-19"})
        return path

    return create


@pytest.fixture
def upload(request_api):
    def send(case, filename, content, *, status=201):
        return request_api("POST", case + "/documents", "customer", status=status,
                           files={"file": (filename, content, "application/octet-stream")}).json()

    return send


@pytest.fixture
def reference_pdf():
    return make_pdf(REFERENCE.read_text(encoding="utf-8"))


@pytest.fixture
def analysis_case(new_case, upload, request_api, reference_pdf):
    case = new_case()
    document = upload(case, "synthetic-tender.pdf", reference_pdf)
    request_api("POST", case + "/actions/submit", "customer")
    request_api("POST", case + "/actions/start-analysis", "analyst")
    return case, document


def synthetic_conclusion(decision="check_first", indices=(0,)):
    return {"decision": decision, "reasons": "The cited finding informs this recommendation.",
            "limitations": "This is a synthetic tender.",
            "next_actions": ["Check the supporting evidence."], "confirmed": True,
            "evidence_indices": list(indices)}


@pytest.fixture
def assessment(analysis_case):
    _, document = analysis_case
    return {
        "conclusion": synthetic_conclusion(),
        "summary": "Confirm the governing submission deadline with the buyer.",
        "findings": [{
            "kind": "requirement",
            "classification": "fact",
            "statement": EXPERIENCE,
            "explanation": "The analyst checked section 2.3 of the synthetic tender.",
            "citation": {"document_id": document["id"], "location": "page:1", "excerpt": EXPERIENCE},
        }],
    }


@pytest.fixture
def first_review(request_api, analysis_case, assessment):
    case, _ = analysis_case
    version = request_api("POST", case + "/assessments", "analyst", status=201, json=assessment).json()
    return case, f"{case}/assessments/{version['version']}"


@pytest.fixture
def approved_report(request_api, first_review):
    case, review = first_review
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/second-approval", "approver")
    return case, review
