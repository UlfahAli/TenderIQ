import json
import os
from pathlib import Path
from sqlite3 import Connection, Row
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles

from .analysis.review import (
    FindingDecision, GapProposal, GapVerdict, analysis_reassessment_required, assessment_binding,
    current_documents, decide_gap, event_view, load_run, propose_gap, require_current_analysis,
    review_finding, review_views, validate_citation,
)
from .analysis.runs import ANALYSIS_STATES, RunRequest, create_run, current_pack, run_view
from .demo import prepare_demo
from .documents import MAX_BYTES, extract
from .models import (
    Assessment, Assignment, CaseCreate, CaseView, DocumentView, Finding, Message, MessageView,
    Profile, Reason, ReleasedReport, ReviewTime,
)
from .pdf import render_report
from .store import connect, initialize, now, token_hash


@asynccontextmanager
async def lifespan(app):
    initialize()
    app.state.demo_tokens = prepare_demo() if os.getenv("BID_DEMO_DB") else {}
    yield


app = FastAPI(title="BidGenuis API", version="0.1.0", lifespan=lifespan)
origins = [origin.strip() for origin in os.getenv("BID_CORS_ORIGINS", "").split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Authorization", "Content-Type"],
)
api = APIRouter(prefix="/api/v1")
bearer = HTTPBearer(auto_error=False)
STAFF_COLUMNS = {
    "relationship_manager": "relationship_manager",
    "analyst": "analyst",
    "approver": "approver",
}
CUSTOMER_PROGRESS = {
    "draft": "draft",
    "submitted": "submitted",
    "awaiting_information": "awaiting_information",
    "released": "released",
    "archived": "archived",
}
CASE_SELECT = """SELECT cases.*,
    (SELECT name FROM users WHERE users.id = cases.relationship_manager) AS relationship_manager_name
    FROM cases"""
REWORK = ("analysing", "returned_for_correction")
PROFILE_CHANGED = "Company profile changed. Review the new profile and save a new assessment"


