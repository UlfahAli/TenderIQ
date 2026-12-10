"""Bounded, restartable extraction for uploaded tender packs."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json
from multiprocessing import get_context
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from uuid import uuid4

from app.analysis.evidence import validate_evidence
from app.analysis.provider import FakeAnalysisProvider, InvalidProviderResponse, extract_drafts
from app.analysis.sources import ExtractedDocument, prepare_sources
from app.store import now
from app.self_service.decision import assess
from app.self_service.demo import SyntheticProvider
from app.self_service.live import MODEL, RESERVE_MICRO_USD, OpenAIProvider, TransientError
from app.self_service.packs import identity_allows, latest_pack, pack_notice, verified_override_documents
from app.self_service.store import audit, company, initialize, transaction
from app.self_service.updates import publish_update

MAX_ATTEMPTS = 3
WALL_SECONDS = 40


def later(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def provider_mode():
    if os.getenv("TENDERIQ_SELF_SERVICE_DEMO") == "1":
        return "synthetic"
    if (os.getenv("TENDERIQ_AI_MODE") == "openai" and os.getenv("TENDERIQ_AI_APPROVED") == "1"
            and os.getenv("TENDERIQ_OPENAI_API_KEY")):
        try:
            budget = Decimal(os.getenv("TENDERIQ_AI_BUDGET_USD", "0"))
            if budget.is_finite() and budget > 0:
                return "openai"
        except InvalidOperation:
            pass
    return "disabled"


def extract_job(path, mode, sources):
    provider = OpenAIProvider() if mode == "openai" else SyntheticProvider()
    outcome = {}
    try:
        response = extract_drafts(provider, sources)
        if not any(item.all_excerpts_match for item in validate_evidence(response, sources)):
            outcome = {"error": "No supported findings were extracted. Check that the documents are readable and complete."}
        else:
            outcome = {"result": response.model_dump_json()}
    except TransientError:
        outcome = {"error": "The analysis provider is temporarily unavailable.", "retry": True}
    except (InvalidProviderResponse, ValueError):
        outcome = {"error": "Extraction could not be validated. Check the pack and try a newer revision."}
    except Exception:
        outcome = {"error": "Analysis failed. Check the pack or contact the service operator."}
    outcome["usage"] = getattr(provider, "usage", None)
    path.write_text(json.dumps(outcome), encoding="utf-8")


def timed_extract(mode, sources):
    with TemporaryDirectory(prefix="tenderiq-pack-") as directory:
        output = Path(directory) / "result.json"
        child = get_context("spawn").Process(target=extract_job, args=(output, mode, sources), daemon=True)
        child.start()
        try:
            child.join(WALL_SECONDS)
            if child.is_alive():
                return {"retry": True, "error": "Analysis timed out."}
            if child.exitcode != 0 or not output.exists():
                return {"retry": True, "error": "Analysis was interrupted."}
            return json.loads(output.read_text(encoding="utf-8"))
        finally:
            if child.is_alive():
                child.kill()
                child.join()
            child.close()


def claim(mode):
    with transaction(write=True) as db:
        at = now()
        db.execute("""UPDATE pack_job SET status='failed',error='Analysis was interrupted. Upload a new revision to try again.'
                      WHERE status='running' AND lease_until<=? AND attempts>=? AND quarantined_at IS NULL""", (at, MAX_ATTEMPTS))
        job = db.execute("""SELECT j.* FROM pack_job AS j
            WHERE j.quarantined_at IS NULL
              AND j.version=(SELECT MAX(version) FROM pack_job WHERE org=j.org
                             AND opportunity=j.opportunity AND quarantined_at IS NULL)
              AND (NOT EXISTS (SELECT 1 FROM opportunity_revision WHERE opportunity=j.opportunity
                               AND json_extract(body,'$.url') IS NOT NULL)
                   OR (json_extract(j.identity,'$.outcome') IN ('matched','confirmed')
                       AND j.notice_release=(SELECT release_id FROM opportunity_revision
                           WHERE opportunity=j.opportunity ORDER BY published DESC,release_id DESC LIMIT 1)))
              AND ((status IN ('queued','disabled') AND (available_at IS NULL OR available_at<=?))
                    OR (status='running' AND lease_until<=?))
              AND (? != 'disabled' OR status!='disabled')
            ORDER BY created_at LIMIT 1""", (at, at, mode)).fetchone()
        if job is None:
            return None
        key = (job["org"], job["opportunity"], job["version"])
        if mode == "disabled":
            db.execute("UPDATE pack_job SET status='disabled', error=? WHERE org=? AND opportunity=? AND version=?",
                       ("Live extraction is disabled. Your uploaded files are saved.", *key))
            return None
        if mode == "openai":
            cap = Decimal(os.environ["TENDERIQ_AI_BUDGET_USD"]) * 1_000_000
            spent = db.execute("SELECT COALESCE(SUM(micro_usd),0) FROM ai_spend").fetchone()[0]
            if spent + RESERVE_MICRO_USD > cap:
                db.execute("UPDATE pack_job SET status='failed', error=? WHERE org=? AND opportunity=? AND version=?",
                           ("The approved extraction budget has been reached.", *key))
                return None
        lease = uuid4().hex
        if mode == "openai":
            db.execute("INSERT INTO ai_spend VALUES (?,?)", (lease, RESERVE_MICRO_USD))
        db.execute("""UPDATE pack_job SET status='running', lease=?, lease_until=?, attempts=attempts+1,error=NULL
                      WHERE org=? AND opportunity=? AND version=?""", (lease, later(60), *key))
        return {**dict(job), "lease": lease, "attempts": job["attempts"] + 1}


def process_one(mode, execute=timed_extract):
    job = claim(mode)
    if job is None:
        return False
    docs = [ExtractedDocument(**{k: v for k, v in item.items() if k != "digest"})
            for item in json.loads(job["documents"]).values()]
    started = monotonic()
    prepared = prepare_sources(docs)
    outcome = execute(mode, prepared) if prepared.locations else {
        "error": "No readable text. Replace the unreadable files or upload text-based copies."
    }
    measured = outcome.get("usage") or {}
    usage = {**measured, "latency_ms": round((monotonic() - started) * 1000),
             "provider": MODEL if mode == "openai" else "synthetic"}
    with transaction(write=True) as db:
        if mode == "openai" and measured:
            db.execute("UPDATE ai_spend SET micro_usd=? WHERE attempt=?",
                       (measured["estimated_cost_micro_usd"], job["lease"]))
        queued = outcome.get("retry") and job["attempts"] < MAX_ATTEMPTS
        status = "queued" if queued else ("completed" if outcome.get("result") else "failed")
        saved = db.execute("""UPDATE pack_job SET status=?,result=?,error=?,usage=?,available_at=?,
                              lease=NULL,lease_until=NULL WHERE lease=? AND status='running' AND lease_until>? AND quarantined_at IS NULL""",
                           (status, outcome.get("result"), outcome.get("error"), json.dumps(usage),
                            later(5 * 2 ** (job["attempts"] - 1)) if queued else None, job["lease"], now()))
        if saved.rowcount and status != "queued":
            notify(db, job, status, outcome, docs)
    return True


def notify(db, job, status, outcome, docs):
    org, key = job["org"], job["opportunity"]
    pack = latest_pack(db, org, key)
    if not pack or pack["version"] != job["version"]:
        return
    notice = pack_notice(db, org, key, job["notice_release"], tuple(docs))
    if not identity_allows(pack, notice):
        return
    audit(db, org, "worker", "assessment_" + status, f"{key}:pack-{job['version']}")
    if status != "completed":
        publish_update(db, org, key, job["version"], "Assessment could not be completed.",
                       outcome["error"], "Review the uploaded files before retrying.")
        return
    result = assess(notice, company(db, org), FakeAnalysisProvider(outcome["result"].encode()),
                    override_documents=verified_override_documents(pack, notice))
    evidence = []
    if result["deadline_conflict"]:
        message = "Conflicting submission deadlines."
        why = "Published and/or document dates disagree: " + ", ".join(result["deadline_options"]) + "."
        evidence = result["deadline_options"]
    elif result["verified_revised_deadline"] and result["verified_revised_deadline"] != result["published_deadline"]:
        message = "Verified buyer addendum changes the deadline."
        why = (f"The published date was {result['published_deadline'] or 'not available'}; "
               f"the verified addendum states {result['verified_revised_deadline']}.")
        evidence = result["deadline_options"]
    elif any(item["company_status"] == "company_reported_failure" for item in result["mandatory"]):
        message = "Mandatory eligibility barrier."
        blocker = next(item for item in result["mandatory"] if item["company_status"] == "company_reported_failure")
        citation = blocker["citations"][0]
        why = f"{blocker['statement']} ({citation['filename']}, {citation['location']})"
        evidence = [citation["excerpt"]]
    elif result["decision"] == "check_first":
        message = "Assessment needs a check."
        why = result["reason"]
        evidence = sorted({item["statement"] for item in result["mandatory"]
                           if item["company_status"] != "company_reported_current"})
        evidence.extend(result["limitations"])
    else:
        message = "Assessment complete."
        why = result["reason"]
        evidence = [result["deadline"]]
    publish_update(db, org, key, job["version"], message, why, result["next_action"], evidence)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    initialize()
    mode = provider_mode()
    while True:
        processed = process_one(mode)
        if args.once:
            break
        if not processed:
            sleep(2)


if __name__ == "__main__":
    main()
