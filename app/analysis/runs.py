"""SQLite persistence for case-scoped draft analysis runs."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from sqlite3 import Connection
from time import time
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from app.store import connect


ERRORS = {
    "provider_timeout": "The simulated provider exceeded its request timeout.",
    "provider_unavailable": "The simulated provider was temporarily unavailable.",
    "worker_interrupted": "A worker stopped before it could finish the attempt.",
    "invalid_response": "The simulated provider returned an invalid structured response.",
    "provider_failed": "The simulated provider could not complete this analysis.",
    "job_deadline": "The analysis exceeded its overall time limit.",
    "inputs_unavailable": "The selected versions are no longer available.",
    "no_readable_text": "None of the selected source locations could be prepared.",
    "synthetic_fixture_mismatch": "No scripted findings matched the selected synthetic tender text.",
}

ANALYSIS_STATES = ("submitted", "analysing", "analysis_failed", "returned_for_correction", "first_review")


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_ids: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = Field(
        min_length=1, max_length=20,
    )


def setting(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def current_pack(db: Connection, case_id: str) -> list[dict]:
    rows = db.execute("""
        SELECT d.id AS document_id, d.version, d.filename FROM documents d
        WHERE d.case_id = ? AND NOT EXISTS (
            SELECT 1 FROM documents next
            WHERE next.case_id = d.case_id AND next.filename = d.filename AND next.version > d.version
        )
        ORDER BY d.id
    """, (case_id,))
    return [dict(row) for row in rows]


def create_run(db, case_id, actor_id, selected, pack):
    selected, pack = json.dumps(selected), json.dumps(pack)
    existing = db.execute("""
        SELECT * FROM analysis_runs
        WHERE case_id = ? AND selected = ? AND pack = ? AND status IN ('queued', 'running')
    """, (case_id, selected, pack)).fetchone()
    if existing:
        return existing
    run_id = uuid4().hex
    created = time()
    db.execute("""
        INSERT INTO analysis_runs (id, case_id, requested_by, selected, pack, status, created_at,
                                   deadline, retention_days, provider_timeout, max_attempts)
        VALUES (?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)
    """, (run_id, case_id, actor_id, selected, pack, created,
          created + setting("BID_ANALYSIS_JOB_SECONDS", 900), setting("BID_ANALYSIS_RETENTION_DAYS", 30),
          setting("BID_ANALYSIS_PROVIDER_TIMEOUT", 60), setting("BID_ANALYSIS_MAX_ATTEMPTS", 3)))
    return db.execute("SELECT * FROM analysis_runs WHERE id = ?", (run_id,)).fetchone()


def run_view(row, pack, *, include_result=False):
    result = json.loads(row["result"]) if row["result"] and include_result else None
    view = {key: row[key] for key in (
        "id", "case_id", "requested_by", "status", "attempts", "max_attempts", "provider", "schema_version",
        "provider_version", "prompt_version", "processing_seconds", "error_code", "retention_days",
    )}
    for key in ("created_at", "started_at", "completed_at", "retain_until", "deadline"):
        value = row[key]
        view[key] = datetime.fromtimestamp(value, timezone.utc).isoformat() if value is not None else None
    return {**view, "documents": json.loads(row["selected"]), "outdated": json.loads(row["pack"]) != pack,
            "error": ERRORS.get(row["error_code"]), "result": result}


@contextmanager
def write_transaction():
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        yield db


def claim_run(concurrency=1):
    with write_transaction() as db:
        instant = time()
        db.execute("""
            UPDATE analysis_runs SET status = 'failed', error_code = 'job_deadline', completed_at = ?,
                retain_until = ? + retention_days * 86400, lease_token = NULL, lease_expires_at = NULL,
                processing_seconds = processing_seconds + max(0, deadline - coalesce(attempt_started_at, deadline)),
                attempt_started_at = NULL
            WHERE status IN ('queued', 'running') AND deadline <= ?
        """, (instant, instant, instant))
        db.execute("""
            UPDATE analysis_runs SET status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'queued' END,
                error_code = 'worker_interrupted', lease_token = NULL,
                completed_at = CASE WHEN attempts >= max_attempts THEN ? END,
                retain_until = CASE WHEN attempts >= max_attempts THEN ? + retention_days * 86400 END,
                processing_seconds = processing_seconds + (lease_expires_at - attempt_started_at),
                lease_expires_at = NULL, attempt_started_at = NULL
            WHERE status = 'running' AND lease_expires_at <= ?
        """, (instant, instant, instant))
        running = db.execute("SELECT count(*) FROM analysis_runs WHERE status = 'running'").fetchone()[0]
        if running >= concurrency:
            return None
        queued = db.execute("""
            SELECT * FROM analysis_runs WHERE status = 'queued' ORDER BY created_at, id LIMIT 1
        """).fetchone()
        if not queued:
            return None
        lease = uuid4().hex
        expires = min(queued["deadline"], instant + queued["provider_timeout"] + 5)
        return db.execute("""
            UPDATE analysis_runs SET status = 'running', attempts = attempts + 1,
                started_at = coalesce(started_at, ?), attempt_started_at = ?, lease_token = ?,
                lease_expires_at = ?, error_code = NULL WHERE id = ? RETURNING *
        """, (instant, instant, lease, expires, queued["id"])).fetchone()


def finish_run(run, *, result=None, error=None, transient=False):
    """Apply only results from the current unexpired attempt."""
    payload = json.dumps(result) if result is not None else None
    with write_transaction() as db:
        instant = time()
        if error and transient and run["attempts"] < run["max_attempts"]:
            status = "queued"
        elif error:
            status = "failed"
        else:
            status = "partial" if result["gaps"] else "completed"
        completed = None if status == "queued" else instant
        retained = None if completed is None else completed + run["retention_days"] * 86400
        updated = db.execute("""
            UPDATE analysis_runs SET status = ?, error_code = ?, result = ?, completed_at = ?, retain_until = ?,
                processing_seconds = processing_seconds + (? - attempt_started_at),
                attempt_started_at = NULL, lease_token = NULL, lease_expires_at = NULL
            WHERE id = ? AND status = 'running' AND lease_token = ?
                AND lease_expires_at > ? AND deadline > ?
        """, (status, error, payload, completed, retained, instant,
              run["id"], run["lease_token"], instant, instant))
        return bool(updated.rowcount)
