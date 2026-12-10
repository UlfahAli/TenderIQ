from tests.conftest import synthetic_conclusion
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
from threading import Event

import pytest

from app import main
from app.store import connect, initialize
from tests.fixtures.documents import CERTIFICATE


@pytest.fixture
def saved_business_assessment(request_api, analysis_case, assessment):
    case, document = analysis_case
    profile = {
        "capabilities": "Synthetic hosting and support",
        "experience": "Two fictional council service projects",
        "certifications": "Current Cyber Essentials Plus certificate",
        "delivery_capacity": "Synthetic support team",
        "financial_suitability": "Synthetic capacity information",
        "commercial_objectives": "Assess a fictional public procurement opportunity",
    }
    confirmed = request_api("PUT", "/profile", "customer", json=profile).json()

    assessment["findings"].append({
        "kind": "requirement",
        "classification": "fact",
        "statement": CERTIFICATE,
        "explanation": "The confirmed synthetic profile records a current certificate.",
        "mandatory": True,
        "eligibility": "verified_met",
        "eligibility_rationale": "The fictional supplier holds the required certificate.",
        "citation": {"document_id": document["id"], "location": "page:1", "excerpt": CERTIFICATE},
    })
    saved = request_api("POST", case + "/assessments", "analyst", status=201, json=assessment).json()
    assert saved["profile_confirmed_at"] == confirmed["confirmed_at"]
    assert saved["eligibility"] == "requirements_met"

    return f"{case}/assessments/{saved['version']}", confirmed


@pytest.fixture
def reviewed_business_assessment(request_api, saved_business_assessment):
    review, confirmed = saved_business_assessment
    first = request_api("POST", review + "/first-approval", "analyst").json()
    assert first["state"] == "second_review"
    return review, confirmed


def change_confirmed_certification(request_api, confirmed):
    changed = {**confirmed["profile"], "certifications": "Cyber Essentials Plus certificate has expired"}
    updated = request_api("PUT", "/profile", "customer", json=changed).json()
    assert updated["profile"]["certifications"] == changed["certifications"]
    assert updated["confirmed_at"] != confirmed["confirmed_at"]


def test_second_approval_rejects_changed_company_profile(request_api, reviewed_business_assessment):
    review, confirmed = reviewed_business_assessment
    change_confirmed_certification(request_api, confirmed)

    rejected = request_api("POST", review + "/second-approval", "approver", status=409)
    assert "company profile changed" in rejected.json()["detail"].lower()


def test_release_rejects_company_profile_changed_after_both_approvals(request_api, reviewed_business_assessment):
    review, confirmed = reviewed_business_assessment
    second = request_api("POST", review + "/second-approval", "approver").json()
    assert second["state"] == "approved"
    change_confirmed_certification(request_api, confirmed)

    rejected = request_api("POST", review + "/release", "manager", status=409)
    assert "company profile changed" in rejected.json()["detail"].lower()


@pytest.mark.parametrize("field", [
    "capabilities", "experience", "certifications", "delivery_capacity",
    "financial_suitability", "commercial_objectives",
])
def test_a_change_to_any_profile_field_blocks_first_approval(request_api, saved_business_assessment, field):
    review, confirmed = saved_business_assessment
    profile = {**confirmed["profile"], field: "Substantive synthetic update"}
    updated = request_api("PUT", "/profile", "customer", json=profile).json()
    assert updated["profile_version"] != confirmed["profile_version"]
    rejected = request_api("POST", review + "/first-approval", "analyst", status=409)
    assert "company profile changed" in rejected.json()["detail"].lower()
    assert request_api("GET", review, "analyst").json()["first_by"] is None


@pytest.mark.parametrize("both_approved", [False, True], ids=["second-review", "approved"])
def test_stale_assessment_can_be_replaced_and_requires_two_new_approvals(
    request_api, analysis_case, assessment, reviewed_business_assessment, both_approved,
):
    case, _ = analysis_case
    old_review, confirmed = reviewed_business_assessment
    if both_approved:
        request_api("POST", old_review + "/second-approval", "approver")
    # Editing from these states is restricted to cases that actually need reassessment.
    request_api("POST", case + "/assessments", "analyst", status=409, json=assessment)
    change_confirmed_certification(request_api, confirmed)
    assert request_api("GET", old_review, "analyst").json()["profile_outdated"]
    current = request_api("GET", "/profile", "customer").json()
    revised = {
        **assessment, "profile_version": current["profile_version"],
        "conclusion": synthetic_conclusion("dont_bid", (1,)),
        "findings": [assessment["findings"][0], {
            **assessment["findings"][1],
            "explanation": "The certificate has expired.",
            "eligibility": "verified_failed",
            "eligibility_rationale": "The new confirmed profile records the expiry.",
        }],
    }
    # A client still displaying the old profile cannot attach its conclusions to the new one.
    request_api("POST", case + "/assessments", "analyst", status=409,
                json={**revised, "profile_version": confirmed["profile_version"]})
    saved = request_api("POST", case + "/assessments", "analyst", status=201, json=revised).json()
    assert saved["version"] == 2
    assert saved["profile_version"] == current["profile_version"]
    assert saved["eligibility"] == "not_met"
    new_review = f"{case}/assessments/{saved['version']}"
    request_api("POST", new_review + "/second-approval", "approver", status=409)
    request_api("POST", new_review + "/release", "manager", status=409)
    request_api("POST", new_review + "/first-approval", "analyst")
    request_api("POST", old_review + "/second-approval", "approver", status=409)
    request_api("POST", new_review + "/second-approval", "approver")
    request_api("POST", old_review + "/release", "manager", status=409)
    request_api("POST", new_review + "/release", "manager")

    history = request_api("GET", case + "/audit", "admin").json()
    workflow = [(event["event"], event["actor"], event["version"]) for event in history
                if event["event"] in {"assessment_saved", "second_review", "approved", "released"}]
    old_events = [("assessment_saved", "analyst", 1), ("second_review", "analyst", 1)]
    if both_approved:
        old_events.append(("approved", "approver", 1))
    assert workflow == old_events + [
        ("assessment_saved", "analyst", 2), ("second_review", "analyst", 2),
        ("approved", "approver", 2), ("released", "manager", 2),
    ]


