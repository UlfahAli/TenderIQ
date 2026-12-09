import json

import pytest

from tests.fixtures.documents import EXPERIENCE, REFERENCE, make_docx, make_pdf, make_xlsx


@pytest.mark.parametrize(("filename", "make_file", "location"), [
    ("tender.pdf", make_pdf, "page:1"),
    ("tender.docx", make_docx, "paragraph:1"),
    ("tender.xlsx", make_xlsx, "sheet:Requirements!B2"),
])
def test_upload_preserves_source_location(new_case, upload, request_api, filename, make_file, location):
    case = new_case()
    saved = upload(case, filename, make_file(EXPERIENCE))
    assert saved["filename"] == filename
    assert saved["version"] == 1
    assert saved["issue"] is None
    source = request_api("GET", f"{case}/documents/{saved['id']}", "analyst").json()
    assert source["locations"] == {location: EXPERIENCE}


@pytest.mark.parametrize("filename", ["invalid.pdf", "invalid.docx", "invalid.xlsx", "unsupported.txt"])
def test_rejected_upload_leaves_no_document(new_case, upload, request_api, filename):
    case = new_case()
    upload(case, filename, b"Plain text is not a supported tender upload.", status=422)
    assert request_api("GET", case + "/documents", "customer").json() == []


def test_incomplete_extraction_requires_handling_before_first_approval(
    request_api, upload, analysis_case, assessment,
):
    case, _ = analysis_case
    request_api("POST", case + "/assessments", "analyst", status=201, json=assessment)
    request_api("POST", case + "/assessments/1/first-approval", "analyst")
    request_api("POST", case + "/assessments/1/return", "approver",
                json={"reason": "Inspect the supplementary tender document."})
    request_api("POST", case + "/actions/request-information", "manager")

    flagged = upload(case, "supplement.pdf", make_pdf(EXPERIENCE, ""))
    assert "no extractable text" in flagged["issue"]
    path = f"{case}/documents/{flagged['id']}"
    document = request_api("GET", path, "analyst").json()
    assert document["locations"] == {"page:1": EXPERIENCE}

    request_api("POST", case + "/actions/submit", "customer")
    request_api("POST", case + "/actions/start-analysis", "analyst")
    request_api("POST", case + "/assessments", "analyst", status=201, json=assessment)
    review = case + "/assessments/2/first-approval"
    blocked = request_api("POST", review, "analyst", status=409).json()
    assert "manual handling" in blocked["detail"]
    request_api("PUT", path + "/disposition", "analyst", json={"reason": "Page 2 is intentionally blank."})
    request_api("POST", review, "analyst", status=409)
    updated = request_api("POST", case + "/assessments", "analyst", status=201, json=assessment).json()
    assert updated["document_dispositions"][0]["disposition"] == "Page 2 is intentionally blank."
    request_api("POST", case + "/assessments/3/first-approval", "analyst")


def test_reference_answers_point_to_exact_source_sections():
    answers = json.loads(REFERENCE.with_name("synthetic-tender-expected.json").read_text(encoding="utf-8"))
    source_lines = REFERENCE.read_text(encoding="utf-8").splitlines()
    assert answers["fixture"] == REFERENCE.name
    for finding in answers["findings"]:
        for source in finding["sources"]:
            assert f"{source['section']} {source['excerpt']}" in source_lines
