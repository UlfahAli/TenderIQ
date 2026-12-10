from dataclasses import replace
from datetime import date, timedelta
import json

from fastapi.testclient import TestClient
import pytest

from app.analysis.provider import FakeAnalysisProvider
from app.analysis.sources import prepare_sources
from app.self_service.api import app
from app.self_service.decision import assess
from app.self_service.demo import KEY, SyntheticProvider, synthetic_notice
from app.self_service.source import HOST, PACKAGES, SourceError, fetch_recent, from_release
from app.self_service.store import ingest, transaction
from app.store import token_hash

BASE = "/api/self-service"
PROFILE = {"keywords": ["cloud"], "credentials": {}}


@pytest.fixture
def customer(tmp_path, monkeypatch):
    monkeypatch.setenv("TENDERIQ_SELF_SERVICE_DB", str(tmp_path / "self-service.sqlite3"))
    monkeypatch.setenv("TENDERIQ_SELF_SERVICE_DEMO", "1")
    with TestClient(app) as client:
        def login():
            token = client.post(BASE + "/demo-session").json()["token"]
            return {"Authorization": f"Bearer {token}"}
        yield client, login()


def test_auth_discover_and_source_backed_document_assessment(customer):
    client, auth = customer
    assert client.get(BASE + "/workspace").status_code == 401
    assert client.get(BASE + "/workspace", headers=auth).json()["discover"][0]["id"] == KEY
    item = client.get(BASE + "/opportunities/" + KEY, headers=auth).json()
    assessment = item["assessment"]
    assert assessment["coverage"] == "document_assessment"
    assert assessment["decision"] == "check_first"
    assert assessment["deadline"]
    assert {item["company_status"] for item in assessment["mandatory"]} == {"unknown", "company_reported_current"}
    assert assessment["mandatory"][0]["citations"][0]["location"] == "page:1"
    assert assessment["findings"][-1]["kind"] == "risk"


def test_company_evidence_reused_and_mandatory_failure_overrides_match(customer):
    client, auth = customer
    credentials = {"waste_carrier_licence": {"status": "not_held"}}
    company = {**PROFILE, "credentials": credentials}
    updated = client.put(BASE + "/company", json=company, headers=auth).json()
    assert client.put(BASE + "/company", json=company, headers=auth).json()["version"] == updated["version"]
    item = client.get(BASE + "/opportunities/" + KEY, headers=auth).json()
    assert item["assessment"]["decision"] == "dont_bid"
    assert item["matched"] == ["cloud"]
    expiry = (date.today() - timedelta(days=1)).isoformat()
    credentials["waste_carrier_licence"] = {"status": "held", "expires_on": expiry}
    client.put(BASE + "/company", json=company, headers=auth)
    result = client.get(BASE + "/opportunities/" + KEY, headers=auth).json()["assessment"]
    assert result["decision"] == "dont_bid"
    assert result["mandatory"][1]["company_status"] == "company_reported_failure"


def test_matching_company_records_allow_suggested_bid_but_are_not_verified(customer):
    client, auth = customer
    entry = {"status": "held", "expires_on": (date.today() + timedelta(days=365)).isoformat()}
    credentials = dict.fromkeys(("cyber_essentials_plus", "waste_carrier_licence"), entry)
    assert client.put(BASE + "/company", json={**PROFILE, "credentials": credentials}, headers=auth).status_code == 200
    result = client.get(BASE + "/opportunities/" + KEY, headers=auth).json()["assessment"]
    assert result["decision"] == "bid"
    assert {finding["company_status"] for finding in result["mandatory"]} == {"company_reported_current"}


def test_deadline_conflict_withholds_single_deadline():
    result = assess(synthetic_notice(conflict=True), PROFILE, SyntheticProvider())
    assert result["decision"] == "check_first"
    assert result["deadline"] is None and len(result["deadline_options"]) == 2
    assert result["coverage"] == "partial"
    assert "disagree" in result["reason"]


def test_invalid_or_fabricated_provider_response_cannot_support_bid():
    notice = synthetic_notice()
    raw = SyntheticProvider().extract(prepare_sources(notice.documents))
    fabricated = json.loads(raw)
    fabricated["findings"][1]["evidence"][0]["excerpt"] = "Fabricated source quotation"
    for response in (b"invalid", json.dumps(fabricated).encode()):
        result = assess(notice, PROFILE, FakeAnalysisProvider(response))
        assert result["decision"] == "check_first"
        assert result["limitations"]
        assert not any("Fabricated" in ref["excerpt"] for item in result["findings"] for ref in item["citations"])


