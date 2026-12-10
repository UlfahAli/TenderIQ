from contextlib import closing
import hashlib
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def connect():
    demo_path = os.getenv("BID_DEMO_DB")
    if demo_path and os.getenv("BID_DB"):
        raise RuntimeError("Use either BID_DEMO_DB or BID_DB")
    path = Path(demo_path or os.getenv("BID_DB", "data/bidgenuis.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10, check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize():
    with closing(connect()) as db:
        db.executescript("""
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, org TEXT NOT NULL,
            role TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE
        );
        CREATE TABLE IF NOT EXISTS profiles (
            org TEXT PRIMARY KEY, body TEXT NOT NULL, confirmed_at TEXT NOT NULL,
            version TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS assessed_profiles (
            org TEXT NOT NULL, version TEXT NOT NULL, body TEXT NOT NULL,
            confirmed_at TEXT NOT NULL, PRIMARY KEY (org, version)
        );
        CREATE TABLE IF NOT EXISTS cases (
            id TEXT PRIMARY KEY, org TEXT NOT NULL, title TEXT NOT NULL,
            tier TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL,
            relationship_manager TEXT, analyst TEXT, approver TEXT,
            due_date TEXT, version INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS documents (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            filename TEXT NOT NULL, version INTEGER NOT NULL, locations TEXT NOT NULL,
            issue TEXT, disposition TEXT, UNIQUE(case_id, filename, version)
        );
        CREATE TABLE IF NOT EXISTS reports (
            case_id TEXT NOT NULL REFERENCES cases(id), version INTEGER NOT NULL,
            payload TEXT NOT NULL, first_by TEXT, first_at TEXT, second_by TEXT,
            second_at TEXT, released_at TEXT, pdf BLOB,
            PRIMARY KEY(case_id, version)
        );
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            author TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            actor TEXT NOT NULL, event TEXT NOT NULL, version INTEGER,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS analysis_runs (
            id TEXT PRIMARY KEY,
            case_id TEXT NOT NULL REFERENCES cases(id),
            requested_by TEXT NOT NULL REFERENCES users(id),
            selected TEXT NOT NULL,
            pack TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'partial', 'failed')),
            created_at REAL NOT NULL,
            started_at REAL,
            completed_at REAL,
            deadline REAL NOT NULL,
            retain_until REAL,
            retention_days INTEGER NOT NULL,
            provider_timeout REAL NOT NULL,
            max_attempts INTEGER NOT NULL,
            attempts INTEGER NOT NULL DEFAULT 0,
            lease_token TEXT,
            lease_expires_at REAL,
            attempt_started_at REAL,
            processing_seconds REAL NOT NULL DEFAULT 0,
            provider TEXT NOT NULL DEFAULT 'simulated',
            provider_version TEXT NOT NULL DEFAULT '1',
            schema_version TEXT NOT NULL DEFAULT '1',
            prompt_version TEXT NOT NULL DEFAULT 'synthetic-reference-v1',
            result TEXT,
            error_code TEXT
        );
        CREATE UNIQUE INDEX IF NOT EXISTS analysis_active_inputs
        ON analysis_runs (case_id, selected, pack) WHERE status IN ('queued', 'running');
        CREATE INDEX IF NOT EXISTS analysis_queue ON analysis_runs (status, created_at);
        CREATE INDEX IF NOT EXISTS analysis_case_history ON analysis_runs (case_id, created_at);
        CREATE TABLE IF NOT EXISTS analysis_review_events (
            id INTEGER PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES analysis_runs(id),
            item_kind TEXT NOT NULL CHECK (item_kind IN ('finding', 'gap_proposal', 'gap_verdict')),
            item_index INTEGER NOT NULL CHECK (item_index >= 0),
            actor TEXT NOT NULL REFERENCES users(id),
            action TEXT NOT NULL,
            body TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS review_time (
            id INTEGER PRIMARY KEY, case_id TEXT NOT NULL REFERENCES cases(id),
            actor TEXT NOT NULL REFERENCES users(id), activity TEXT NOT NULL,
            seconds INTEGER NOT NULL CHECK (seconds BETWEEN 1 AND 14400), recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS review_time_case ON review_time (case_id, id);
        CREATE INDEX IF NOT EXISTS analysis_review_lookup
        ON analysis_review_events (run_id, item_kind, item_index, id);
        """)
        # Serialize migration with other startup processes and all profile writes.
        with db:
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(profiles)")}
            if "version" not in columns:
                db.execute("ALTER TABLE profiles ADD COLUMN version TEXT")
                db.execute("UPDATE profiles SET version = lower(hex(randomblob(16)))")
