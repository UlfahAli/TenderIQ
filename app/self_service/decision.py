"""Source-backed decisions with a deliberately narrow supplier evidence model."""
from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

from app.analysis.evidence import analyse
from app.analysis.provider import AnalysisProvider, InvalidProviderResponse
from app.analysis.sources import prepare_sources
from app.documents import normalized_text
from app.self_service.source import Notice, timestamp

CREDENTIAL_REQUIREMENTS = {
    "mandatory certification: hold current cyber essentials plus": "cyber_essentials_plus",
    "mandatory licence: hold a current waste carrier licence": "waste_carrier_licence",
}
UK_TIME = ZoneInfo("Europe/London")
GUIDANCE = {
    "cyber essentials": "https://www.ncsc.gov.uk/cyberessentials/overview",
    "waste carrier licence": "https://www.gov.uk/register-renew-waste-carrier-broker-dealer-england",
}
BLOCKING_KINDS = {"conflict", "missing_referenced_document", "ambiguity"}


def match(notice, profile):
    words = set(re.findall(r"[\w-]+", normalized_text(notice.title + " " + notice.description).casefold()))
    return [word for word in profile["keywords"] if word in words]


def credential_check(requirement, profile, deadline, today):
    # Match complete, supported clauses. Alternatives and ambiguous wording need manual confirmation.
    clause = re.fullmatch(
        r"(.+) at (submission|award|contract commencement)(?: on (\d{4}-\d{2}-\d{2}))?\.",
        normalized_text(requirement).casefold(),
    )
    if not clause or clause[1] not in CREDENTIAL_REQUIREMENTS:
        return {"company_status": "unknown", "compliance_reason": "requirement_needs_review"}
    stem, stage, explicit_date = clause.groups()
    try:
        due_date = (datetime.fromisoformat(deadline).astimezone(UK_TIME).date() if stage == "submission" and deadline
                    else date.fromisoformat(explicit_date) if stage != "submission" and explicit_date else None)
    except ValueError:
        due_date = None
    if stage == "submission" and explicit_date and (due_date is None or due_date.isoformat() != explicit_date):
        return {"company_status": "unknown", "compliance_reason": "requirement_needs_review"}

    def result(status, reason):
        return {"company_status": status, "compliance_reason": reason, "required_stage": stage,
                "required_by": due_date.isoformat() if due_date else None}

    entry = profile["credentials"].get(CREDENTIAL_REQUIREMENTS[stem])
    if not entry:
        return result("unknown", "missing_supplier_evidence")
    if entry["status"] == "renewal_pending":
        return result("unknown", "renewal_pending")

    if entry["status"] == "not_held":
        return result("company_reported_failure" if stage == "submission" else "potentially_remediable", "not_held")

    expiry = date.fromisoformat(entry["expires_on"])
    if expiry < today:
        return result("company_reported_failure" if stage == "submission" else "potentially_remediable", "expired")
    if due_date is None:
        return result("unknown", "required_date_unknown")
    if expiry < due_date:
        return result("potentially_remediable", "expires_before_required_date")
    return result("company_reported_current", "valid_through_required_date")


def parse_deadline(value):
    date = timestamp(value)
    if date:
        return date
    # Only interpret the explicit UK time zones. Dates without a zone need confirmation.
    match = re.fullmatch(r"(\d{1,2} [A-Za-z]+ \d{4}) (?:at )?(\d{2}:\d{2}) (GMT|BST)", value, re.I)
    if match:
        try:
            parsed = datetime.strptime(f"{match[1]} {match[2]}", "%d %B %Y %H:%M")
            return timestamp(parsed.replace(tzinfo=timezone(timedelta(hours=match[3].upper() == "BST"))).isoformat())
        except ValueError:
            pass
    return None


