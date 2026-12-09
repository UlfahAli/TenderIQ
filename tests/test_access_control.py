def test_customer_cannot_list_or_read_another_organisations_case(analysis_case, request_api):
    case, document = analysis_case
    assert request_api("GET", "/cases", "outsider").json() == []
    request_api("GET", case, "outsider", status=404)
    request_api("GET", case + "/documents", "outsider", status=404)
    request_api("GET", case + "/messages", "outsider", status=404)
    request_api("GET", f"{case}/documents/{document['id']}", "customer", status=403)


def test_unassigned_staff_cannot_access_case_or_extracted_source(analysis_case, request_api):
    case, document = analysis_case
    assert request_api("GET", "/cases", "unassigned").json() == []
    request_api("GET", case, "unassigned", status=404)
    request_api("GET", f"{case}/documents/{document['id']}", "unassigned", status=404)
    request_api("GET", case, status=401)


def test_first_reviewer_cannot_self_approve_and_admin_cannot_bypass_review(first_review, request_api):
    _, review = first_review
    request_api("POST", review + "/first-approval", "approver", status=403)
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/second-approval", "analyst", status=403)
    request_api("POST", review + "/second-approval", "admin", status=403)
    request_api("POST", review + "/second-approval", "approver")


def test_released_pdf_requires_case_access_and_authentication(approved_report, request_api):
    case, review = approved_report
    request_api("POST", review + "/release", "manager")
    request_api("GET", case + "/reports/1/pdf", status=401)
    request_api("GET", case + "/reports/1/pdf", "outsider", status=404)
    request_api("GET", case + "/reports/1/pdf", "unassigned", status=404)
    request_api("GET", case + "/reports/1/pdf", "customer")