def test_amendment_updates_document_and_delivers_one_isolated_notification(customer):
    client, auth = customer
    before = client.get(BASE + "/opportunities/" + KEY, headers=auth).json()
    for _ in range(2):
        assert client.post(BASE + "/demo-amendment", headers=auth).status_code == 200
    after = client.get(BASE + "/opportunities/" + KEY, headers=auth).json()
    assert before["assessment"]["deadline"] != after["assessment"]["deadline"]
    assert after["assessment"]["mandatory"][0]["citations"][0]["document_version"] == 2
    alerts = client.get(BASE + "/workspace", headers=auth).json()["notifications"]
    assert len(alerts) == 1 and "deadline changed" in alerts[0]["message"]
    endpoint = BASE + f'/notifications/{KEY}/{alerts[0]["release_id"]}/read'
    with transaction(write=True) as db:
        db.execute("INSERT INTO customers VALUES (?, ?, ?)", ("other", "isolated org", token_hash("other-test-token")))
        assert db.execute("SELECT count(*) FROM opportunity_revision WHERE opportunity = ?", (KEY,)).fetchone()[0] == 2
        assert db.execute("SELECT count(*) FROM self_service_audit WHERE event = 'notification_created'").fetchone()[0] == 1
    other = {"Authorization": "Bearer other-test-token"}
    assert client.get(BASE + "/workspace", headers=other).json()["notifications"] == []
    assert client.get(BASE + "/opportunities/" + KEY, headers=other).status_code == 404
    assert client.post(endpoint, headers=other).status_code == 404
    assert client.post(BASE + "/demo-amendment", headers=other).status_code == 404
    assert client.post(endpoint, headers=auth).json() == {"read": True}
    assert client.get(BASE + "/workspace", headers=auth).json()["notifications"][0]["read_at"]


def official_release():
    return {"ocid": "ocds-test-westmere", "id": "123456-2026", "date": "2026-12-01T09:00:00Z", "tag": ["tender"],
            "tender": {"title": "Cloud services", "status": "active", "tenderPeriod": {"endDate": "2099-01-02T12:00:00Z"},
                       "documents": [{"url": "https://buyer.example/pack.pdf"}]}}


def test_public_notice_without_tender_pack_remains_preliminary(customer):
    notice = from_release(official_release(), fetch=lambda _: pytest.fail("Non-official link fetched"))
    assert notice.url == f"https://{HOST}/Notice/123456-2026"
    with transaction(write=True) as db:
        assert ingest(db, notice)
    client, auth = customer
    result = client.get(BASE + f"/opportunities/{notice.key}", headers=auth).json()
    assert result["assessment"]["coverage"] == "preliminary"
    assert result["assessment"]["decision"] == "check_first"
    assert result["assessment"]["findings"] == []


def test_document_revision_with_same_deadline_alerts_only_once(customer):
    original = synthetic_notice()
    changed = synthetic_notice(2, original)
    changed = replace(changed, deadline=original.deadline, amended=False)
    with transaction(write=True) as db:
        assert ingest(db, changed)
        assert not ingest(db, changed)
        assert not ingest(db, original)
    client, auth = customer
    alerts = client.get(BASE + "/workspace", headers=auth).json()["notifications"]
    assert len(alerts) == 1
    assert "amendment" in alerts[0]["message"]


def test_official_package_cursor_remains_on_supported_endpoint():
    calls = []
    next_page = f"https://{HOST}{PACKAGES}?cursor=test"

    def fixture(url):
        calls.append(url)
        assert url.startswith(f"https://{HOST}{PACKAGES}")
        if url == next_page:
            return json.dumps({"releases": [], "links": {}})
        return json.dumps({"releases": [official_release()], "links": {"next": next_page}})

    assert len(fetch_recent(fixture)) == 1 and len(calls) == 2
    with pytest.raises(SourceError):
        fetch_recent(lambda _: json.dumps({"releases": [], "links": {"next": "https://buyer.example/api"}}))


def test_demo_example_remains_accessible_after_matching_keywords_change(customer):
    client, headers = customer
    response = client.put(BASE + "/company", headers=headers, json={"keywords": ["arboriculture"], "credentials": {}})
    assert response.status_code == 200
    assert client.get(BASE + "/opportunities/synthetic-westmere", headers=headers).status_code == 200


def test_buyer_metadata_is_read_from_the_published_release():
    from app.self_service.source import from_release
    release = {
        "id": "123456-2026", "ocid": "ocds-example", "date": "2026-12-01T00:00:00Z",
        "buyer": {"name": "Example Council"},
        "tender": {"title": "Cloud services", "status": "active"},
    }
    assert from_release(release, load_documents=False).buyer == "Example Council"
    del release["buyer"]
    assert from_release(release, load_documents=False).buyer is None
