import pytest

from app.self_service.decision import assess
from app.self_service.demo import SyntheticProvider, pdf_document, synthetic_notice
from dataclasses import replace
from tests.fixtures.milestone4_packs import write_packs
from tests.test_self_service import BASE, customer
from tests.test_self_service_packs import files, run_synthetic

CERT = "cyber_essentials_plus"
LICENCE = "waste_carrier_licence"
CURRENT_CERT = {"status": "held", "expires_on": "2027-12-31"}


@pytest.mark.parametrize(("slug", "credentials", "decision", "expected"), [
    ("eligible-bid", {CERT: CURRENT_CERT, LICENCE: {"status": "held", "expires_on": "2027-08-31"}},
     "bid", {"page:1": {"company_reported_current"}}),
    ("commencement-licence", {LICENCE: {"status": "not_held"}}, "check_first",
     {"page:1": {"potentially_remediable"}}),
    ("renewal-pending", {CERT: {"status": "renewal_pending"}}, "check_first",
     {"page:1": {"unknown"}}),
    ("mixed-format", {CERT: CURRENT_CERT, LICENCE: {"status": "not_held"}}, "check_first",
     {"page:3": {"unknown"}, "paragraph:1": {"potentially_remediable"},
      "sheet:Requirements!B2": {"company_reported_current"}}),
])
def test_new_reference_packs(customer, tmp_path, slug, credentials, decision, expected):
    client, auth = customer
    write_packs(tmp_path)
    assert client.put(BASE + "/company", headers=auth, json={"keywords": [], "credentials": credentials}).status_code == 200
    documents = [(path.name, path.read_bytes()) for path in sorted((tmp_path / slug).iterdir())]
    upload = client.post(BASE + "/tender-packs", headers=auth, files=files(*documents))
    assert upload.status_code == 202
    assert run_synthetic(tmp_path)
    item = client.get(BASE + "/opportunities/" + upload.json()["id"], headers=auth).json()
    result = item["assessment"]
    assert result["decision"] == decision
    assert result["deadline"] == "2027-03-12T12:00:00+00:00"
    observed = {}
    for requirement in result["mandatory"]:
        observed.setdefault(requirement["citations"][0]["location"], set()).add(requirement["company_status"])
    assert observed == expected
    if slug == "renewal-pending":
        assert result["mandatory"][0]["compliance_reason"] == "renewal_pending"


@pytest.mark.parametrize(("clause", "entry", "decision", "reason"), [
    ("at award on 2027-04-01.", {"status": "not_held"}, "check_first", "not_held"),
    ("at award on 2027-04-01.", {"status": "held", "expires_on": "2027-03-31"}, "check_first", "expires_before_required_date"),
    ("at award on 2027-04-01.", {"status": "held", "expires_on": "2027-05-01"}, "bid", "valid_through_required_date"),
    ("at award.", {"status": "held", "expires_on": "2027-05-01"}, "check_first", "required_date_unknown"),
    ("at submission.", {}, "check_first", "missing_supplier_evidence"),
    ("at submission.", {"status": "held", "expires_on": "2020-11-30"}, "dont_bid", "expired"),
    ("at submission.", {"status": "not_held"}, "dont_bid", "not_held"),
])
def test_submission_and_award_checks(clause, entry, decision, reason):
    notice = synthetic_notice()
    document = pdf_document("test", 1, "ITT.pdf", [
        "Submission deadline: 2027-03-12T12:00:00+00:00",
        f"Mandatory certification: Hold current Cyber Essentials Plus {clause}",
    ])
    result = assess(replace(notice, deadline="2027-03-12T12:00:00+00:00", documents=(document,)),
                    {"keywords": [], "credentials": {CERT: entry} if entry else {}}, SyntheticProvider())
    assert result["decision"] == decision
    assert result["mandatory"][0]["compliance_reason"] == reason
