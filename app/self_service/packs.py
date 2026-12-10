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
from app.self_service.document_identity import pack_identity
from app.self_service.source import Notice
from app.self_service.store import audit, latest
from app.self_service.updates import publish_update

MAX_FILES = 8
MAX_FILE = 5 * 1024 * 1024
MAX_BATCH = 20 * 1024 * 1024


def latest_pack(db, org, key):
    return db.execute("""
        SELECT * FROM pack_job WHERE org=? AND opportunity=? AND quarantined_at IS NULL ORDER BY version DESC LIMIT 1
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


def add_pack(db, user, key, release, files, notice=None):
    previous = latest_pack(db, user["org"], key)
    # A mismatched batch cannot contaminate a new upload on the same opportunity.
    docs = json.loads(previous["documents"]) if previous and previous["status"] not in {"identity_mismatch", "identity_separated"} and previous["notice_release"] == release else {}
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
    version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM pack_job WHERE org=? AND opportunity=?",
                         (user["org"], key)).fetchone()[0]
    identity = pack_identity(docs, notice)
    status = {"uncertain": "identity_pending", "mismatch": "identity_mismatch"}.get(
        identity["outcome"] if identity else None, "queued")
    db.execute("""INSERT INTO pack_job (org, opportunity, version, notice_release, documents, status, created_at, identity)
                  VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
               (user["org"], key, version, release, json.dumps(docs), status, now(), json.dumps(identity) if identity else None))
    audit(db, user["org"], user["id"], "pack_uploaded", f"{key}:{version}")
    if status == "identity_mismatch":
        conflicts = sorted({reason for item in identity["documents"].values() for reason in item["conflicts"]})
        publish_update(db, user["org"], key, version, "Tender identity conflict.",
                       " ".join(conflicts)[:500], "Upload the correct buyer pack or assess these documents separately.",
                       conflicts)
    elif status == "identity_pending":
        publish_update(db, user["org"], key, version, "Confirm the uploaded documents belong to this tender.",
                       "The document identifiers do not establish a match.",
                       "Compare the selected tender with the document identifiers before confirming.")
    return view(latest_pack(db, user["org"], key)), duplicates


def view(pack):
    if pack is None:
        return None
    return {"identity": json.loads(pack["identity"]) if pack["identity"] else None, "version": pack["version"], "status": pack["status"], "error": pack["error"],
            "documents": [{key: row[key] for key in ("filename", "version", "extraction_issue", "document_id")}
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


def identity_allows(pack, notice):
    if not notice.url:
        return True
    identity = json.loads(pack["identity"]) if pack["identity"] else {}
    return (identity.get("outcome") in {"matched", "confirmed"}
            and pack["notice_release"] == notice.release_id)


def verified_override_documents(pack, notice):
    if not notice.url:
        return None
    identity = json.loads(pack["identity"]) if pack["identity"] else {}
    return {key for key, item in identity.get("documents", {}).items() if item["outcome"] == "matched"}
