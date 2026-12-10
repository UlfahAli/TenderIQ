"""SQLite state for the self-service app, separate from the managed-service database."""
from contextlib import closing, contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import sqlite3

from app.analysis.sources import ExtractedDocument
from app.store import now
from app.self_service.decision import match
from app.self_service.source import Notice


@contextmanager
def transaction(*, write=False):
    path = Path(os.getenv("TENDERIQ_SELF_SERVICE_DB", "data/self-service.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    # FastAPI can enter, use and exit one request's dependency on different worker threads.
    with closing(sqlite3.connect(path, timeout=10, check_same_thread=False)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def initialize():
    with transaction(write=True) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS customers (
            id TEXT PRIMARY KEY, org TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS company (
            org TEXT NOT NULL, version INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL,
            PRIMARY KEY (org, version)
        );
        CREATE TABLE IF NOT EXISTS opportunity_revision (
            opportunity TEXT NOT NULL, release_id TEXT NOT NULL, published TEXT NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY (opportunity, release_id)
        );
        CREATE INDEX IF NOT EXISTS opportunity_revision_latest
            ON opportunity_revision (opportunity, published DESC, release_id DESC);
        CREATE TABLE IF NOT EXISTS notification (
            org TEXT NOT NULL, opportunity TEXT NOT NULL, release_id TEXT NOT NULL,
            message TEXT NOT NULL, next_action TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT,
            PRIMARY KEY (org, opportunity, release_id)
        );
        CREATE TABLE IF NOT EXISTS private_opportunity (
            id TEXT PRIMARY KEY, org TEXT NOT NULL, title TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pack_job (
            org TEXT NOT NULL, opportunity TEXT NOT NULL, version INTEGER NOT NULL,
            notice_release TEXT NOT NULL, documents TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0, available_at TEXT, lease TEXT, lease_until TEXT,
            result TEXT, error TEXT, usage TEXT,
            PRIMARY KEY (org, opportunity, version)
        );
        CREATE TABLE IF NOT EXISTS ai_spend (attempt TEXT PRIMARY KEY, micro_usd INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS feed_progress (
            feed TEXT PRIMARY KEY, completed_to TEXT, window_to TEXT, cursor TEXT
        );
        CREATE TABLE IF NOT EXISTS self_service_audit (
            id INTEGER PRIMARY KEY, org TEXT, actor TEXT NOT NULL, event TEXT NOT NULL,
            reference TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """)
        db.execute("BEGIN IMMEDIATE")
        for table, fields in {
            "pack_job": ("identity", "quarantined_at"),
            "notification": ("superseded_at", "fingerprint"),
        }.items():
            existing = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
            for field in fields:
                if field not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {field} TEXT")

        # Older releases recorded separation in the audit log only.
        db.execute("""UPDATE pack_job SET status='identity_separated'
            WHERE status='identity_mismatch' AND quarantined_at IS NULL AND EXISTS (
                SELECT 1 FROM self_service_audit a WHERE a.org=pack_job.org
                AND a.event='pack_assessed_separately'
                AND instr(a.reference, pack_job.opportunity || ':' || pack_job.version || ':')=1
            )""")


def audit(db, org, actor, event, reference):
    db.execute("""INSERT INTO self_service_audit (org, actor, event, reference, created_at)
                  VALUES (?, ?, ?, ?, ?)""", (org, actor, event, reference, now()))


def company(db, org):
    row = db.execute("SELECT version, body FROM company WHERE org = ? ORDER BY version DESC LIMIT 1", (org,)).fetchone()
    return {"version": row["version"], **json.loads(row["body"])} if row else {
        "version": 0, "keywords": [], "credentials": {},
    }


def save_company(db, user, profile):
    existing = company(db, user["org"])
    if profile == {key: existing[key] for key in profile}:
        return existing
    version = existing["version"] + 1
    db.execute("""INSERT INTO company (org, version, body, updated_at) VALUES (?, ?, ?, ?)""",
               (user["org"], version, json.dumps(profile), now()))
    audit(db, user["org"], user["id"], "company_updated", str(version))
    return {"version": version, **profile}


def decode(body):
    data = json.loads(body)
    data["documents"] = tuple(ExtractedDocument(**item) for item in data["documents"])
    data["document_links"] = tuple(data.get("document_links", ()))
    return Notice(**data)


def latest(db, key):
    row = db.execute("""SELECT body FROM opportunity_revision WHERE opportunity = ?
                        ORDER BY published DESC, release_id DESC LIMIT 1""", (key,)).fetchone()
    return decode(row["body"]) if row else None


def opportunities(db):
    rows = db.execute("""SELECT body FROM (
        SELECT body, ROW_NUMBER() OVER (PARTITION BY opportunity ORDER BY published DESC, release_id DESC) AS position
        FROM opportunity_revision
    ) WHERE position = 1""")
    return [decode(row["body"]) for row in rows]


def ingest(db, notice):
    old = latest(db, notice.key)
    inserted = db.execute("""INSERT OR IGNORE INTO opportunity_revision VALUES (?, ?, ?, ?)""",
                          (notice.key, notice.release_id, notice.published, json.dumps(asdict(notice)))).rowcount
    if not inserted:
        row = db.execute("SELECT body FROM opportunity_revision WHERE opportunity=? AND release_id=?",
                         (notice.key, notice.release_id)).fetchone()
        historical = json.loads(row["body"])
        metadata = ("portal_url", "value", "requirements", "document_links", "buyer", "buyer_id", "buyer_reference")
        if any(field not in historical for field in metadata):
            historical.update({field: getattr(notice, field) for field in metadata if field not in historical})
            db.execute("UPDATE opportunity_revision SET body=? WHERE opportunity=? AND release_id=?",
                       (json.dumps(historical), notice.key, notice.release_id))
        return False
    audit(db, None, "source", "notice_imported", notice.release_id)
    if not old or (notice.published, notice.release_id) <= (old.published, old.release_id):
        return True
    if notice.deadline != old.deadline:
        change = f"Published deadline changed from {old.deadline or 'not stated'} to {notice.deadline or 'not stated'}."
    elif old.status != notice.status:
        change = f"The buyer changed the notice status to {notice.status}."
    elif notice.documents and old.documents and [doc.locations for doc in notice.documents] != [doc.locations for doc in old.documents]:
        change = "The buyer published an amendment. Retrieved document contents changed."
    elif notice.amended or notice.document_links != old.document_links:
        change = "The buyer published an amendment or notice update. Revised document contents have not been confirmed."
    else:
        return True
    for row in db.execute("""SELECT org, body FROM company AS c
                             WHERE version = (SELECT MAX(version) FROM company WHERE org = c.org)""").fetchall():
        profile = json.loads(row["body"])
        if not (match(old, profile) or match(notice, profile)):
            continue
        db.execute("""INSERT INTO notification
                      (org, opportunity, release_id, message, next_action, created_at)
                      VALUES (?, ?, ?, ?, ?, ?)""",
                   (row["org"], notice.key, notice.release_id, change,
                    "Open the latest notice and update your bid plan.", now()))
        audit(db, row["org"], "source", "notification_created", notice.release_id)
    return True