def test_reconfirming_identical_profile_keeps_revision_and_allows_release(request_api, saved_business_assessment):
    review, confirmed = saved_business_assessment
    reconfirmed = request_api("PUT", "/profile", "customer", json=confirmed["profile"]).json()
    assert reconfirmed == confirmed
    request_api("POST", review + "/first-approval", "analyst")
    assert request_api("PUT", "/profile", "customer", json=confirmed["profile"]).json() == confirmed
    request_api("POST", review + "/second-approval", "approver")
    request_api("POST", review + "/release", "manager")


def test_released_report_audit_and_assessed_profile_survive_later_profile_change(
    request_api, analysis_case, reviewed_business_assessment,
):
    case, _ = analysis_case
    review, confirmed = reviewed_business_assessment
    request_api("POST", review + "/second-approval", "approver")
    request_api("POST", review + "/release", "manager")
    pdf = request_api("GET", case + "/reports/1/pdf", "customer").content
    history = request_api("GET", case + "/audit", "admin").json()
    change_confirmed_certification(request_api, confirmed)

    assert request_api("GET", case + "/reports/1/pdf", "customer").content == pdf
    assert request_api("GET", case + "/audit", "admin").json() == history
    released = request_api("GET", review, "analyst").json()
    assert released["profile_version"] == confirmed["profile_version"]
    assert not released["profile_outdated"]
    with closing(connect()) as db:
        snapshots = db.execute("SELECT version, body FROM assessed_profiles WHERE org = ?", ("organisation-a",)).fetchall()
    assert len(snapshots) == 1
    assert snapshots[0]["version"] == confirmed["profile_version"]
    assert json.loads(snapshots[0]["body"]) == confirmed["profile"]


def test_profile_migration_backfills_current_version_once(tmp_path, monkeypatch):
    monkeypatch.delenv("BID_DEMO_DB", raising=False)
    monkeypatch.setenv("BID_DB", str(tmp_path / "legacy.sqlite3"))
    with closing(connect()) as db, db:
        db.execute("CREATE TABLE profiles (org TEXT PRIMARY KEY, body TEXT NOT NULL, confirmed_at TEXT NOT NULL)")
        db.execute("INSERT INTO profiles VALUES (?, ?, ?)", ("organisation-a", "{}", "legacy timestamp"))
    initialize()
    with closing(connect()) as db:
        upgraded = dict(db.execute("SELECT * FROM profiles").fetchone())
    assert upgraded["version"]
    assert upgraded["body"] == "{}"
    assert upgraded["confirmed_at"] == "legacy timestamp"
    initialize()
    with closing(connect()) as db:
        assert dict(db.execute("SELECT * FROM profiles").fetchone()) == upgraded
        assert db.execute("SELECT COUNT(*) FROM assessed_profiles").fetchone()[0] == 0


def test_unreleased_legacy_assessment_requires_reassessment(request_api, saved_business_assessment):
    review, _ = saved_business_assessment
    case_id = review.split("/")[2]
    with closing(connect()) as db, db:
        db.execute(
            """UPDATE reports SET payload = json_remove(payload, '$.profile_version')
               WHERE case_id = ? AND version = 1""", (case_id,),
        )
    request_api("POST", review + "/first-approval", "analyst", status=409)
    assert request_api("GET", review, "analyst").json()["profile_outdated"]


def test_report_release_holds_write_lock_through_profile_check_and_publication(
    request_api, reviewed_business_assessment, monkeypatch,
):
    review, confirmed = reviewed_business_assessment
    request_api("POST", review + "/second-approval", "approver")
    rendering = Event()
    continue_release = Event()
    original_render = main.render_report

    def paused_render(*args):
        rendering.set()
        assert continue_release.wait(timeout=5), "Test did not resume report generation"
        return original_render(*args)

    monkeypatch.setattr(main, "render_report", paused_render)
    with ThreadPoolExecutor(max_workers=2) as workers:
        release = workers.submit(request_api, "POST", review + "/release", "manager")
        try:
            assert rendering.wait(timeout=5), "Release did not reach report generation"
            with closing(connect()) as competing_writer:
                competing_writer.execute("PRAGMA busy_timeout = 0")
                with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                    competing_writer.execute("BEGIN IMMEDIATE")
            profile_update = workers.submit(change_confirmed_certification, request_api, confirmed)
        finally:
            continue_release.set()
        assert release.result(timeout=5).json()["state"] == "released"
        profile_update.result(timeout=5)
