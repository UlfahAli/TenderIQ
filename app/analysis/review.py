"""Human review and immutable assessment bindings for simulated analysis."""

import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from app.documents import normalized_text
from app.models import Citation, Finding, Input, Note
from app.store import now

from .runs import current_pack
from .sources import GapSeverity

FINDING_KINDS = {
    "mandatory_requirement": "requirement", "desirable_requirement": "requirement",
    "compliance_requirement": "requirement", "submission_deadline": "deadline", "key_date": "deadline",
    "evaluation_criterion": "evaluation", "clarification_question": "clarification",
}
STALE_ANALYSIS = "Analysis inputs or review decisions changed. Save a new assessment and obtain fresh approvals."


class FindingDecision(Input):
    action: Literal["accept", "edit", "reject", "investigate"]
    reason: Note
    finding: Finding | None = None


class GapProposal(Input):
    severity: GapSeverity
    classification_rationale: Note
    investigation: Note
    resolution: Note
    evidence: list[Citation] = Field(min_length=1, max_length=8)
    report_note: Note | None = None


class GapVerdict(Input):
    proposal_id: int = Field(strict=True, ge=1)
    action: Literal["verify", "reject"]
    reason: Note


def load_run(db, case_id, run_id, *, current=False):
    row = db.execute("SELECT * FROM analysis_runs WHERE case_id = ? AND id = ?", (case_id, run_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Analysis run not found")
    if current and (row["status"] not in ("completed", "partial")
                    or json.loads(row["pack"]) != current_pack(db, case_id)):
        raise HTTPException(409, "Use a completed analysis run for the current document versions")
    return row


def current_documents(db, case_id):
    latest = {item["document_id"] for item in current_pack(db, case_id)}
    return {row["id"]: row for row in db.execute("SELECT * FROM documents WHERE case_id = ?", (case_id,))
            if row["id"] in latest}


def validate_citation(citation, documents, sources=None):
    document = documents.get(citation.document_id)
    if document is None:
        raise HTTPException(422, "Citation must reference an eligible document in this case")
    if citation.document_version is not None and citation.document_version != document["version"]:
        raise HTTPException(422, "Citation document version does not match the source")
    locations = sources[document["id"]] if sources is not None else json.loads(document["locations"])
    source = locations.get(citation.location, "")
    if normalized_text(citation.excerpt) not in normalized_text(source):
        raise HTTPException(422, "Citation excerpt does not match the selected source location")
    return {**citation.model_dump(), "filename": document["filename"], "document_version": document["version"]}


def event_view(row):
    return {**{key: row[key] for key in ("id", "run_id", "item_kind", "item_index", "actor", "action", "created_at")},
            **json.loads(row["body"])}


def latest_events(db, run_id):
    rows = db.execute("""
        SELECT event.* FROM analysis_review_events AS event
        JOIN (SELECT MAX(id) AS id FROM analysis_review_events
              WHERE run_id = ? GROUP BY item_kind, item_index) AS latest ON event.id = latest.id
        ORDER BY event.id
    """, (run_id,))
    return {(row["item_kind"], row["item_index"]): event_view(row) for row in rows}


def append_event(db, run_id, kind, index, actor, action, body):
    row = db.execute("""
        INSERT INTO analysis_review_events (run_id, item_kind, item_index, actor, action, body, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING *
    """, (run_id, kind, index, actor, action, json.dumps(body), now())).fetchone()
    return event_view(row)


def result_item(run, collection, index):
    items = (json.loads(run["result"]) if run["result"] else {}).get(collection, [])
    if not 0 <= index < len(items):
        raise HTTPException(404, "Analysis item not found")
    return items[index]


def candidate_finding(candidate):
    draft = candidate["finding"]
    refs = [Citation.model_validate(ref) for ref in draft["evidence"]]
    kind = draft["kind"]
    return Finding(kind=FINDING_KINDS.get(kind, "risk"),
                   classification="fact" if draft["certainty"] == "stated" and kind != "conflict" else "interpretation",
                   statement=draft["statement"], explanation="Reviewed against the cited tender evidence.",
                   evaluation_weight=draft.get("weight_percent") if kind == "evaluation_criterion" else None,
                   mandatory=kind == "mandatory_requirement", citation=refs[0], supporting_citations=refs[1:])


def review_finding(db, run, index, actor, body):
    candidate = result_item(run, "findings", index)
    if (body.finding is not None) != (body.action == "edit"):
        raise HTTPException(422, "Supply a corrected finding only for an edit")
    content = {"reason": body.reason}
    if body.action in ("accept", "edit"):
        if body.action == "accept" and not candidate["all_excerpts_match"]:
            raise HTTPException(409, "Correct unsupported citations before importing this suggestion")
        finding = body.finding if body.action == "edit" else candidate_finding(candidate)
        if finding.citation is None:
            raise HTTPException(422, "Reviewed suggestions require a primary citation")
        if finding.eligibility != "unknown" or finding.eligibility_rationale is not None:
            raise HTTPException(422, "Company eligibility decisions belong in the manual assessment workflow")
        docs = current_documents(db, run["case_id"])
        refs = [validate_citation(ref, docs) for ref in [finding.citation, *finding.supporting_citations]]
        if candidate["finding"]["kind"] == "conflict":
            if finding.classification == "fact":
                raise HTTPException(422, "Record conflicting evidence as an interpretation and preserve both sources")

            def key(ref):
                return (ref["document_id"], ref["document_version"], ref["location"], normalized_text(ref["excerpt"]))

            checked = {key(ref) for ref in refs}
            original = {key(check["reference"]) for check in candidate["evidence_checks"]
                        if check["status"] == "excerpt_matched"}
            if not original <= checked or len(checked) < 2:
                raise HTTPException(422, "Retain the supported conflicting passages and cite both sides")
        # Persist versions in the review, even when the editor supplied only a document ID.
        citations = [{key: value for key, value in ref.items() if key != "filename"} for ref in refs]
        content["finding"] = {**finding.model_dump(), "citation": citations[0], "supporting_citations": citations[1:]}
    return append_event(db, run["id"], "finding", index, actor, body.action, content)


def propose_gap(db, run, index, actor, body):
    result_item(run, "gaps", index)
    documents = current_documents(db, run["case_id"])
    evidence = [validate_citation(ref, documents) for ref in body.evidence]
    return append_event(db, run["id"], "gap_proposal", index, actor, "propose",
                        {**body.model_dump(), "evidence": evidence})


def decide_gap(db, run, index, actor, body):
    result_item(run, "gaps", index)
    events = latest_events(db, run["id"])
    proposal = events.get(("gap_proposal", index))
    verdict = events.get(("gap_verdict", index))
    if not proposal or proposal["id"] != body.proposal_id or (verdict and verdict["proposal_id"] == body.proposal_id):
        raise HTTPException(409, "Review the current undecided gap proposal")
    if proposal["actor"] == actor:
        raise HTTPException(403, "A different reviewer must decide this gap resolution")
    return append_event(db, run["id"], "gap_verdict", index, actor, body.action, body.model_dump())


def finding_id(run_id, index):
    return f"{run_id}:{index}"


def review_views(db, run, result):
    events = latest_events(db, run["id"])
    findings = [{**item, "candidate_id": finding_id(run["id"], index), "review": events.get(("finding", index))}
                for index, item in enumerate(result["findings"])]
    gaps = []
    for index, item in enumerate(result["gaps"]):
        proposal = events.get(("gap_proposal", index))
        verdict = events.get(("gap_verdict", index))
        if verdict and (not proposal or verdict["proposal_id"] != proposal["id"]):
            verdict = None
        gaps.append({**item, "proposal": proposal, "verdict": verdict})
    return {**result, "findings": findings, "gaps": gaps}


def assessment_binding(db, case_id, run_id, candidate_ids):
    run = load_run(db, case_id, run_id, current=True)
    view = review_views(db, run, json.loads(run["result"]))
    by_id = {item["candidate_id"]: item["review"] for item in view["findings"]}
    if not candidate_ids or len(set(candidate_ids)) != len(candidate_ids):
        raise HTTPException(422, "Select distinct reviewed findings from one analysis run")
    reviews = [by_id.get(cid) for cid in candidate_ids]
    if any(not item or item["action"] not in ("accept", "edit") for item in reviews):
        raise HTTPException(409, "Only accepted or corrected findings from this run may be imported")
    gaps = view["gaps"]
    binding = {
        "case_id": case_id, "run_id": run_id, "candidate_ids": candidate_ids,
        "finding_review_ids": [item["id"] for item in reviews],
        "gaps": [{"proposal_id": item["proposal"]["id"] if item["proposal"] else None,
                  "verdict_id": item["verdict"]["id"] if item["verdict"] else None,
                  "resolved": bool(item["verdict"] and item["verdict"]["action"] == "verify"),
                  "required": (item["severity"] != "non_critical" or
                               bool(item["proposal"] and item["proposal"]["severity"] != "non_critical"))}
                 for item in gaps],
    }
    return binding, reviews, gaps


def analysis_reassessment_required(db, case_id, payload):
    binding = payload.get("analysis")
    if not binding:
        return False
    try:
        latest, _, _ = assessment_binding(db, case_id, binding["run_id"], binding["candidate_ids"])
    except HTTPException:
        return True
    return latest != binding


def require_current_analysis(db, case_id, payload):
    binding = payload.get("analysis")
    if not binding:
        return
    if analysis_reassessment_required(db, case_id, payload):
        raise HTTPException(409, STALE_ANALYSIS)
    if any(item["required"] and not item["resolved"] for item in binding["gaps"]):
        raise HTTPException(409, "Critical or unclassified coverage gaps need independently verified resolutions")
