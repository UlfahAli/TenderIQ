from contextlib import closing
from functools import partial
import json
from time import monotonic, sleep, time

import pytest
from fastapi.testclient import TestClient

from app.analysis.provider import FakeAnalysisProvider
from app.analysis.runs import claim_run, finish_run
from app.analysis.simulation import scripted_provider
from app.analysis.worker import TransientProviderError, process_one
from app.main import app
from app.store import connect
from tests.fixtures.documents import REFERENCE, make_pdf


@pytest.fixture
def analysis_queue(request_api, analysis_case):
    case, document = analysis_case
    return f"{case}/analysis-runs", document


@pytest.fixture
def enqueue(request_api, analysis_queue):
    path, document = analysis_queue

    def start():
        return request_api("POST", path, "analyst", status=202,
                           json={"document_ids": [document["id"]]}).json()

    return start


@pytest.fixture
def reference_provider():
    expected = REFERENCE.with_name("synthetic-tender-expected.json")
    return partial(scripted_provider, json.loads(expected.read_text()))


class SlowProvider:
    def extract(self, sources):
        sleep(20)
        return b'{"schema_version":"1","findings":[]}'


def slow_provider(sources):
    return SlowProvider()


class FailingProvider:
    def __init__(self, transient):
        self.transient = transient

    def extract(self, sources):
        if self.transient:
            raise TransientProviderError("Private provider diagnostic")
        raise RuntimeError("Private provider diagnostic")


def failing_provider(sources, *, transient):
    return FailingProvider(transient)


def malformed_provider(sources):
    return FakeAnalysisProvider(b"Private malformed source echo")


def unsupported_provider(sources):
    source = sources.locations[0]
    return FakeAnalysisProvider(json.dumps({"schema_version": "1", "findings": [{
        "kind": "mandatory_requirement", "certainty": "stated", "statement": "An unsupported requirement",
        "evidence": [{"document_id": source.document_id, "document_version": source.document_version,
                      "location": source.location, "excerpt": "This wording was fabricated."}],
    }]}).encode())


def empty_provider(sources):
    return FakeAnalysisProvider(b'{"schema_version":"1","findings":[]}')


def test_run_is_durable_and_active_duplicate_reuses_id(request_api, analysis_queue, enqueue):
    path, document = analysis_queue
    first = enqueue()
    assert first["status"] == "queued"
    assert first["requested_by"] == "analyst"
    assert (first["provider"], first["provider_version"], first["schema_version"], first["prompt_version"]) == (
        "simulated", "1", "1", "synthetic-reference-v1",
    )
    assert first["documents"] == [{"document_id": document["id"], "filename": document["filename"], "version": 1}]
    assert enqueue()["id"] == first["id"]
    # New app lifespan and database connection still see the same persisted run.
    with TestClient(app):
        assert request_api("GET", path, "analyst").json()[0]["id"] == first["id"]
    worker = claim_run()
    assert worker["id"] == first["id"]
    assert worker["lease_expires_at"] > worker["started_at"]
    view = request_api("GET", f"{path}/{first['id']}", "analyst").json()
    assert view["status"] == "running"
    assert view["attempts"] == 1
    assert enqueue()["id"] == first["id"]
    assert claim_run() is None


def test_invalid_requests_and_case_scoped_access(request_api, analysis_queue, new_case, upload, reference_pdf, enqueue):
    path, document = analysis_queue
    case_b = new_case()
    unrelated = upload(case_b, "different.pdf", reference_pdf)
    for inputs in ([], [document["id"]] * 2, [unrelated["id"]], ["made-up"]):
        request_api("POST", path, "analyst", status=422, json={"document_ids": inputs})
    request_api("POST", case_b + "/analysis-runs", "analyst", status=409,
                json={"document_ids": [unrelated["id"]]})
    run = enqueue()
    detail = f"{path}/{run['id']}"
    assert request_api("GET", detail, "approver").json()["id"] == run["id"]
    request_api("POST", path, "approver", status=403, json={"document_ids": [document["id"]]})
    for actor, status in (("customer", 403), ("outsider", 403), ("manager", 403),
                          ("unassigned", 404), (None, 401)):
        request_api("GET", path, actor, status=status)
        request_api("GET", detail, actor, status=status)
    request_api("GET", case_b + "/analysis-runs/" + run["id"], "analyst", status=404)


