from io import BytesIO

from pypdf import PdfReader

from tests.fixtures.documents import EXPERIENCE


def test_customer_cannot_download_unreleased_pdf(first_review, request_api):
    case, review = first_review
    request_api("GET", review, "customer", status=403)
    request_api("GET", case + "/reports/1/pdf", "customer", status=404)
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/second-approval", "approver")
    assert request_api("GET", case + "/reports", "customer").json() == []
    request_api("GET", case + "/reports/1/pdf", "customer", status=404)


def test_release_generates_pdf_from_approved_findings(approved_report, request_api, assessment):
    case, review = approved_report
    request_api("POST", review + "/release", "manager")
    report = request_api("GET", case + "/reports/1/pdf", "customer")
    assert report.headers["content-type"] == "application/pdf"
    assert report.headers["cache-control"] == "no-store"
    assert report.content.startswith(b"%PDF-")
    rendered = " ".join(" ".join(page.extract_text().split()) for page in PdfReader(BytesIO(report.content)).pages)
    assert assessment["summary"] in rendered
    assert EXPERIENCE in rendered
    assert "synthetic-tender.pdf" in rendered
    assert "The customer retains the final bidding decision." in rendered
    reports = request_api("GET", case + "/reports", "customer").json()
    assert [item["version"] for item in reports] == [1]


def test_audit_records_reviewers_and_release_in_order(approved_report, request_api):
    case, review = approved_report
    request_api("POST", review + "/release", "manager")
    request_api("GET", case + "/audit", "customer", status=403)
    history = request_api("GET", case + "/audit", "admin").json()
    reviewed = [(item["event"], item["actor"], item["version"]) for item in history
                if item["event"] in {"second_review", "approved", "released"}]
    assert reviewed == [("second_review", "analyst", 1), ("approved", "approver", 1), ("released", "manager", 1)]


def test_named_human_contact_can_exchange_messages_with_customer(analysis_case, request_api):
    case, _ = analysis_case
    assert request_api("GET", case, "customer").json()["relationship_manager_name"] == "manager"
    messages = [("manager", "Please clarify the certificate expiry date."),
                ("customer", "The fictional certificate has expired.")]
    for role, body in messages:
        request_api("POST", case + "/messages", role, json={"body": body}, status=201)
    thread = request_api("GET", case + "/messages", "customer").json()
    assert [(item["author_name"], item["body"]) for item in thread] == messages
