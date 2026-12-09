"""Synthetic workspace for the explicitly enabled, private demo."""
import json
import secrets
from contextlib import closing
from datetime import date, timedelta

from .pdf import render_report
from .store import connect, now, token_hash

ACCOUNTS = [
    ("demo-customer", "Alex Morgan", "Northstar Digital", "customer"),
    ("demo-manager", "Priya Shah", "BidGenuis", "relationship_manager"),
    ("demo-analyst", "Jamie Chen", "BidGenuis", "analyst"),
    ("demo-approver", "Taylor Evans", "BidGenuis", "approver"),
    ("demo-admin", "Sam Wilson", "BidGenuis", "administrator"),
]


def prepare_demo():
    tokens = {role: secrets.token_urlsafe(32) for _, _, _, role in ACCOUNTS}
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        expected = {(identity, org, role) for identity, _, org, role in ACCOUNTS}
        existing = {tuple(row) for row in db.execute("SELECT id, org, role FROM users")}
        if existing and existing != expected:
            raise RuntimeError("Demo mode requires a dedicated database containing only demo accounts")
        for identity, name, org, role in ACCOUNTS:
            db.execute(
                """INSERT INTO users VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET token_hash = excluded.token_hash""",
                (identity, name, org, role, token_hash(tokens[role])),
            )
        if not existing:
            seed_cases(db)
    return tokens


def seed_cases(db):
    today = date.today()
    for identity, title, tier, state, due_in in (
        ("demo-cloud", "Cloud Migration & Modernisation", "business", "analysing", 6),
        ("demo-council", "Digital Services Framework", "professional", "released", 3),
        ("demo-data", "Data Platform Discovery", "free", "draft", None),
    ):
        due = (today + timedelta(days=due_in)).isoformat() if due_in else None
        created = (today - timedelta(days=3 if due_in else 0)).isoformat()
        db.execute(
            """INSERT INTO cases (id, org, title, tier, state, created_at,
               relationship_manager, analyst, approver, due_date, version)
               VALUES (?, 'Northstar Digital', ?, ?, ?, ?, 'demo-manager', 'demo-analyst',
                       'demo-approver', ?, ?)""",
            (identity, title, tier, state, created, due, int(state == "released")),
        )
        if due:
            db.execute(
                "INSERT INTO documents (id, case_id, filename, version, locations) VALUES (?, ?, ?, 1, ?)",
                (f"{identity}-source", identity, "Synthetic tender brief.pdf", json.dumps({
                    "page:1": f"Submit the delivery plan by {due}.",
                    "page:2": "Provide two examples of comparable public-sector work.",
                })),
            )
    case = db.execute("SELECT * FROM cases WHERE id = 'demo-council'").fetchone()
    approved = now()
    payload = {
        "summary": "Prepare a delivery plan and identify two examples of comparable public-sector work.",
        "eligibility": None,
        "strategic_score": None,
        "scores": [],
        "document_dispositions": [],
        "findings": [{
            "id": "sample-requirement", "kind": "requirement", "classification": "fact",
            "statement": "Provide two examples of comparable public-sector work.",
            "explanation": "The tender brief lists this as a submission requirement.",
            "citation": {"document_id": "demo-council-source", "filename": "Synthetic tender brief.pdf",
                         "document_version": 1, "location": "page:2",
                         "excerpt": "Provide two examples of comparable public-sector work."},
            "mandatory": True, "critical": False, "resolution": None, "eligibility": "unknown",
            "eligibility_rationale": None, "verification": "excerpt_matched",
        }],
    }
    review = {"version": 1, "first_by": "demo-analyst", "second_by": "demo-approver",
              "first_at": approved, "second_at": approved}
    db.execute("INSERT INTO reports VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?)",
               (case["id"], json.dumps(payload), review["first_by"], approved, review["second_by"],
                approved, approved, render_report(case, review, payload)))
    db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?)", (
        "demo-welcome", "demo-cloud", "demo-manager",
        "We’ve received the tender brief and started the assessment. I’ll message you here if we need any clarifications.",
        approved,
    ))
