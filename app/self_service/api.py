"""Customer-facing API for the self-service TenderIQ slice."""
from contextlib import asynccontextmanager
from datetime import date, timedelta
import json
import os
from pathlib import Path
from sqlite3 import Connection, Row
import secrets
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.analysis.provider import FakeAnalysisProvider
from app.analysis.sources import ExtractedDocument
from app.store import now, token_hash
from app.self_service.decision import assess, match
from app.self_service.document_identity import suggested_title
from app.self_service.demo import KEY, ORG, SyntheticProvider, synthetic_notice
from app.self_service.packs import (add_pack, identity_allows, latest_pack, pack_notice, private_notice,
                                    read_files, verified_override_documents, view)
from app.self_service.store import audit, company, ingest, initialize, latest, opportunities, save_company, transaction

DEMO_ID = "synthetic-customer"
bearer = HTTPBearer(auto_error=False)


class Credential(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["held", "not_held", "renewal_pending"]
    expires_on: date | None = None

    @model_validator(mode="after")
    def check_date(self):
        if (self.status == "held") != (self.expires_on is not None):
            raise ValueError("Enter an expiry date only for a held credential")
        return self


Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40, pattern=r"^[\w-]+$")]
CredentialKey = Literal["cyber_essentials_plus", "waste_carrier_licence"]


class CompanyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keywords: list[Keyword] = Field(max_length=12)
    credentials: dict[CredentialKey, Credential] = Field(default_factory=dict)


class TenderTitle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160,
                                            pattern=r"^[^\x00-\x1f\x7f]+$")]


@asynccontextmanager
async def start(app):
    initialize()
    app.state.demo_token = None
    if os.getenv("TENDERIQ_SELF_SERVICE_DEMO") == "1":
        with transaction(write=True) as db:
            if db.execute("SELECT 1 FROM customers WHERE id != ? OR org != ?", (DEMO_ID, ORG)).fetchone():
                raise RuntimeError("Demo mode requires a dedicated synthetic customer database")
            token = secrets.token_urlsafe(32)
            db.execute("""INSERT INTO customers VALUES (?, ?, ?)
                          ON CONFLICT(id) DO UPDATE SET token_hash = excluded.token_hash""",
                       (DEMO_ID, ORG, token_hash(token)))
            user = {"org": ORG, "id": DEMO_ID}
            if not company(db, ORG)["version"]:
                save_company(db, user, {
                    "keywords": ["cloud", "data", "digital", "hosting", "software"],
                    "credentials": {"cyber_essentials_plus": {
                        "status": "held", "expires_on": (date.today() + timedelta(days=365)).isoformat(),
                    }},
                })
            if latest(db, KEY) is None:
                ingest(db, synthetic_notice())
            app.state.demo_token = token
    yield


app = FastAPI(title="TenderIQ Self-service", lifespan=start)


def database(request: Request):
    with transaction(write=request.method != "GET") as db:
        yield db


DB = Annotated[Connection, Depends(database, scope="function")]


