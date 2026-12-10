from tests.conftest import synthetic_conclusion
from contextlib import closing
from functools import partial
from io import BytesIO
import json

import pytest
from pypdf import PdfReader

from app.analysis.simulation import scripted_provider
from app.analysis.worker import process_one
from app.store import connect
from tests.fixtures.documents import REFERENCE, make_docx, make_pdf


@pytest.fixture
def draft_run(request_api, analysis_case):
    case, document = analysis_case
    runs = case + "/analysis-runs"
    run = request_api("POST", runs, "analyst", status=202,
                      json={"document_ids": [document["id"]]}).json()
    reference = json.loads(REFERENCE.with_name("synthetic-tender-expected.json").read_text())
    assert process_one(partial(scripted_provider, reference))
    path = runs + "/" + run["id"]
    current = request_api("GET", path, "analyst").json()
    assert current["status"] == "partial"
    return case, path, current


def conflict(run):
    return next((index, item) for index, item in enumerate(run["result"]["findings"])
                if item["finding"]["kind"] == "conflict")


def accept_conflict(request_api, path, run):
    index, item = conflict(run)
    request_api("POST", f"{path}/findings/{index}/review", "analyst", status=201,
                json={"action": "accept", "reason": "Private choice to retain both published dates"})
    return item["candidate_id"]


def resolution(run, gap, *, note=None):
    _, candidate = conflict(run)
    source = candidate["finding"]["evidence"][0]
    return {"severity": gap["severity"], "classification_rationale": "Material to the submission timetable",
            "investigation": "Private investigation notes", "resolution": "Private resolution notes",
            "evidence": [source], "report_note": note}


def verify_all_gaps(request_api, path, run):
    for index, item in enumerate(run["result"]["gaps"]):
        proposal = request_api("POST", f"{path}/gaps/{index}/proposal", "analyst", status=201,
                               json=resolution(run, item, note="Confirm the governing deadline before submitting.")).json()
        request_api("POST", f"{path}/gaps/{index}/verdict", "approver", status=201,
                    json={"proposal_id": proposal["id"], "action": "verify", "reason": "Private reviewer notes"})


def save_import(request_api, case, run, candidate_id, *, status=201):
    return request_api("POST", case + "/assessments", "analyst", status=status, json={
        "summary": "Human-reviewed tender assessment", "findings": [],
        "conclusion": synthetic_conclusion(),
        "analysis_run_id": run["id"], "candidate_ids": [candidate_id],
    }).json()


def test_review_preserves_original_and_rejects_unsupported_or_cross_case_citations(
    request_api, draft_run, new_case, upload, reference_pdf,
):
    case, path, run = draft_run
    index, item = conflict(run)
    endpoint = f"{path}/findings/{index}/review"
    request_api("POST", endpoint, "approver", status=403, json={"action": "accept", "reason": "Wrong staff role"})
    request_api("POST", endpoint, "outsider", status=403, json={"action": "accept", "reason": "Wrong organisation"})
    request_api("POST", endpoint, "unassigned", status=404, json={"action": "accept", "reason": "Unassigned"})
    other = new_case()
    doc = upload(other, "unrelated.pdf", reference_pdf)
    request_api("GET", f"{other}/analysis-runs/{run['id']}/reviews", "analyst", status=404)
    for action in ("investigate", "reject"):
        request_api("POST", endpoint, "analyst", status=201, json={"action": action, "reason": "Private review note"})
        save_import(request_api, case, run, item["candidate_id"], status=409)

    primary, secondary = item["finding"]["evidence"]
    edited = {"kind": "deadline", "classification": "interpretation",
              "statement": "Human correction preserves both conflicting dates.", "explanation": "Both notices apply.",
              "citation": primary, "supporting_citations": [secondary]}
    for invalid in (
        {**edited, "supporting_citations": []},
        {**edited, "classification": "fact"},
        {**edited, "supporting_citations": [{**secondary, "document_id": doc["id"]}]},
        {**edited, "supporting_citations": [{**secondary, "excerpt": "Invented quotation"}]},
        {**edited, "supporting_citations": [{**secondary, "document_version": secondary["document_version"] + 1}]},
    ):
        request_api("POST", endpoint, "analyst", status=422,
                    json={"action": "edit", "reason": "Correct description", "finding": invalid})
    request_api("POST", endpoint, "analyst", status=201,
                json={"action": "edit", "reason": "Correct description", "finding": edited})
    after = request_api("GET", path, "approver").json()["result"]["findings"][index]
    assert after["finding"] == item["finding"]
    assert after["review"]["finding"]["statement"] == edited["statement"]
    history = request_api("GET", path + "/reviews", "approver").json()
    assert [row["action"] for row in history] == ["investigate", "reject", "edit"]
    assert all(row["actor"] == "analyst" and row["created_at"] for row in history)
    request_api("GET", path + "/reviews", "customer", status=403)


