"""Organisation-owned upload revisions and cached extraction jobs."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException

from app.analysis.sources import ExtractedDocument
from app.documents import extract
from app.store import now
from app.self_service.source import Notice
from app.self_service.store import audit, latest

MAX_FILES = 8
MAX_FILE = 5 * 1024 * 1024
MAX_BATCH = 20 * 1024 * 1024


def latest_pack(db, org, key):
    return db.execute("""
        SELECT * FROM pack_job WHERE org=? AND opportunity=? ORDER BY version DESC LIMIT 1
    """, (org, key)).fetchone()


def read_files(files):
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(422, "Choose one to eight PDF, DOCX or XLSX files.")
    total = 0
    for file in files:
        name = Path((file.filename or "").replace("\\", "/")).name
        if not name or not name.isprintable() or len(name) > 180 or Path(name).suffix.lower() not in {".pdf", ".docx", ".xlsx"}:
            raise HTTPException(422, "Supported files are PDF, DOCX and XLSX. Choose those files and retry.")
        raw = file.file.read(MAX_FILE + 1)
        total += len(raw)
        if len(raw) > MAX_FILE or total > MAX_BATCH:
            raise HTTPException(413, "Use files up to 5 MiB each and 20 MiB per upload.")
        try:
            locations, issue = extract(name, raw)
        except Exception:
            locations, issue = {}, "Unreadable file. Re-export it or upload a readable replacement."
        yield name, sha256(raw).hexdigest(), locations, issue


def add_pack(db, user, key, release, files):
    previous = latest_pack(db, user["org"], key)
    docs = json.loads(previous["documents"]) if previous else {}
    seen = set()
    duplicates = []
    changed = False
    for name, digest, locations, issue in files:
        path = name.casefold()
        if path in seen:
            raise HTTPException(422, "Each file in a batch needs a distinct name.")
        seen.add(path)
        old = docs.get(path)
        if any(item["digest"] == digest for item in docs.values()):
            duplicates.append(name)
            continue
        doc = ExtractedDocument(old["document_id"] if old else uuid4().hex,
                                old["version"] + 1 if old else 1, name, locations, issue)
        docs[path] = {**asdict(doc), "digest": digest}
        changed = True
    if not changed:
        return view(previous), duplicates
    if len(docs) > 20 or sum(len(text) for doc in docs.values() for text in doc["locations"].values()) > 500_000:
        raise HTTPException(413, "This pack exceeds 20 documents or the extracted text limit.")
    version = previous["version"] + 1 if previous else 1
    db.execute("""INSERT INTO pack_job (org, opportunity, version, notice_release, documents, status, created_at)
                  VALUES (?, ?, ?, ?, ?, 'queued', ?)""",
               (user["org"], key, version, release, json.dumps(docs), now()))
    audit(db, user["org"], user["id"], "pack_uploaded", f"{key}:{version}")
    return view(latest_pack(db, user["org"], key)), duplicates


def view(pack):
    if pack is None:
        return None
    return {"version": pack["version"], "status": pack["status"], "error": pack["error"],
            "documents": [{key: row[key] for key in ("filename", "version", "extraction_issue")}
                          for row in json.loads(pack["documents"]).values()],
            "usage": json.loads(pack["usage"]) if pack["usage"] else None}


def private_notice(db, org, key):
    row = db.execute("SELECT * FROM private_opportunity WHERE org=? AND id=?", (org, key)).fetchone()
    if row:
        return Notice(key, "customer-upload", row["created_at"], row["title"], "", None, "active", None, False)


def pack_notice(db, org, key, release, documents):
    notice = private_notice(db, org, key) or latest(db, key)
    limits = () if notice.release_id == release else (
        "The buyer updated the notice after this pack was uploaded. Check for revised documents.",
    )
    return replace(notice, documents=documents, limitations=limits)