def identity(db: DB, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    user = db.execute("SELECT id, org FROM customers WHERE token_hash = ?",
                      (token_hash(credentials.credentials),)).fetchone() if credentials else None
    if not user:
        raise HTTPException(401, "Access token required", headers={"WWW-Authenticate": "Bearer"})
    return user


User = Annotated[Row, Depends(identity)]


@app.get("/health")
def health(db: DB):
    db.execute("SELECT 1 FROM opportunity_revision").fetchone()
    return {"status": "ok"}


DEMO_PACKS = {
    "deadline-conflict.zip": "Conflicting deadlines",
    "formal-override.zip": "Explicit buyer addendum",
    "missing-and-mandatory.zip": "Missing appendix and mandatory certification",
    "supplier-expiry.zip": "Expired supplier certification",
    "licence-insurance.zip": "Mandatory licence and insurance",
    "injection-incomplete.zip": "Embedded instruction and unreadable schedule",
    "eligible-bid.zip": "Eligible supplier · Bid control",
    "commencement-licence.zip": "Licence at contract commencement",
    "renewal-pending.zip": "Certification renewal pending",
    "mixed-format.zip": "Mixed-format tender pack",
}


def demo_download(request, filename):
    directory = os.getenv("TENDERIQ_DEMO_DOWNLOADS")
    if request.app.state.demo_token and directory:
        file = Path(directory) / filename
        if file.is_file():
            return file
    return None


@app.get("/api/self-service/demo/downloads/{filename}", include_in_schema=False)
def download_demo_file(filename: str, request: Request, user: User):
    if (user["id"] != DEMO_ID or user["org"] != ORG or
            (filename not in DEMO_PACKS and filename != "expected-answers.md")):
        raise HTTPException(404)
    file = demo_download(request, filename)
    if file is None:
        raise HTTPException(404)
    media_type = "application/zip" if filename.endswith(".zip") else "text/markdown; charset=utf-8"
    return FileResponse(file, filename=filename, media_type=media_type, headers={"Cache-Control": "no-store"})


@app.get("/api/self-service/demo")
def demo_status(request: Request):
    return {"enabled": bool(request.app.state.demo_token),
            "packs": [{"filename": name, "label": label} for name, label in DEMO_PACKS.items()
                      if demo_download(request, name)],
            "answer_key": bool(demo_download(request, "expected-answers.md"))}


@app.post("/api/self-service/demo-session")
def demo_session(request: Request, response: Response):
    if not request.app.state.demo_token:
        raise HTTPException(404)
    response.headers["Cache-Control"] = "no-store"
    return {"token": request.app.state.demo_token}


@app.put("/api/self-service/company")
def update_company(body: CompanyInput, user: User, db: DB):
    data = body.model_dump(mode="json")
    data["keywords"] = sorted({word.casefold() for word in body.keywords})
    return save_company(db, user, data)


def notice_view(notice, matched):
    return {"id": notice.key, "title": notice.title, "deadline": notice.deadline, "status": notice.status,
            "source_url": notice.url, "release_id": notice.release_id, "matched": matched,
            "synthetic": notice.key == KEY, "scope": notice.description, "value": notice.value,
            "portal_url": notice.portal_url, "published_requirements": notice.requirements, "buyer": notice.buyer}


@app.get("/api/self-service/workspace")
def workspace(user: User, db: DB):
    profile = company(db, user["org"])
    matched = [(item, match(item, profile)) for item in opportunities(db)]
    current_time = now()
    notices = [notice_view(item, reasons) for item, reasons in matched if reasons and item.status == "active"
               and (not item.deadline or item.deadline > current_time)]
    notices.sort(key=lambda item: (not item["synthetic"], item["deadline"] or "9999-01-01", item["title"]))
    alerts = [dict(row) for row in db.execute(
        """SELECT opportunity, release_id, message, next_action, created_at, read_at
           FROM notification WHERE org = ? AND superseded_at IS NULL ORDER BY created_at DESC, release_id DESC LIMIT 50""",
        (user["org"],),
    )]
    uploads = [notice_view(private_notice(db, user["org"], row["id"]), []) for row in db.execute(
        "SELECT id FROM private_opportunity WHERE org=? ORDER BY created_at DESC LIMIT 30", (user["org"],))]
    known = {item.key: item for item, _ in matched}
    known_uploads = {item["id"]: item for item in uploads}
    for alert in alerts:
        key = alert["opportunity"]
        alert["title"] = (known[key].title if key in known else known_uploads.get(key, {}).get("title"))
        alert["synthetic"] = key == KEY

    tenders = {}
    for row in db.execute(
        "SELECT opportunity FROM pack_job WHERE org=? AND quarantined_at IS NULL GROUP BY opportunity ORDER BY MAX(created_at) DESC LIMIT 50", (user["org"],)
    ):
        key = row["opportunity"]
        notice = known.get(key) or private_notice(db, user["org"], key)
        if notice:
            pack = latest_pack(db, user["org"], key)
            tenders[key] = {**notice_view(notice, match(notice, profile)), "pack_status": pack["status"], "pack_version": pack["version"],
                            "notice_release": notice.release_id}
    return {"company": profile, "discover": (uploads + notices)[:50], "notifications": alerts,
            "tenders": list(tenders.values())}


def visible_notice(db, user, key, profile):
    private = private_notice(db, user["org"], key)
    if private:
        return private, []
    notice = latest(db, key)
    if not notice:
        raise HTTPException(404, "Opportunity not found in your workspace")
    matched = match(notice, profile)
    previous = db.execute("SELECT 1 FROM notification WHERE org=? AND opportunity=?", (user["org"], key)).fetchone()
    demo_example = key == KEY and user["id"] == DEMO_ID and user["org"] == ORG
    if not (matched or previous or demo_example or latest_pack(db, user["org"], key)):
        raise HTTPException(404, "Opportunity not found in your workspace")
    return notice, matched


@app.get("/api/self-service/opportunities/{key}")
def opportunity(key: str, user: User, db: DB):
    profile = company(db, user["org"])
    notice, matched = visible_notice(db, user, key, profile)
    pack = latest_pack(db, user["org"], key)
    provider = SyntheticProvider() if notice.key == KEY and not pack else None
    trusted = pack and identity_allows(pack, notice)
    if trusted and pack["status"] == "completed":
        doc_rows = json.loads(pack["documents"]).values()
        docs = tuple(ExtractedDocument(**{k: v for k, v in item.items() if k != "digest"}) for item in doc_rows)
        notice = pack_notice(db, user["org"], key, pack["notice_release"], docs)
        provider = FakeAnalysisProvider(pack["result"].encode())
    assessment = assess(notice, profile, provider,
                        override_documents=verified_override_documents(pack, notice) if trusted else set())
    pack_data = view(pack)
    if pack and not trusted and notice.url and pack["status"] != "identity_separated":
        if pack_data["status"] not in {"identity_pending", "identity_mismatch"}:
            pack_data["status"] = "identity_unverified"
        assessment["reason"] = "The uploaded documents are not verified against this tender. The published notice remains the basis of this assessment."
        assessment["next_action"] = ("Upload the correct buyer pack or assess these documents separately."
                                     if pack_data["status"] == "identity_mismatch" else
                                     "Check the document identifiers and confirm the tender."
                                     if pack_data["status"] == "identity_pending" else
                                     "Upload documents for the current published notice.")
    title_suggestion = None
    if pack and notice.release_id == "customer-upload":
        docs = json.loads(pack["documents"]).values()
        title_suggestion = suggested_title(text for doc in docs for text in doc["locations"].values())
    return {**notice_view(notice, matched), "suggested_title": title_suggestion, "company_version": profile["version"], "pack": pack_data,
            "assessment": assessment}


@app.post("/api/self-service/opportunities/{key}/pack", status_code=202)
def upload_pack(key: str, files: Annotated[list[UploadFile], File()], user: User, db: DB):
    notice, _ = visible_notice(db, user, key, company(db, user["org"]))
    pack, duplicates = add_pack(db, user, key, notice.release_id, read_files(files), notice=notice)
    return {"id": key, "pack": pack, "duplicates": duplicates}


@app.post("/api/self-service/opportunities/{key}/pack/{version}/confirm", status_code=202)
def confirm_pack(key: str, version: int, user: User, db: DB):
    notice, _ = visible_notice(db, user, key, company(db, user["org"]))
    pack = latest_pack(db, user["org"], key)
    if (not pack or pack["version"] != version or pack["status"] != "identity_pending"
            or pack["notice_release"] != notice.release_id):
        raise HTTPException(409, "This pack is no longer awaiting confirmation for the current notice.")
    identity = json.loads(pack["identity"])
    if identity["outcome"] != "uncertain":
        raise HTTPException(409, "A document mismatch cannot be confirmed.")
    identity["outcome"] = "confirmed"
    db.execute("UPDATE pack_job SET identity=?,status='queued' WHERE org=? AND opportunity=? AND version=?",
               (json.dumps(identity), user["org"], key, version))
    audit(db, user["org"], user["id"], "pack_identity_confirmed", f"{key}:{version}")
    return {"id": key, "pack": view(latest_pack(db, user["org"], key))}


@app.post("/api/self-service/opportunities/{key}/pack/{version}/separate", status_code=202)
def separate_pack(key: str, version: int, user: User, db: DB):
    pack = latest_pack(db, user["org"], key)
    if not pack or pack["version"] != version or pack["status"] != "identity_mismatch":
        raise HTTPException(404, "No current mismatched pack found.")
    docs = json.loads(pack["documents"]).values()
    independent = "upload-" + uuid4().hex
    title = suggested_title(text for doc in docs for text in doc["locations"].values()) or "Uploaded tender"
    db.execute("INSERT INTO private_opportunity VALUES (?,?,?,?)", (independent, user["org"], title, now()))
    result, _ = add_pack(db, user, independent, "customer-upload",
                         ((doc["filename"], doc["digest"], doc["locations"], doc["extraction_issue"]) for doc in docs))
    db.execute("UPDATE pack_job SET status='identity_separated' WHERE org=? AND opportunity=? AND version=?",
               (user["org"], key, version))
    audit(db, user["org"], user["id"], "pack_assessed_separately", f"{key}:{version}:{independent}")
    return {"id": independent, "pack": result}


@app.post("/api/self-service/tender-packs", status_code=202)
def upload_independent_pack(files: Annotated[list[UploadFile], File()], user: User, db: DB):
    documents = list(read_files(files))
    key = "upload-" + uuid4().hex
    title = suggested_title(text for _, _, locations, _ in documents for text in locations.values()) or "Uploaded tender"
    db.execute("INSERT INTO private_opportunity VALUES (?,?,?,?)", (key, user["org"], title, now()))
    pack, duplicates = add_pack(db, user, key, "customer-upload", documents)
    return {"id": key, "pack": pack, "duplicates": duplicates}


@app.patch("/api/self-service/opportunities/{key}/title")
def rename_tender(key: str, body: TenderTitle, user: User, db: DB):
    upload = private_notice(db, user["org"], key)
    if not upload:
        raise HTTPException(404, "Uploaded tender not found.")
    if upload.title != body.title:
        db.execute("UPDATE private_opportunity SET title=? WHERE org=? AND id=?",
                   (body.title, user["org"], key))
        audit(db, user["org"], user["id"], "uploaded_tender_renamed", key)
    return {"id": key, "title": body.title}


@app.post("/api/self-service/opportunities/{key}/pack/retry", status_code=202)
def retry_pack(key: str, user: User, db: DB):
    pack = latest_pack(db, user["org"], key)
    if not pack:
        raise HTTPException(404, "No pack found")
    notice, _ = visible_notice(db, user, key, company(db, user["org"]))
    if pack["status"] not in {"failed", "disabled"} or not identity_allows(pack, notice):
        raise HTTPException(409, "Only failed or disabled analysis can be retried.")
    db.execute("UPDATE pack_job SET status='queued',attempts=0,available_at=NULL,error=NULL WHERE org=? AND opportunity=? AND version=?",
               (user["org"], key, pack["version"]))
    audit(db, user["org"], user["id"], "assessment_retried", key)
    return {"status": "queued"}


@app.post("/api/self-service/notifications/{key}/{release_id}/read")
def read_notification(key: str, release_id: str, user: User, db: DB):
    result = db.execute("""UPDATE notification SET read_at = COALESCE(read_at, ?)
                           WHERE org = ? AND opportunity = ? AND release_id = ?""",
                        (now(), user["org"], key, release_id))
    if not result.rowcount:
        raise HTTPException(404, "Notification not found")
    return {"read": True}


@app.post("/api/self-service/demo-amendment")
def demo_amendment(request: Request, user: User, db: DB):
    if not request.app.state.demo_token or user["id"] != DEMO_ID:
        raise HTTPException(404)
    original = latest(db, KEY)
    if original.release_id == "synthetic-1":
        ingest(db, synthetic_notice(2, original))
    return {"release_id": "synthetic-2"}


build = Path(os.getenv("TENDERIQ_SELF_SERVICE_DIST", Path(__file__).resolve().parents[2] / "frontend" / "dist-self-service"))
if (build / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=build / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def index():
    if not (build / "self-service.html").is_file():
        raise HTTPException(503, "Build the self-service frontend")
    return FileResponse(build / "self-service.html")
