def test_customer_can_submit_and_analyst_can_retry_same_case(new_case, upload, reference_pdf, request_api):
    case = new_case()
    request_api("POST", case + "/actions/submit", "customer", status=409)
    upload(case, "tender.pdf", reference_pdf)
    assert request_api("POST", case + "/actions/submit", "customer").json()["state"] == "submitted"
    assert request_api("POST", case + "/actions/start-analysis", "analyst").json()["state"] == "analysing"
    assert request_api("POST", case + "/actions/fail-analysis", "analyst").json()["state"] == "analysis_failed"
    request_api("POST", case + "/actions/start-analysis", "analyst")
    listed = request_api("GET", "/cases", "customer").json()
    assert [item["id"] for item in listed] == [case.rsplit("/", 1)[-1]]
    assert listed[0]["state"] == "in_progress"


def test_reviews_are_ordered_independent_and_cannot_be_repeated(first_review, request_api):
    case, review = first_review
    request_api("POST", review + "/second-approval", "approver", status=409)
    assert request_api("POST", review + "/first-approval", "analyst").json()["state"] == "second_review"
    request_api("POST", review + "/first-approval", "analyst", status=409)
    assert request_api("POST", review + "/second-approval", "approver").json()["state"] == "approved"
    request_api("POST", review + "/second-approval", "approver", status=409)
    review_data = request_api("GET", review, "approver").json()
    assert review_data["first_by"] == "analyst"
    assert review_data["second_by"] == "approver"
    assert request_api("GET", case, "customer").json()["state"] == "in_progress"


def test_return_requires_new_version_and_old_version_cannot_be_approved(first_review, request_api, assessment):
    case, old_review = first_review
    request_api("POST", old_review + "/first-approval", "analyst")
    returned = request_api("POST", old_review + "/return", "approver",
                           json={"reason": "Clarify the deadline conflict."}).json()
    assert returned["state"] == "returned_for_correction"
    request_api("POST", old_review + "/second-approval", "approver", status=409)

    revised = {**assessment, "summary": "Ask the buyer to confirm both published deadlines."}
    saved = request_api("POST", case + "/assessments", "analyst", json=revised, status=201).json()
    assert saved["version"] == 2
    request_api("POST", old_review + "/first-approval", "analyst", status=409)
    new_review = f"{case}/assessments/2"
    request_api("POST", new_review + "/first-approval", "analyst")
    request_api("POST", old_review + "/second-approval", "approver", status=409)
    request_api("POST", new_review + "/second-approval", "approver")
    request_api("POST", old_review + "/release", "manager", status=409)
    prior = request_api("GET", old_review, "analyst").json()
    assert prior["return_reason"] == "Clarify the deadline conflict."
    assert prior["summary"] == assessment["summary"]


def test_report_cannot_be_released_until_both_reviews_finish(first_review, request_api):
    _, review = first_review
    request_api("POST", review + "/release", "manager", status=409)
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/release", "manager", status=409)
    request_api("POST", review + "/second-approval", "approver")
    request_api("POST", review + "/release", "admin", status=403)
    assert request_api("POST", review + "/release", "manager").json()["state"] == "released"
