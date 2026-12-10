from functools import partial
from io import BytesIO
import json

import pytest
from pypdf import PdfReader

from tests.conftest import synthetic_conclusion
from tests.fixtures.documents import EXPERIENCE
from app.analysis.simulation import scripted_provider
from app.analysis.worker import process_one
from tests.test_analysis_review import accept_conflict, save_import, verify_all_gaps
from tests.fixtures.documents import REFERENCE


@pytest.mark.parametrize("decision", ["bid", "dont_bid"])
def test_business_unknown_eligibility_requires_check_first(request_api, analysis_case, assessment, decision):
    case, _ = analysis_case
    assessment["conclusion"] = synthetic_conclusion(decision)
    error = request_api("POST", case + "/assessments", "analyst", json=assessment, status=422).json()
    assert "until mandatory supplier eligibility has been verified" in error["detail"]
    assessment["conclusion"] = synthetic_conclusion()
    saved = request_api("POST", case + "/assessments", "analyst", json=assessment, status=201).json()
    assert saved["eligibility"] == "insufficient_evidence"
    assert saved["conclusion"]["decision"] == "check_first"


def test_professional_conclusion_and_criteria_reach_pdf(new_case, upload, request_api, reference_pdf):
    case = new_case(tier="professional")
    document = upload(case, "synthetic-tender.pdf", reference_pdf)
    request_api("POST", case + "/actions/submit", "customer")
    request_api("POST", case + "/actions/start-analysis", "analyst")
    finding = {"kind": "evaluation", "classification": "interpretation",
               "statement": "Experience quality", "explanation": "Synthetic scenario for layout",
               "evaluation_weight": 60, "citation": {
                   "document_id": document["id"], "location": "page:1", "excerpt": EXPERIENCE,
               }}
    saved = request_api("POST", case + "/assessments", "analyst", status=201, json={
        "summary": "Review the opportunity.", "conclusion": synthetic_conclusion("bid"), "findings": [finding],
    }).json()
    assert saved["eligibility"] is None
    assert saved["conclusion"]["finding_ids"] == [saved["findings"][0]["id"]]
    review = case + "/assessments/1"
    request_api("GET", case + "/review-readiness", "customer", status=403)
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/second-approval", "approver")
    assert request_api("GET", case + "/review-readiness", "manager").json()["release_ready"]
    request_api("POST", review + "/release", "manager")
    report = request_api("GET", case + "/reports/1/pdf", "customer")
    rendered = " ".join(page.extract_text() for page in PdfReader(BytesIO(report.content)).pages)
    assert "Bid" in rendered and "TenderIQ" in rendered and "60%" in rendered
    assert "Supplier eligibility has not been verified." in rendered
    assert "Check the supporting evidence." in rendered


@pytest.mark.parametrize("unconfirmed", [None, {**synthetic_conclusion(), "confirmed": False}])
def test_unconfirmed_conclusion_blocks_progress(request_api, analysis_case, assessment, unconfirmed):
    case, _ = analysis_case
    assessment["conclusion"] = unconfirmed
    request_api("POST", case + "/assessments", "analyst", status=201, json=assessment)
    reason = request_api("POST", case + "/assessments/1/first-approval", "analyst", status=409).json()
    assert "confirm a conclusion" in reason["detail"]
    assert not request_api("GET", case + "/review-readiness", "manager").json()["release_ready"]
    request_api("GET", case + "/reports/1/pdf", "customer", status=404)


def test_awaiting_customer_blocks_save_but_preserves_verified_reviews(request_api, new_case, upload, reference_pdf):
    case = new_case()
    doc = upload(case, "synthetic-tender.pdf", reference_pdf)
    request_api("POST", case + "/actions/submit", "customer")
    runs = case + "/analysis-runs"
    queued = request_api("POST", runs, "analyst", status=202, json={"document_ids": [doc["id"]]}).json()
    fixture = json.loads(REFERENCE.with_name("synthetic-tender-expected.json").read_text())
    assert process_one(partial(scripted_provider, fixture))
    path = runs + "/" + queued["id"]
    run = request_api("GET", path, "analyst").json()
    candidate = accept_conflict(request_api, path, run)
    request_api("POST", case + "/actions/request-information", "manager")
    verify_all_gaps(request_api, path, run)
    blocked = save_import(request_api, case, run, candidate, status=409)
    assert "resubmit the tender" in blocked["detail"]
    request_api("POST", case + "/actions/submit", "analyst", status=403)
    request_api("POST", case + "/actions/submit", "customer")
    saved = save_import(request_api, case, run, candidate)
    assert all(item["resolved"] for item in saved["analysis"]["gaps"])
    assert saved["findings"][0]["supporting_citations"]
    request_api("POST", case + "/assessments/1/first-approval", "analyst")


def test_review_effort_is_separate_and_internal(request_api, analysis_case):
    case, _ = analysis_case
    path = case + "/review-time"
    evidence = {"activity": "evidence_verification", "seconds": 45}
    request_api("POST", path, "customer", status=403, json=evidence)
    request_api("POST", path, "unassigned", status=404, json=evidence)
    request_api("POST", path, "approver", status=403, json=evidence)
    request_api("POST", path, "analyst", status=201, json=evidence)
    request_api("POST", path, "analyst", status=201, json={**evidence, "seconds": 15})
    request_api("POST", path, "approver", status=201, json={"activity": "independent_review", "seconds": 90})
    request_api("GET", path, "customer", status=403)
    logged = request_api("GET", path, "manager").json()
    assert {(item["actor"], item["seconds"]) for item in logged} == {("analyst", 60), ("approver", 90)}


def test_business_can_record_company_evidence_without_reentering_tender_citation(
    request_api, analysis_case,
):
    case, doc = analysis_case
    runs = case + "/analysis-runs"
    run = request_api("POST", runs, "analyst", status=202, json={"document_ids": [doc["id"]]}).json()
    reference = json.loads(REFERENCE.with_name("synthetic-tender-expected.json").read_text())
    assert process_one(partial(scripted_provider, reference))
    endpoint = runs + "/" + run["id"]
    detail = request_api("GET", endpoint, "analyst").json()
    index, candidate = next((index, item) for index, item in enumerate(detail["result"]["findings"])
                            if item["finding"]["kind"] == "mandatory_requirement")
    request_api("POST", f"{endpoint}/findings/{index}/review", "analyst", status=201,
                json={"action": "accept", "reason": "Tender wording confirmed."})
    candidate_id = candidate["candidate_id"]
    body = {"summary": "Company check on a source-backed requirement.", "findings": [],
            "analysis_run_id": run["id"], "candidate_ids": [candidate_id],
            "conclusion": synthetic_conclusion("dont_bid"),
            "eligibility_checks": {candidate_id: {
                "status": "verified_failed", "evidence": "Verified synthetic supplier record confirms the gap.",
            }}}
    request_api("POST", case + "/assessments", "analyst", status=422, json=body)
    profile = request_api("PUT", "/profile", "customer", json={
        "capabilities": "Synthetic service", "experience": "Synthetic experience",
        "certifications": "Required certification is not held", "delivery_capacity": "Small support team",
        "financial_suitability": "Synthetic budget", "commercial_objectives": "Synthetic assessment",
    }).json()
    result = request_api("POST", case + "/assessments", "analyst", status=201,
                         json={**body, "profile_version": profile["profile_version"]}).json()
    assert result["eligibility"] == "not_met"
    assert result["findings"][0]["analysis_origin"]["candidate_id"] == candidate_id
    assert result["findings"][0]["citation"]["document_id"] == doc["id"]
    request_api("POST", case + "/assessments/1/first-approval", "analyst", status=409)