def database(request: Request):
    db = connect()
    try:
        db.execute("BEGIN" if request.method == "GET" else "BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


DB = Annotated[Connection, Depends(database, scope="function")]


def identity(db: DB, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    user = None
    if credentials:
        user = db.execute("SELECT id, name, org, role FROM users WHERE token_hash = ?",
                          (token_hash(credentials.credentials),)).fetchone()
    if not user:
        raise HTTPException(401, "Valid bearer token required", headers={"WWW-Authenticate": "Bearer"})
    return user


User = Annotated[Row, Depends(identity)]


def require(user, *roles):
    if user["role"] not in roles:
        raise HTTPException(403, "Role cannot perform this action")


def visible(case, user):
    role = user["role"]
    if role == "customer":
        return case["org"] == user["org"]
    if role == "administrator":
        return True
    return case[STAFF_COLUMNS[role]] == user["id"]


def get_case(db, user, case_id):
    case = db.execute(CASE_SELECT + " WHERE id = ?", (case_id,)).fetchone()
    if not case or not visible(case, user):
        raise HTTPException(404, "Case not found")
    return case


def case_view(case, user):
    if user["role"] != "customer":
        return dict(case)
    result = {key: case[key] for key in
              ("id", "title", "tier", "created_at", "due_date", "relationship_manager", "relationship_manager_name")}
    result["state"] = CUSTOMER_PROGRESS.get(case["state"], "in_progress")
    return result


def audit(db, case, user, event, version=None):
    db.execute("INSERT INTO audit (case_id, actor, event, version, created_at) VALUES (?, ?, ?, ?, ?)",
               (case["id"], user["id"], event, version, now()))


def require_state(case, *states):
    if case["state"] not in states:
        guidance = {
            "draft": "The customer must upload the tender pack and submit the case.",
            "awaiting_information": "The customer must respond to the information request and resubmit the tender.",
            "submitted": "The assigned analyst can start an assessment or import reviewed findings.",
            "analysis_failed": "The assigned analyst must retry analysis or use reviewed findings.",
            "analysing": "The assigned analyst must save the assessment before approval.",
            "first_review": "The assigned analyst must complete first review.",
            "second_review": "The independent approver must approve or return the current version.",
            "returned_for_correction": "The assigned analyst must save a corrected assessment.",
            "approved": "The relationship manager can release the current approved report.",
            "released": "The report has been released. An administrator can archive the case.",
            "archived": "The case is archived and read-only.",
        }
        raise HTTPException(409, guidance.get(case["state"], "Refresh the case and check its next action."))


def transition(db, case, user, state):
    db.execute("UPDATE cases SET state = ? WHERE id = ?", (state, case["id"]))
    audit(db, case, user, state, case["version"] or None)
    return case_view(get_case(db, user, case["id"]), user)


@app.get("/health")
def health(db: DB):
    db.execute("SELECT 1 FROM cases").fetchall()
    return {"status": "ok"}


@api.get("/me")
def me(user: User):
    return dict(user)


@api.get("/staff")
def staff_directory(db: DB, user: User):
    require(user, "administrator")
    return [dict(row) for row in db.execute(
        """SELECT id, name, role FROM users
           WHERE role IN ('relationship_manager', 'analyst', 'approver') ORDER BY name"""
    )]


def current_profile(db, org):
    return db.execute("SELECT * FROM profiles WHERE org = ?", (org,)).fetchone()


def profile_view(row):
    if not row:
        raise HTTPException(404, "Profile has not been confirmed")
    return {"profile": json.loads(row["body"]), "confirmed_at": row["confirmed_at"],
            "profile_version": row["version"]}


@api.get("/profile")
def get_profile(db: DB, user: User):
    require(user, "customer")
    return profile_view(current_profile(db, user["org"]))


@api.put("/profile")
def confirm_profile(body: Profile, db: DB, user: User):
    require(user, "customer")
    current = current_profile(db, user["org"])
    if current and json.loads(current["body"]) == body.model_dump():
        return profile_view(current)
    confirmed_at = now()
    version = uuid4().hex
    db.execute(
        """INSERT INTO profiles (org, body, confirmed_at, version) VALUES (?, ?, ?, ?)
           ON CONFLICT(org) DO UPDATE
           SET body = excluded.body, confirmed_at = excluded.confirmed_at, version = excluded.version""",
        (user["org"], body.model_dump_json(), confirmed_at, version),
    )
    return {"profile": body, "confirmed_at": confirmed_at, "profile_version": version}


@api.get("/cases", response_model=list[CaseView], response_model_exclude_unset=True)
def list_cases(db: DB, user: User):
    role = user["role"]
    if role == "administrator":
        rows = db.execute(CASE_SELECT + " ORDER BY created_at DESC")
    else:
        column = "org" if role == "customer" else STAFF_COLUMNS[role]
        key = "org" if role == "customer" else "id"
        rows = db.execute(CASE_SELECT + f" WHERE {column} = ? ORDER BY created_at DESC", (user[key],))
    return [case_view(case, user) for case in rows]


@api.post("/cases", status_code=201, response_model=CaseView, response_model_exclude_unset=True)
def create_case(body: CaseCreate, db: DB, user: User):
    require(user, "customer")
    case_id = str(uuid4())
    db.execute("INSERT INTO cases (id, org, title, tier, state, created_at) VALUES (?, ?, ?, ?, ?, ?)",
               (case_id, user["org"], body.title, body.tier, "draft", now()))
    case = get_case(db, user, case_id)
    audit(db, case, user, "created")
    return case_view(case, user)


@api.get("/cases/{case_id}", response_model=CaseView, response_model_exclude_unset=True)
def case_detail(case_id: str, db: DB, user: User):
    return case_view(get_case(db, user, case_id), user)


@api.put("/cases/{case_id}/assignment", response_model=CaseView)
def assign(case_id: str, body: Assignment, db: DB, user: User):
    require(user, "administrator")
    case = get_case(db, user, case_id)
    require_state(case, "draft", "submitted", "awaiting_information", "analysis_failed", *REWORK)
    for role in STAFF_COLUMNS:
        assignee = db.execute("SELECT role FROM users WHERE id = ?", (getattr(body, role),)).fetchone()
        if not assignee or assignee["role"] != role:
            raise HTTPException(422, f"Invalid assignee for {role}")
    db.execute("""UPDATE cases SET relationship_manager = ?, analyst = ?, approver = ?, due_date = ?
                  WHERE id = ?""", (*body.model_dump(mode="json").values(), case_id))
    audit(db, case, user, "assignment_updated")
    return case_view(get_case(db, user, case_id), user)


@api.post("/cases/{case_id}/documents", status_code=201, response_model=DocumentView)
def upload(case_id: str, file: Annotated[UploadFile, File()], db: DB, user: User):
    require(user, "customer")
    case = get_case(db, user, case_id)
    require_state(case, "draft", "awaiting_information")
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not filename or len(filename) > 180 or not filename.isprintable():
        raise HTTPException(422, "Invalid filename")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File exceeds 10 MiB")
    count = db.execute("SELECT COUNT(*) FROM documents WHERE case_id = ?", (case_id,)).fetchone()[0]
    if count >= 20:
        raise HTTPException(409, "Case document limit reached")
    try:
        locations, issue = extract(filename, data)
    except Exception:
        raise HTTPException(422, "Unsupported, invalid or unreadable tender file") from None
    version = db.execute("SELECT COALESCE(MAX(version), 0) + 1 FROM documents WHERE case_id = ? AND filename = ?",
                         (case_id, filename)).fetchone()[0]
    document_id = str(uuid4())
    db.execute("""INSERT INTO documents (id, case_id, filename, version, locations, issue)
                  VALUES (?, ?, ?, ?, ?, ?)""",
               (document_id, case_id, filename, version, json.dumps(locations), issue))
    audit(db, case, user, "document_uploaded")
    return {"id": document_id, "filename": filename, "version": version, "issue": issue}


@api.get("/cases/{case_id}/documents", response_model=list[DocumentView])
def list_documents(case_id: str, db: DB, user: User):
    get_case(db, user, case_id)
    return [dict(row) for row in db.execute(
        "SELECT id, filename, version, issue FROM documents WHERE case_id = ? ORDER BY rowid",
        (case_id,),
    )]


@api.get("/cases/{case_id}/documents/{document_id}")
def document_detail(case_id: str, document_id: str, db: DB, user: User):
    require(user, "analyst", "approver")
    get_case(db, user, case_id)
    row = db.execute("SELECT * FROM documents WHERE case_id = ? AND id = ?", (case_id, document_id)).fetchone()
    if not row:
        raise HTTPException(404, "Document not found")
    return {**dict(row), "locations": json.loads(row["locations"])}


@api.post("/cases/{case_id}/analysis-runs", status_code=202)
def request_analysis_run(case_id: str, body: RunRequest, db: DB, user: User, response: Response):
    require(user, "analyst")
    case = get_case(db, user, case_id)
    require_state(case, *ANALYSIS_STATES)
    pack = current_pack(db, case_id)
    selected_ids = set(body.document_ids)
    selected = [entry for entry in pack if entry["document_id"] in selected_ids]
    if len(selected) != len(body.document_ids):
        raise HTTPException(422, "Select distinct current document versions from this case")
    run = create_run(db, case_id, user["id"], selected, pack)
    response.headers["Cache-Control"] = "no-store"
    return run_view(run, pack)


@api.get("/cases/{case_id}/analysis-runs")
def list_analysis_runs(case_id: str, db: DB, user: User, response: Response):
    require(user, "analyst", "approver")
    get_case(db, user, case_id)
    pack = current_pack(db, case_id)
    rows = db.execute("""
        SELECT * FROM analysis_runs WHERE case_id = ? ORDER BY created_at DESC, id DESC
    """, (case_id,))
    response.headers["Cache-Control"] = "no-store"
    return [run_view(row, pack) for row in rows]


@api.get("/cases/{case_id}/analysis-runs/{run_id}")
def get_analysis_run(case_id: str, run_id: str, db: DB, user: User, response: Response):
    require(user, "analyst", "approver")
    get_case(db, user, case_id)
    row = db.execute("SELECT * FROM analysis_runs WHERE case_id = ? AND id = ?", (case_id, run_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Analysis run not found")
    response.headers["Cache-Control"] = "no-store"
    view = run_view(row, current_pack(db, case_id), include_result=True)
    if view["result"]:
        view["result"] = review_views(db, row, view["result"])
    return view


@api.get("/cases/{case_id}/analysis-runs/{run_id}/reviews")
def analysis_review_history(case_id: str, run_id: str, db: DB, user: User, response: Response):
    require(user, "analyst", "approver")
    get_case(db, user, case_id)
    load_run(db, case_id, run_id)
    response.headers["Cache-Control"] = "no-store"
    rows = db.execute("SELECT * FROM analysis_review_events WHERE run_id = ? ORDER BY id", (run_id,))
    return [event_view(row) for row in rows]


def editable_analysis_run(db, user, case_id, run_id):
    case = get_case(db, user, case_id)
    if case["state"] in ("released", "archived"):
        raise HTTPException(409, "Released tender review history is read-only")
    return load_run(db, case_id, run_id, current=True)


@api.post("/cases/{case_id}/analysis-runs/{run_id}/findings/{index}/review", status_code=201)
def record_finding_review(case_id: str, run_id: str, index: int, body: FindingDecision, db: DB, user: User):
    require(user, "analyst")
    run = editable_analysis_run(db, user, case_id, run_id)
    return review_finding(db, run, index, user["id"], body)


@api.post("/cases/{case_id}/analysis-runs/{run_id}/gaps/{index}/proposal", status_code=201)
def record_gap_proposal(case_id: str, run_id: str, index: int, body: GapProposal, db: DB, user: User):
    require(user, "analyst")
    run = editable_analysis_run(db, user, case_id, run_id)
    return propose_gap(db, run, index, user["id"], body)


@api.post("/cases/{case_id}/analysis-runs/{run_id}/gaps/{index}/verdict", status_code=201)
def record_gap_verdict(case_id: str, run_id: str, index: int, body: GapVerdict, db: DB, user: User):
    require(user, "approver")
    run = editable_analysis_run(db, user, case_id, run_id)
    return decide_gap(db, run, index, user["id"], body)


@api.put("/cases/{case_id}/documents/{document_id}/disposition")
def document_disposition(case_id: str, document_id: str, body: Reason, db: DB, user: User):
    require(user, "analyst")
    case = get_case(db, user, case_id)
    require_state(case, *REWORK, "first_review")
    result = db.execute("UPDATE documents SET disposition = ? WHERE case_id = ? AND id = ? AND issue IS NOT NULL",
                        (body.reason, case_id, document_id))
    if not result.rowcount:
        raise HTTPException(404, "Flagged document not found")
    audit(db, case, user, "document_issue_disposition_recorded")
    return {"document_id": document_id, "disposition": body.reason}


@api.post("/cases/{case_id}/actions/{action}", response_model=CaseView, response_model_exclude_unset=True)
def case_action(case_id: str, action: str, db: DB, user: User):
    case = get_case(db, user, case_id)
    actions = {
        "submit": ("customer", ("draft", "awaiting_information"), "submitted"),
        "request-information": ("relationship_manager", ("submitted", "returned_for_correction"), "awaiting_information"),
        "start-analysis": ("analyst", ("submitted", "analysis_failed"), "analysing"),
        "fail-analysis": ("analyst", ("analysing",), "analysis_failed"),
        "archive": ("administrator", ("released",), "archived"),
    }
    if action not in actions:
        raise HTTPException(404, "Action not found")
    role, states, target = actions[action]
    require(user, role)
    require_state(case, *states)
    if action == "submit" and not db.execute("SELECT 1 FROM documents WHERE case_id = ?", (case_id,)).fetchone():
        raise HTTPException(409, "Upload at least one tender document")
    return transition(db, case, user, target)


@api.get("/cases/{case_id}/messages", response_model=list[MessageView])
def messages(case_id: str, db: DB, user: User):
    require(user, "relationship_manager", "customer")
    get_case(db, user, case_id)
    return [dict(row) for row in db.execute(
        """SELECT messages.id, users.name AS author_name, users.role AS author_role, body, created_at
           FROM messages JOIN users ON users.id = messages.author
           WHERE case_id = ? ORDER BY created_at, messages.id""", (case_id,))]


@api.post("/cases/{case_id}/messages", status_code=201, response_model=MessageView)
def send_message(case_id: str, body: Message, db: DB, user: User):
    require(user, "relationship_manager", "customer")
    case = get_case(db, user, case_id)
    if case["state"] == "archived":
        raise HTTPException(409, "Archived cases cannot receive messages")
    created_at = now()
    message_id = str(uuid4())
    db.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?)",
               (message_id, case_id, user["id"], body.body, created_at))
    audit(db, case, user, "message_posted")
    return {"id": message_id, "author_name": user["name"], "author_role": user["role"],
            "body": body.body, "created_at": created_at}


def verify_assessment(body, documents, tier, profile, *, citation_documents=None):
    if citation_documents is None:
        citation_documents = documents
    sources = {key: json.loads(document["locations"]) for key, document in citation_documents.items()}
    findings = []
    for item in body.findings:
        finding = item.model_dump()
        citation = finding["citation"]
        if item.classification == "fact" and citation is None:
            raise HTTPException(422, "Factual findings require a citation")
        if item.evaluation_weight is not None and item.kind != "evaluation":
            raise HTTPException(422, "Only evaluation criteria can have an evaluation weight")
        if item.mandatory and item.kind != "requirement":
            raise HTTPException(422, "Only requirements may be marked mandatory")
        if item.eligibility != "unknown" and (
            tier != "business" or not item.mandatory or not citation or not item.eligibility_rationale
            or profile is None
        ):
            raise HTTPException(422, "Eligibility conclusions require a Business case, confirmed profile, cited mandatory requirement and rationale")
        if item.supporting_citations and not item.citation:
            raise HTTPException(422, "Supporting citations require a primary citation")
        if item.citation:
            finding["citation"] = validate_citation(item.citation, citation_documents, sources)
        finding["supporting_citations"] = [validate_citation(ref, citation_documents, sources)
                                           for ref in item.supporting_citations]
        finding.update(id=str(uuid4()), verification="excerpt_matched" if citation else "uncited")
        findings.append(finding)

    scores = []
    strategic_score = None
    if body.scores:
        if (tier != "business" or len({item.category for item in body.scores}) != 5
                or sum(item.weight for item in body.scores) != 100):
            raise HTTPException(422, "Business scores require the five distinct categories and weights totaling 100")
        for item in body.scores:
            if any(index >= len(findings) for index in item.finding_indices):
                raise HTTPException(422, "Score references a finding outside the assessment")
            evidence = [findings[index] for index in item.finding_indices]
            if item.score is not None and (
                profile is None or not evidence or any(
                    finding["verification"] != "excerpt_matched" or finding["mandatory"]
                    or finding["classification"] not in {"fact", "interpretation"}
                    for finding in evidence
                )
            ):
                raise HTTPException(422, "Individual scores require a confirmed profile and source-backed strategic evidence")
            score = item.model_dump(exclude={"finding_indices"})
            score["finding_ids"] = [finding["id"] for finding in evidence]
            scores.append(score)
        if all(item.score is not None for item in body.scores):
            strategic_score = sum(item.score * item.weight for item in body.scores) / 100

    eligibility = "insufficient_evidence"
    mandatory = {finding["eligibility"] for finding in findings if finding["mandatory"]}
    if "verified_failed" in mandatory:
        eligibility = "not_met"
    elif "unknown" not in mandatory:
        if mandatory == {"verified_met"}:
            eligibility = "requirements_met"
        elif "clarification" in mandatory:
            eligibility = "potentially_eligible"

    conclusion = None
    if body.conclusion:
        decision = body.conclusion
        indices = decision.evidence_indices
        if len(set(indices)) != len(indices) or any(
            index >= len(findings) or findings[index]["verification"] != "excerpt_matched"
            for index in indices
        ):
            raise HTTPException(422, "Choose distinct, source-backed assessment findings for the conclusion")
        if tier == "business" and eligibility == "not_met" and decision.decision != "dont_bid":
            raise HTTPException(422, "A confirmed mandatory eligibility failure requires a Don't bid conclusion")
        if tier == "business" and eligibility == "not_met" and not any(
            findings[index]["eligibility"] == "verified_failed" for index in indices
        ):
            raise HTTPException(422, "Cite a verified mandatory failure in the conclusion")
        if tier == "business" and eligibility not in {"not_met", "requirements_met"} and decision.decision != "check_first":
            raise HTTPException(422, "Use Check this first until mandatory supplier eligibility has been verified")
        if tier == "business" and decision.decision == "bid" and not all(
            index in indices for index, item in enumerate(findings) if item["mandatory"]
        ):
            raise HTTPException(422, "A Business Bid conclusion must cite every verified mandatory finding")
        conclusion = {**decision.model_dump(exclude={"evidence_indices"}),
                      "finding_ids": [findings[index]["id"] for index in indices]}

    return {
        "conclusion": conclusion,
        "summary": body.summary, "findings": findings, "scores": scores,
        "eligibility": eligibility if tier == "business" else None, "strategic_score": strategic_score,
        "profile_confirmed_at": profile["confirmed_at"] if profile and tier == "business" else None,
        "profile_version": profile["version"] if profile and tier == "business" else None,
        "document_dispositions": [
            {key: row[key] for key in ("filename", "version", "issue", "disposition")}
            for row in documents.values() if row["issue"]
        ],
    }


def report_version(db, case_id, version):
    report = db.execute("SELECT * FROM reports WHERE case_id = ? AND version = ?", (case_id, version)).fetchone()
    if not report:
        raise HTTPException(404, "Report version not found")
    return report


def report_view(report):
    return {key: report[key] for key in
            ("version", "first_by", "first_at", "second_by", "second_at", "released_at")}


def profile_outdated(case, payload, profile):
    if case["tier"] != "business":
        return False
    if "profile_version" not in payload:
        # A legacy timestamp cannot identify a retained copy of the reviewed fields.
        return bool(payload.get("profile_confirmed_at") or profile)
    return payload["profile_version"] != (profile["version"] if profile else None)


def require_current_profile(db, case, payload):
    if case["tier"] == "business" and profile_outdated(case, payload, current_profile(db, case["org"])):
        raise HTTPException(409, PROFILE_CHANGED)


@api.post("/cases/{case_id}/assessments", status_code=201)
def save_assessment(case_id: str, body: Assessment, db: DB, user: User):
    require(user, "analyst")
    case = get_case(db, user, case_id)
    profile = current_profile(db, case["org"]) if case["tier"] == "business" else None
    states = (*REWORK, "first_review")
    if body.analysis_run_id:
        states += ("submitted", "analysis_failed")
    previous = json.loads(report_version(db, case_id, case["version"])["payload"]) if case["version"] else {}
    if case["state"] in ("second_review", "approved") and (
        profile_outdated(case, previous, profile) or analysis_reassessment_required(db, case_id, previous)
        or not conclusion_confirmed(previous)
    ):
        states += ("second_review", "approved")
    require_state(case, *states)
    if "profile_version" in body.model_fields_set and body.profile_version != (profile["version"] if profile else None):
        raise HTTPException(409, PROFILE_CHANGED)
    documents = {row["id"]: row for row in db.execute("SELECT * FROM documents WHERE case_id = ?", (case_id,))}
    if previous.get("analysis") and not body.analysis_run_id:
        raise HTTPException(409, "An analysis-assisted case must retain its analysis provenance")
    if body.eligibility_checks and (
        case["tier"] != "business" or profile is None or body.profile_version != profile["version"]
        or not set(body.eligibility_checks) <= set(body.candidate_ids)
    ):
        raise HTTPException(422, "Supplier checks must reference selected findings and the current confirmed Business profile")
    if body.candidate_ids and not body.analysis_run_id:
        raise HTTPException(422, "Imported findings require an analysis run")
    if body.analysis_run_id:
        binding, reviews, gaps = assessment_binding(db, case_id, body.analysis_run_id, body.candidate_ids)
        imported = []
        for candidate_id, review in zip(body.candidate_ids, reviews, strict=True):
            finding = Finding.model_validate(review["finding"])
            if check := body.eligibility_checks.get(candidate_id):
                if not finding.mandatory:
                    raise HTTPException(422, "Supplier eligibility checks apply only to mandatory requirements")
                finding = finding.model_copy(update={"eligibility": check.status, "eligibility_rationale": check.evidence})
            imported.append(finding)
        merged = body.findings + imported
        if len(merged) > 150:
            raise HTTPException(422, "An assessment cannot exceed 150 findings")
        combined = body.model_copy(update={"findings": merged})
        payload = verify_assessment(combined, documents, case["tier"], profile,
                                    citation_documents=current_documents(db, case_id))
        payload["analysis"] = binding
        payload["analysis_notes"] = [
            {"note": item["proposal"]["report_note"], "evidence": item["proposal"]["evidence"]}
            for item in gaps if item["verdict"] and item["verdict"]["action"] == "verify"
            and item["proposal"]["report_note"]
        ]
        for finding, cid, review in zip(payload["findings"][len(body.findings):], body.candidate_ids, reviews, strict=True):
            finding["analysis_origin"] = {
                "case_id": case_id, "run_id": body.analysis_run_id, "candidate_id": cid, "review_id": review["id"],
            }
    else:
        if not body.findings:
            raise HTTPException(422, "An assessment requires at least one finding")
        payload = verify_assessment(body, documents, case["tier"], profile)
    if profile:
        db.execute(
            """INSERT INTO assessed_profiles (org, version, body, confirmed_at) VALUES (?, ?, ?, ?)
               ON CONFLICT(org, version) DO NOTHING""",
            (profile["org"], profile["version"], profile["body"], profile["confirmed_at"]),
        )
    version = case["version"] + 1
    db.execute("INSERT INTO reports (case_id, version, payload) VALUES (?, ?, ?)",
               (case_id, version, json.dumps(payload)))
    db.execute("UPDATE cases SET version = ?, state = 'first_review' WHERE id = ?", (version, case_id))
    audit(db, case, user, "assessment_saved", version)
    return {"version": version, **payload}


@api.get("/cases/{case_id}/confirmed-profile")
def assessment_profile(case_id: str, db: DB, user: User):
    require(user, "analyst", "approver", "relationship_manager")
    case = get_case(db, user, case_id)
    return profile_view(current_profile(db, case["org"]))


@api.get("/cases/{case_id}/assessments/{version}")
def get_assessment(case_id: str, version: int, db: DB, user: User):
    require(user, "analyst", "approver")
    case = get_case(db, user, case_id)
    report = report_version(db, case_id, version)
    payload = json.loads(report["payload"])
    outdated = bool(
        case["tier"] == "business" and not report["released_at"]
        and profile_outdated(case, payload, current_profile(db, case["org"]))
    )
    return {**report_view(report), **payload, "profile_outdated": outdated,
            "analysis_outdated": not report["released_at"] and analysis_reassessment_required(db, case_id, payload)}


def conclusion_confirmed(payload):
    return bool((payload.get("conclusion") or {}).get("confirmed"))


def require_conclusion(payload):
    if not conclusion_confirmed(payload):
        raise HTTPException(409, "The analyst must confirm a conclusion and save a new assessment version")


@api.get("/cases/{case_id}/review-readiness")
def review_readiness(case_id: str, db: DB, user: User):
    require(user, "analyst", "approver", "relationship_manager")
    case = get_case(db, user, case_id)
    if not case["version"]:
        return {"version": None, "review_current": False, "release_ready": False}
    report = report_version(db, case_id, case["version"])
    payload = json.loads(report["payload"])
    try:
        if not report["released_at"]:
            require_current_profile(db, case, payload)
            require_current_analysis(db, case_id, payload)
            require_conclusion(payload)
    except HTTPException as error:
        return {"version": report["version"], "review_current": False, "release_ready": False, "reason": error.detail}
    return {"version": report["version"], "review_current": True,
            "first_approved": bool(report["first_at"] and case["state"] in ("second_review", "approved", "released", "archived")),
            "second_approved": bool(report["second_at"] and case["state"] in ("approved", "released", "archived")),
            "release_ready": bool(case["state"] == "approved" and report["first_by"] and report["second_by"]
                                  and report["first_by"] != report["second_by"])}


@api.post("/cases/{case_id}/review-time", status_code=201)
def record_review_time(case_id: str, body: ReviewTime, db: DB, user: User):
    require(user, "analyst", "approver")
    case = get_case(db, user, case_id)
    if (body.activity == "independent_review") != (user["role"] == "approver"):
        raise HTTPException(403, "Select an activity for your assigned review role")
    if case["state"] in ("released", "archived"):
        raise HTTPException(409, "Record review effort before the report is released")
    db.execute("INSERT INTO review_time (case_id, actor, activity, seconds, recorded_at) VALUES (?, ?, ?, ?, ?)",
               (case_id, user["id"], body.activity, body.seconds, now()))
    return body


@api.get("/cases/{case_id}/review-time")
def review_times(case_id: str, db: DB, user: User):
    require(user, "analyst", "approver", "relationship_manager", "administrator")
    get_case(db, user, case_id)
    return [dict(row) for row in db.execute(
        "SELECT actor, activity, SUM(seconds) AS seconds FROM review_time WHERE case_id = ? GROUP BY actor, activity",
        (case_id,),
    )]


@api.post("/cases/{case_id}/assessments/{version}/first-approval")
def first_approval(case_id: str, version: int, db: DB, user: User):
    require(user, "analyst")
    case = get_case(db, user, case_id)
    require_state(case, "first_review")
    if case["version"] != version:
        raise HTTPException(409, "Review the current version")
    report = report_version(db, case_id, version)
    payload = json.loads(report["payload"])
    require_current_profile(db, case, payload)
    require_current_analysis(db, case_id, payload)
    if any(item["critical"] and not item["resolution"] for item in payload["findings"]):
        raise HTTPException(409, "Resolve or explicitly disclose each critical finding")
    if any(not item["disposition"] for item in payload["document_dispositions"]):
        raise HTTPException(409, "Record manual handling and save a new assessment for each flagged document")
    require_conclusion(payload)
    db.execute("UPDATE reports SET first_by = ?, first_at = ? WHERE case_id = ? AND version = ?",
               (user["id"], now(), case_id, version))
    return transition(db, case, user, "second_review")


@api.post("/cases/{case_id}/assessments/{version}/return")
def return_assessment(case_id: str, version: int, body: Reason, db: DB, user: User):
    require(user, "approver")
    case = get_case(db, user, case_id)
    require_state(case, "second_review")
    if case["version"] != version:
        raise HTTPException(409, "Review the current version")
    # Reasons are internal review records, outside the customer message thread.
    db.execute("UPDATE reports SET payload = json_set(payload, '$.return_reason', ?) WHERE case_id = ? AND version = ?",
               (body.reason, case_id, version))
    return transition(db, case, user, "returned_for_correction")


@api.post("/cases/{case_id}/assessments/{version}/second-approval")
def second_approval(case_id: str, version: int, db: DB, user: User):
    require(user, "approver")
    case = get_case(db, user, case_id)
    require_state(case, "second_review")
    report = report_version(db, case_id, version)
    if case["version"] != version or not report["first_by"] or report["first_by"] == user["id"]:
        raise HTTPException(409, "Independent first approval is required for the current version")
    payload = json.loads(report["payload"])
    require_current_profile(db, case, payload)
    require_current_analysis(db, case_id, payload)
    require_conclusion(payload)
    db.execute("UPDATE reports SET second_by = ?, second_at = ? WHERE case_id = ? AND version = ?",
               (user["id"], now(), case_id, version))
    return transition(db, case, user, "approved")


@api.post("/cases/{case_id}/assessments/{version}/release")
def release(case_id: str, version: int, db: DB, user: User):
    require(user, "relationship_manager")
    case = get_case(db, user, case_id)
    require_state(case, "approved")
    report = report_version(db, case_id, version)
    if case["version"] != version or not report["first_by"] or not report["second_by"] or report["first_by"] == report["second_by"]:
        raise HTTPException(409, "Both independent approvals are required for this version")
    payload = json.loads(report["payload"])
    require_current_profile(db, case, payload)
    require_current_analysis(db, case_id, payload)
    require_conclusion(payload)
    pdf = render_report(case, report, payload)
    db.execute("UPDATE reports SET released_at = ?, pdf = ? WHERE case_id = ? AND version = ?",
               (now(), pdf, case_id, version))
    return transition(db, case, user, "released")


@api.get("/cases/{case_id}/reports", response_model=list[ReleasedReport])
def released_reports(case_id: str, db: DB, user: User):
    get_case(db, user, case_id)
    rows = db.execute("""SELECT version, released_at FROM reports
                         WHERE case_id = ? AND released_at IS NOT NULL ORDER BY version DESC""", (case_id,))
    return [dict(row) for row in rows]


@api.get("/cases/{case_id}/reports/{version}/pdf",
         responses={200: {"content": {"application/pdf": {}}, "description": "Released report PDF"}},
         response_class=Response)
def download_report(case_id: str, version: int, db: DB, user: User):
    get_case(db, user, case_id)
    report = report_version(db, case_id, version)
    if not report["released_at"]:
        raise HTTPException(404, "Report version not found")
    return Response(report["pdf"], media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="tenderiq-{case_id}-v{version}.pdf"',
        "Cache-Control": "no-store",
    })


@api.get("/cases/{case_id}/audit")
def case_audit(case_id: str, db: DB, user: User):
    require(user, "administrator")
    get_case(db, user, case_id)
    return [dict(row) for row in db.execute(
        "SELECT actor, event, version, created_at FROM audit WHERE case_id = ? ORDER BY id", (case_id,))]


app.include_router(api)


@app.get("/demo-config", include_in_schema=False)
def demo_config(request: Request):
    return {"enabled": bool(request.app.state.demo_tokens)}


@app.post("/demo-session/{role}", include_in_schema=False)
def demo_session(role: str, request: Request):
    token = request.app.state.demo_tokens.get(role)
    if not token:
        raise HTTPException(404, "Demo role unavailable")
    return Response(json.dumps({"token": token}), media_type="application/json",
                    headers={"Cache-Control": "no-store"})


frontend = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if frontend.is_dir():
    @app.get("/dashboard", include_in_schema=False)
    @app.get("/auth", include_in_schema=False)
    def frontend_route():
        return FileResponse(frontend / "index.html")

    app.mount("/", StaticFiles(directory=frontend, html=True), name="frontend")