def test_shared_concurrency_limit_leaves_a_second_run_queued(
    request_api, analysis_queue, enqueue, new_case, upload, reference_pdf,
):
    enqueue()
    case_b = new_case()
    doc = upload(case_b, "another-synthetic-tender.pdf", reference_pdf)
    request_api("POST", case_b + "/actions/submit", "customer")
    path = case_b + "/analysis-runs"
    pending = request_api("POST", path, "analyst", status=202, json={"document_ids": [doc["id"]]}).json()
    first = claim_run()
    assert claim_run() is None
    assert request_api("GET", f"{path}/{pending['id']}", "analyst").json()["status"] == "queued"
    assert finish_run(first, result={"gaps": [], "findings": []})
    assert claim_run()["id"] == pending["id"]


def test_worker_persists_coverage_findings_and_conflict_sources(request_api, analysis_queue, enqueue, reference_provider):
    path, _ = analysis_queue
    run = enqueue()
    assert process_one(reference_provider)
    saved = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert saved["status"] == "partial"
    assert saved["started_at"] and saved["completed_at"] and saved["retain_until"]
    assert saved["retention_days"] == 30
    assert saved["processing_seconds"] > 0
    assert saved["result"]["usage"] is None
    assert saved["result"]["coverage"] == "partial"
    conflict, = [draft for draft in saved["result"]["findings"] if draft["finding"]["kind"] == "conflict"]
    assert len(conflict["evidence_checks"]) == 2
    assert conflict["all_excerpts_match"] and conflict["interpretation_status"] == "not_reviewed"
    assert saved["result"]["gaps"][0]["severity"] == "unclassified"
    assert saved["result"]["gaps"][0]["blocks_future_release_until_reviewed"]
    assert request_api("GET", path, "analyst").json()[0]["result"] is None


def test_worker_can_complete_without_coverage_gaps(request_api, analysis_queue, enqueue):
    path, _ = analysis_queue
    run = enqueue()
    assert process_one(empty_provider)
    saved = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert saved["status"] == "completed"
    assert saved["result"]["coverage"] == "complete"
    assert saved["result"]["gaps"] == []


def test_worker_flags_critical_unreadable_document_and_unsupported_citation(
    request_api, new_case, upload, reference_pdf,
):
    case = new_case()
    readable = upload(case, "tender.pdf", reference_pdf)
    unreadable = upload(case, "blank.pdf", make_pdf(""))
    request_api("POST", case + "/actions/submit", "customer")
    path = case + "/analysis-runs"
    run = request_api("POST", path, "analyst", status=202,
                      json={"document_ids": [readable["id"], unreadable["id"]]}).json()
    assert process_one(unsupported_provider)
    saved = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert saved["status"] == "partial"
    assert any(gap["document_id"] == unreadable["id"] and gap["severity"] == "critical"
               for gap in saved["result"]["gaps"])
    unsupported, = saved["result"]["findings"]
    assert not unsupported["all_excerpts_match"]
    assert unsupported["evidence_checks"][0]["status"] == "excerpt_mismatch"


def test_expired_lease_is_recovered_and_old_attempt_cannot_publish(request_api, analysis_queue, enqueue):
    path, _ = analysis_queue
    started = enqueue()
    first = claim_run()
    with closing(connect()) as db, db:
        instant = time()
        db.execute("UPDATE analysis_runs SET lease_expires_at = ?, attempt_started_at = ? WHERE id = ?",
                   (instant - 1, instant - 2, first["id"]))
    second = claim_run()
    assert second["id"] == first["id"] and second["attempts"] == 2
    assert second["lease_token"] != first["lease_token"]
    assert not finish_run(first, result={"gaps": [], "findings": ["late result"]})
    assert finish_run(second, result={"gaps": [], "findings": []})
    saved = request_api("GET", f"{path}/{started['id']}", "analyst").json()
    assert saved["result"]["findings"] == []


def test_expired_final_attempt_does_not_requeue(request_api, analysis_queue, enqueue, monkeypatch):
    monkeypatch.setenv("BID_ANALYSIS_MAX_ATTEMPTS", "1")
    path, _ = analysis_queue
    run = enqueue()
    first = claim_run()
    with closing(connect()) as db, db:
        instant = time()
        db.execute("UPDATE analysis_runs SET lease_expires_at = ?, attempt_started_at = ? WHERE id = ?",
                   (instant - 1, instant - 2, first["id"]))
    assert claim_run() is None
    failed = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert (failed["status"], failed["error_code"], failed["attempts"]) == ("failed", "worker_interrupted", 1)
    assert not finish_run(first, result={"gaps": [], "findings": []})