def test_assisted_provenance_cannot_be_stripped_or_fabricated(
    request_api, draft_run, assessment, new_case, upload, reference_pdf,
):
    case, path, run = draft_run
    selected = accept_conflict(request_api, path, run)
    save_import(request_api, case, run, "fabricated-candidate", status=409)
    another_case = new_case()
    upload(another_case, "other-synthetic-tender.pdf", reference_pdf)
    request_api("POST", another_case + "/actions/submit", "customer")
    # An assigned analyst still cannot attach a run to a different case.
    request_api("POST", another_case + "/assessments", "analyst", status=404,
                json={"analysis_run_id": run["id"], "candidate_ids": [selected],
                      "summary": "Attempt across cases", "findings": []})
    saved = request_api("POST", case + "/assessments", "analyst", status=201, json={
        **assessment, "analysis_run_id": run["id"], "candidate_ids": [selected],
    }).json()
    assert len(saved["findings"]) == 2
    assert "analysis_origin" not in saved["findings"][0]
    assisted = saved["findings"][1]
    assert assisted["analysis_origin"]["case_id"] == run["case_id"]
    assert assisted["analysis_origin"]["run_id"] == run["id"]
    assert assisted["analysis_origin"]["candidate_id"] == selected
    assert assisted["analysis_origin"]["review_id"]
    assert assisted["citation"]["document_version"] == 1
    assert len(assisted["supporting_citations"]) == 1
    stripped = request_api("POST", case + "/assessments", "analyst", status=409, json=assessment).json()
    assert "retain its analysis provenance" in stripped["detail"]
    save_import(request_api, case, run, selected, status=201)


def test_gap_requires_evidence_and_independent_current_verdict(request_api, draft_run):
    _, path, run = draft_run
    gap = run["result"]["gaps"][0]
    proposal_path, verdict_path = f"{path}/gaps/0/proposal", f"{path}/gaps/0/verdict"
    body = resolution(run, gap)
    request_api("POST", proposal_path, "analyst", status=422, json={**body, "evidence": []})
    first = request_api("POST", proposal_path, "analyst", status=201, json=body).json()
    verdict = {"proposal_id": first["id"], "action": "verify", "reason": "Checked the source"}
    request_api("POST", verdict_path, "analyst", status=403, json=verdict)
    request_api("POST", verdict_path, "customer", status=403, json=verdict)
    denied = request_api("POST", verdict_path, "approver", status=201,
                         json={**verdict, "action": "reject", "reason": "The passage does not settle the issue"}).json()
    assert denied["actor"] == "approver"
    request_api("POST", verdict_path, "approver", status=409, json=verdict)
    second = request_api("POST", proposal_path, "analyst", status=201,
                         json={**body, "investigation": "Repeat check with the complete synthetic fixture"}).json()
    detail = request_api("GET", path, "analyst").json()["result"]["gaps"][0]
    assert detail["verdict"] is None and detail["proposal"]["id"] == second["id"]
    request_api("POST", verdict_path, "approver", status=409, json=verdict)
    request_api("POST", verdict_path, "approver", status=201, json={**verdict, "proposal_id": second["id"]})


@pytest.mark.parametrize("severity", ["critical", "unclassified"])
def test_unresolved_material_gaps_block_approval_and_release(request_api, draft_run, severity):
    case, path, run = draft_run
    candidate = accept_conflict(request_api, path, run)
    request_api("POST", f"{path}/gaps/0/proposal", "analyst", status=201,
                json={**resolution(run, run["result"]["gaps"][0]), "severity": severity})
    saved = save_import(request_api, case, run, candidate)
    review = f"{case}/assessments/{saved['version']}"
    blocked = request_api("POST", review + "/first-approval", "analyst", status=409).json()
    assert "independently verified" in blocked["detail"]
    # Exercise the separate release guard even if an invalid approved record exists.
    with closing(connect()) as db, db:
        db.execute("UPDATE cases SET state = 'approved' WHERE id = ?", (run["case_id"],))
        db.execute("UPDATE reports SET first_by = 'analyst', second_by = 'approver' WHERE case_id = ?",
                   (run["case_id"],))
    blocked = request_api("POST", review + "/release", "manager", status=409).json()
    assert "independently verified" in blocked["detail"]
    request_api("GET", case + "/reports/1/pdf", "customer", status=404)


def test_verified_resolution_and_fresh_approvals_publish_only_reviewed_content(request_api, draft_run):
    case, path, run = draft_run
    selected = accept_conflict(request_api, path, run)
    verify_all_gaps(request_api, path, run)
    saved = save_import(request_api, case, run, selected)
    review = f"{case}/assessments/{saved['version']}"
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/second-approval", "approver")
    request_api("GET", review, "customer", status=403)
    request_api("GET", case + "/reports/1/pdf", "customer", status=404)
    request_api("POST", path + "/gaps/0/proposal", "analyst", status=201,
                json=resolution(run, run["result"]["gaps"][0]))
    request_api("POST", review + "/release", "manager", status=409)
    verify_all_gaps(request_api, path, run)

    new = save_import(request_api, case, run, selected)
    assert new["version"] == 2
    updated = f"{case}/assessments/{new['version']}"
    request_api("POST", review + "/release", "manager", status=409)
    request_api("POST", updated + "/first-approval", "analyst")
    request_api("POST", updated + "/second-approval", "analyst", status=403)
    request_api("POST", updated + "/second-approval", "approver")
    request_api("POST", updated + "/release", "manager")
    pdf = request_api("GET", case + "/reports/2/pdf", "customer").content
    rendered = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(BytesIO(pdf)).pages)
    assert "12 March 2027" in rendered and "15 March 2027" in rendered
    assert "Confirm the governing deadline before submitting." in rendered
    assert "Private" not in rendered
    assert "Welsh-language support" not in rendered
    assert request_api("GET", case + "/reports/2/pdf", "customer").content == pdf
    request_api("POST", path + "/gaps/0/proposal", "analyst", status=409,
                json=resolution(run, run["result"]["gaps"][0]))
    assert request_api("GET", case + "/reports/2/pdf", "customer").content == pdf