def assess(notice: Notice, profile, provider: AnalysisProvider | None, *, override_documents=None):
    limitations = list(notice.limitations)
    if not notice.documents and not limitations:
        limitations.append("No tender pack is available.")
    if provider is None:
        limitations.append("Structured extraction is unavailable for this opportunity.")
    findings, deadlines, overrides = [], set(), set()
    if notice.documents and provider is not None:
        prepared = prepare_sources(notice.documents)
        limitations.extend(gap.detail for gap in prepared.gaps)
        if prepared.locations:
            try:
                checked = analyse(provider, prepared).findings
            except (InvalidProviderResponse, TimeoutError):
                checked = ()
                limitations.append("Structured extraction could not be validated.")
            for item in checked:
                if not item.all_excerpts_match:
                    limitations.append("An unsupported finding was withheld.")
                    continue
                finding = item.finding
                if finding.kind == "submission_deadline":
                    date = finding.tender_date.normalized
                    # A quote match alone cannot support a different interpreted deadline.
                    if (isinstance(date, datetime) and date.tzinfo and
                            all(finding.tender_date.original in ref.excerpt for ref in finding.evidence) and
                            parse_deadline(finding.tender_date.original) == timestamp(date.isoformat())):
                        value = timestamp(date.isoformat())
                        deadlines.add(value)
                        if finding.tender_date.supersedes_previous and any(
                            (not notice.url or ref.document_id in (override_documents or ())) and re.search(
                            r"^Buyer addendum(?: [\w-]+)? (?:replaces|supersedes) the (?:original|previous) submission deadline",
                            ref.excerpt, re.I,
                        ) for ref in finding.evidence):
                            overrides.add(value)
                    else:
                        limitations.append("A submission deadline needs clarification.")
                citations = [check.reference.model_dump()
                             for check in item.evidence_checks]
                names = {doc.document_id: doc.filename for doc in notice.documents}
                for citation in citations:
                    citation["filename"] = names[citation["document_id"]]
                findings.append({"kind": finding.kind, "statement": finding.statement, "certainty": finding.certainty,
                                 "citations": citations})
    deadline_options = sorted(deadlines | ({notice.deadline} if notice.deadline else set()))
    verified_override = len(overrides) == 1 and (not notice.url or len(deadline_options) <= 2)
    deadline = (next(iter(overrides)) if verified_override else
                deadline_options[0] if len(deadline_options) == 1 else None)
    deadline_conflict = len(deadline_options) > 1 and deadline is None
    if deadline_conflict:
        limitations.append("Conflicting submission deadlines. Confirm which one governs with the buyer.")
    if not deadline and not deadline_conflict:
        limitations.append("No confirmed submission deadline is available.")

    mandatory = [item for item in findings if item["kind"] in ("mandatory_requirement", "disqualification_condition")]
    today = datetime.now(UK_TIME).date()
    for requirement in mandatory:
        # Only evaluate literal catalogued requirements from a single source-backed assertion.
        excerpt = requirement["citations"][0]["excerpt"]
        authoritative = (requirement["certainty"] == "stated" and len(requirement["citations"]) == 1
                         and normalized_text(requirement["statement"]) == normalized_text(excerpt)
                         and re.match(r"^Mandatory(?: certification| licence)?:", excerpt, re.I))
        requirement.update(credential_check(excerpt, profile, deadline, today) if authoritative
                           else {"company_status": "unknown", "compliance_reason": "requirement_needs_review"})

    failures = [item for item in mandatory if item["company_status"] == "company_reported_failure"]
    unknown = [item for item in mandatory if item["company_status"] in {"unknown", "potentially_remediable"}]
    for item in mandatory:
        text = " ".join(ref["excerpt"].casefold() for ref in item["citations"])
        item["guidance"] = [{"label": label, "url": link} for label, link in GUIDANCE.items() if label in text]
    unresolved = [item for item in findings if item["kind"] in BLOCKING_KINDS]
    if not mandatory and findings:
        limitations.append("No mandatory checks were extracted. Confirm the pack before bidding.")
    if notice.status not in {"active", "cancelled", "complete", "unsuccessful", "withdrawn"}:
        limitations.append("The notice does not establish whether submissions are open.")
    if deadline_conflict:
        decision, reason, action = "check_first", "The sources disagree about the submission deadline. No superseding date could be verified.", "Confirm which deadline governs with the buyer."
    elif notice.status in {"cancelled", "complete", "unsuccessful", "withdrawn"} or (deadline and deadline <= datetime.now(timezone.utc).isoformat()):
        decision, reason, action = "dont_bid", "The latest notice is closed or the submission deadline has passed.", "Check the official notice."
    elif failures and not limitations and not unresolved:
        decision, reason, action = "dont_bid", "Company records indicate a stated mandatory condition is unmet: " + failures[0]["statement"], "Verify the company record before committing bid effort."
    elif failures:
        decision, reason, action = "check_first", "Company records show a potential mandatory blocker: " + failures[0]["statement"] + " The pack also has unresolved checks.", "Confirm the governing requirement and company evidence."
    elif any(item["company_status"] == "potentially_remediable" or item["compliance_reason"] == "renewal_pending"
             for item in unknown):
        decision, reason, action = "check_first", "A required credential may still be obtained or renewed.", "Confirm the evidence will be available by the buyer’s required stage."
    elif unresolved:
        decision, reason, action = "check_first", unresolved[0]["statement"], "Resolve the cited document issue before committing bid effort."
    elif unknown:
        decision, reason, action = "check_first", "Company compliance is not established for: " + unknown[0]["statement"], "Confirm the required company evidence."
    elif limitations or not mandatory:
        reason = ("The full tender pack has not been verified." if not findings else
                  limitations[0] if limitations else "The available evidence does not establish all mandatory requirements.")
        decision, action = "check_first", "Confirm the complete tender pack and any mandatory conditions."
    else:
        decision, reason, action = "bid", "Matched your preferences and the available company records cover the extracted mandatory checks.", "Verify the original evidence and decide whether to proceed."
    if not notice.documents and notice.url and decision == "check_first":
        action = "Open the buyer portal or official notice and add the complete tender pack."
    return {"decision": decision, "reason": reason, "next_action": action, "deadline": deadline,
            "deadline_options": deadline_options, "deadline_source": "buyer_addendum" if verified_override else None,
            "published_deadline": notice.deadline if notice.url else None,
            "document_deadlines": sorted(deadlines), "deadline_conflict": deadline_conflict,
            "verified_revised_deadline": deadline if verified_override and notice.url else None, "mandatory": mandatory, "findings": findings,
            "limitations": list(dict.fromkeys(limitations)), "unknown_count": len(unknown),
            "coverage": "preliminary" if not findings else ("partial" if limitations or unresolved else "document_assessment"),
            "interpretation": "Customer verification required. Company records are self-reported."}
