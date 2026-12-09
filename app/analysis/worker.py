"""Run the simulated provider in a time-limited child process."""

import argparse
from contextlib import closing
from dataclasses import asdict
import json
import multiprocessing
from pathlib import Path
import signal
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, time
from typing import Literal

from app.store import connect, initialize

from .evidence import analyse
from .provider import InvalidProviderResponse
from .runs import claim_run, finish_run, setting
from .simulation import SyntheticFixtureMismatch, scripted_provider
from .sources import ExtractedDocument, prepare_sources

GapSeverity = Literal["critical", "non_critical", "unclassified"]


class TransientProviderError(Exception):
    """A retryable provider failure. Exception details stay internal."""


def gap(reason, detail, *, severity: GapSeverity = "unclassified", document_id=None,
        document_version=None, filename=None, source_location=None, omitted_locations=None, finding_index=None):
    return {"reason": reason, "detail": detail, "severity": severity,
            "blocks_future_release_until_reviewed": severity in ("critical", "unclassified"),
            "document_id": document_id, "document_version": document_version, "filename": filename,
            "source_location": source_location, "omitted_locations": omitted_locations,
            "finding_index": finding_index}


def read_sources(run):
    documents = []
    with closing(connect()) as db:
        for entry in json.loads(run["selected"]):
            row = db.execute("""
                SELECT id, version, filename, locations, issue FROM documents
                WHERE case_id = ? AND id = ? AND version = ?
            """, (run["case_id"], entry["document_id"], entry["version"])).fetchone()
            if row is None:
                return None
            documents.append(ExtractedDocument(row["id"], row["version"], row["filename"],
                                               json.loads(row["locations"]), row["issue"]))
    return prepare_sources(documents)


def coverage_result(run, sources):
    by_id = {entry.document_id: entry for entry in sources.manifest}
    gaps = [gap(item.reason, item.detail,
                severity="critical" if by_id[item.document_id].extracted_locations == 0 else "unclassified",
                document_id=item.document_id, document_version=item.document_version,
                filename=by_id[item.document_id].filename,
                omitted_locations=item.omitted_locations)
            for item in sources.gaps]
    for entry in json.loads(run["pack"]):
        if entry["document_id"] not in by_id:
            gaps.append(gap("document_not_selected", "A current tender document was outside the selected scope.",
                            document_id=entry["document_id"], document_version=entry["version"],
                            filename=entry["filename"]))
    return {"manifest": [asdict(item) for item in sources.manifest], "gaps": gaps,
            "coverage": "partial" if gaps else "complete", "findings": [], "usage": None}


def provider_child(path, provider_factory, sources):
    """Write only checked, bounded results or a fixed error code."""
    try:
        result = analyse(provider_factory(sources), sources)
        findings = [{
            "finding": item.finding.model_dump(mode="json"),
            "evidence_checks": [{"reference": check.reference.model_dump(mode="json"), "status": check.status}
                                for check in item.evidence_checks],
            "all_excerpts_match": item.all_excerpts_match,
            "interpretation_status": item.interpretation_status,
        } for item in result.findings]
        output = {"findings": findings}
    except (InvalidProviderResponse, TransientProviderError, SyntheticFixtureMismatch) as error:
        output = {"error": {
            InvalidProviderResponse: "invalid_response",
            TransientProviderError: "provider_unavailable",
            SyntheticFixtureMismatch: "synthetic_fixture_mismatch",
        }.get(type(error), "provider_failed")}
    except Exception:
        output = {"error": "provider_failed"}
    path.write_text(json.dumps(output), encoding="utf-8")


def execute_provider(run, provider_factory, sources):
    remaining = min(run["provider_timeout"], min(run["deadline"], run["lease_expires_at"]) - time())
    if remaining <= 0:
        return {"error": "provider_timeout"}
    budget_end = monotonic() + remaining
    with TemporaryDirectory(prefix="tenderiq-analysis-") as directory:
        output = Path(directory) / "outcome.json"
        process = multiprocessing.get_context("spawn").Process(
            target=provider_child, args=(output, provider_factory, sources), daemon=True,
        )
        process.start()
        try:
            process.join(max(0, budget_end - monotonic()))
            if process.is_alive() or monotonic() >= budget_end:
                return {"error": "provider_timeout"}
            if process.exitcode != 0 or not output.is_file():
                return {"error": "worker_interrupted"}
            return json.loads(output.read_text(encoding="utf-8"))
        finally:
            if process.is_alive():
                process.kill()
                process.join()
            process.close()


def process_one(provider_factory, concurrency=1):
    run = claim_run(concurrency)
    if run is None:
        return False
    sources = read_sources(run)
    if sources is None:
        finish_run(run, error="inputs_unavailable")
        return True
    result = coverage_result(run, sources)
    if not sources.locations:
        finish_run(run, result=result, error="no_readable_text")
        return True

    outcome = execute_provider(run, provider_factory, sources)
    if error := outcome.get("error"):
        finish_run(run, result=result, error=error,
                   transient=error in {"provider_unavailable", "provider_timeout", "worker_interrupted"})
        return True
    result["findings"] = outcome["findings"]
    for index, item in enumerate(result["findings"]):
        finding = item["finding"]
        if finding["kind"] in ("conflict", "missing_referenced_document") or not item["all_excerpts_match"]:
            reference = next((check["reference"] for check in item["evidence_checks"]
                              if check["status"] == "excerpt_matched"), None)
            result["gaps"].append(gap(
                "finding_needs_review", "Resolve this conflicting, missing or unsupported evidence with a human reviewer.",
                document_id=reference["document_id"] if reference else None,
                document_version=reference["document_version"] if reference else None,
                source_location=reference["location"] if reference else None,
                finding_index=index,
            ))
    result["coverage"] = "partial" if result["gaps"] else "complete"
    finish_run(run, result=result)
    return True


def main():
    from functools import partial

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path, help="Path to the synthetic expected-answer JSON")
    fixture = json.loads(parser.parse_args().fixture.read_text(encoding="utf-8"))
    initialize()
    provider_factory = partial(scripted_provider, fixture)
    stop = Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    concurrency = setting("BID_ANALYSIS_CONCURRENCY", 1)
    while not stop.is_set():
        if not process_one(provider_factory, concurrency):
            stop.wait(0.5)


if __name__ == "__main__":
    main()