def test_real_provider_timeout_kills_slow_attempt_and_caps_retries(request_api, analysis_queue, enqueue, monkeypatch):
    monkeypatch.setenv("BID_ANALYSIS_PROVIDER_TIMEOUT", "1")
    monkeypatch.setenv("BID_ANALYSIS_MAX_ATTEMPTS", "2")
    path, _ = analysis_queue
    run = enqueue()
    detail = f"{path}/{run['id']}"
    started = monotonic()
    assert process_one(slow_provider)
    assert request_api("GET", detail, "analyst").json()["status"] == "queued"
    assert process_one(slow_provider)
    assert monotonic() - started < 8
    stopped = request_api("GET", detail, "analyst").json()
    assert (stopped["status"], stopped["error_code"], stopped["attempts"]) == ("failed", "provider_timeout", 2)
    assert not process_one(slow_provider)
    assert enqueue()["id"] != run["id"]


@pytest.mark.parametrize(("provider_factory", "transient", "error_code"), [
    (partial(failing_provider, transient=True), True, "provider_unavailable"),
    (partial(failing_provider, transient=False), False, "provider_failed"),
    (malformed_provider, False, "invalid_response"),
])
def test_provider_failures_are_safe_and_only_transient_failures_retry(
    request_api, analysis_queue, enqueue, provider_factory, transient, error_code,
):
    path, _ = analysis_queue
    run = enqueue()
    assert process_one(provider_factory)
    result = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert result["status"] == ("queued" if transient else "failed")
    assert result["error_code"] == error_code
    assert "Private" not in json.dumps(result)


def test_overall_deadline_caps_even_the_first_attempt(request_api, analysis_queue, enqueue, monkeypatch):
    monkeypatch.setenv("BID_ANALYSIS_JOB_SECONDS", "1")
    path, _ = analysis_queue
    run = enqueue()
    started = monotonic()
    assert process_one(slow_provider)
    assert not process_one(slow_provider)
    assert monotonic() - started < 6
    failed = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert (failed["status"], failed["error_code"], failed["attempts"]) == ("failed", "job_deadline", 1)


def test_new_document_version_marks_result_outdated_and_manual_report_still_releases(
    request_api, analysis_queue, enqueue, upload, reference_pdf, assessment, reference_provider,
):
    path, doc = analysis_queue
    case = path.removesuffix("/analysis-runs")
    run = enqueue()
    assert process_one(reference_provider)
    request_api("POST", case + "/assessments", "analyst", status=201, json=assessment)
    review = case + "/assessments/1"
    request_api("POST", review + "/first-approval", "analyst")
    request_api("POST", review + "/return", "approver", json={"reason": "Need the amended tender pack"})
    request_api("POST", case + "/actions/request-information", "manager")
    replacement = upload(case, doc["filename"], reference_pdf)
    assert replacement["version"] == 2
    request_api("POST", case + "/actions/submit", "customer")
    historic = request_api("GET", f"{path}/{run['id']}", "analyst").json()
    assert historic["outdated"]
    assert historic["documents"][0]["version"] == 1
    assert historic["result"]["findings"]
    request_api("POST", path, "analyst", status=422, json={"document_ids": [doc["id"]]})
    fresh = request_api("POST", path, "analyst", status=202, json={"document_ids": [replacement["id"]]}).json()
    assert not fresh["outdated"] and fresh["id"] != historic["id"]

    request_api("POST", case + "/actions/start-analysis", "analyst")
    assessment["findings"][0]["citation"]["document_id"] = replacement["id"]
    request_api("POST", case + "/assessments", "analyst", status=201, json=assessment)
    revised = case + "/assessments/2"
    request_api("POST", revised + "/first-approval", "analyst")
    request_api("POST", revised + "/second-approval", "approver")
    request_api("GET", case + "/reports/2/pdf", "customer", status=404)
    request_api("POST", revised + "/release", "manager")
    assert request_api("GET", case + "/reports/2/pdf", "customer").content.startswith(b"%PDF-")