def test_new_upload_requires_fresh_run_before_import(request_api, draft_run, assessment, upload, reference_pdf):
    case, path, run = draft_run
    candidate = accept_conflict(request_api, path, run)
    request_api("POST", case + "/assessments", "analyst", status=201, json=assessment)
    review = case + "/assessments/1"
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/return", "approver", json={"reason": "Need the latest amendment"})
    request_api("POST", case + "/actions/request-information", "manager")
    upload(case, run["documents"][0]["filename"], reference_pdf)
    request_api("POST", case + "/actions/submit", "customer")
    assert request_api("GET", path, "analyst").json()["outdated"]
    save_import(request_api, case, run, candidate, status=409)


def test_assisted_business_assessment_still_checks_company_profile_version(request_api, draft_run):
    case, path, run = draft_run
    profile = dict.fromkeys(("capabilities", "experience", "certifications", "delivery_capacity",
                             "financial_suitability", "commercial_objectives"), "Synthetic evidence")
    request_api("PUT", "/profile", "customer", json=profile)
    selected = accept_conflict(request_api, path, run)
    verify_all_gaps(request_api, path, run)
    saved = save_import(request_api, case, run, selected)
    review = f"{case}/assessments/{saved['version']}"
    request_api("POST", review + "/first-approval", "analyst")
    request_api("PUT", "/profile", "customer", json={**profile, "certifications": "Synthetic material change"})
    blocked = request_api("POST", review + "/second-approval", "approver", status=409).json()
    assert "Company profile changed" in blocked["detail"]


def test_correcting_imported_finding_after_first_approval_requires_new_version(request_api, draft_run):
    case, path, run = draft_run
    selected = accept_conflict(request_api, path, run)
    verify_all_gaps(request_api, path, run)
    saved = save_import(request_api, case, run, selected)
    review = f"{case}/assessments/{saved['version']}"
    request_api("POST", review + "/first-approval", "analyst")

    index, item = conflict(run)
    primary, secondary = item["finding"]["evidence"]
    request_api("POST", f"{path}/findings/{index}/review", "analyst", status=201, json={
        "action": "edit", "reason": "Revise the interpretation after first review",
        "finding": {
            "kind": "deadline", "classification": "interpretation", "statement": "Deadline conflict remains.",
            "explanation": "The two dates are still published in the tender pack.",
            "citation": primary, "supporting_citations": [secondary],
        },
    })
    blocked = request_api("POST", review + "/second-approval", "approver", status=409).json()
    assert "fresh approvals" in blocked["detail"]
    revised = save_import(request_api, case, run, selected)
    assert revised["version"] == 2
    assert revised["findings"][0]["statement"] == "Deadline conflict remains."
    assert request_api("GET", f"{case}/assessments/2", "approver").json()["first_by"] is None


def test_report_preserves_conflicting_deadlines_from_two_different_documents(request_api, new_case, upload):
    case = new_case(tier="professional")
    reference = json.loads(REFERENCE.with_name("synthetic-tender-expected.json").read_text())
    conflict_reference = next(item for item in reference["findings"] if item["kind"] == "deadline_conflict")
    notice, amendment = (source["excerpt"] for source in conflict_reference["sources"])
    documents = [upload(case, "notice.pdf", make_pdf(notice)),
                 upload(case, "instructions.docx", make_docx(amendment))]
    request_api("POST", case + "/actions/submit", "customer")
    runs = case + "/analysis-runs"
    queued = request_api("POST", runs, "analyst", status=202,
                         json={"document_ids": [doc["id"] for doc in documents]}).json()
    assert process_one(partial(scripted_provider, reference))
    path = f"{runs}/{queued['id']}"
    run = request_api("GET", path, "analyst").json()
    selected = accept_conflict(request_api, path, run)
    verify_all_gaps(request_api, path, run)
    saved = save_import(request_api, case, run, selected)
    review = f"{case}/assessments/{saved['version']}"
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/second-approval", "approver")
    request_api("POST", review + "/release", "manager")
    pdf = request_api("GET", case + "/reports/1/pdf", "customer").content
    rendered = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(BytesIO(pdf)).pages)
    for expected in ("notice.pdf v1", "instructions.docx v1", "page:1", "paragraph:1", notice, amendment):
        assert expected in rendered
