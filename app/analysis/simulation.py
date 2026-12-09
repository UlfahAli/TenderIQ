"""Bind scripted synthetic reference answers to available source locations."""

import json

from app.documents import normalized_text

from .provider import FakeAnalysisProvider


class SyntheticFixtureMismatch(ValueError):
    pass


KINDS = {
    "deadline_conflict": ("conflict", "uncertain"),
    "mandatory": ("mandatory_requirement", "stated"),
    "desirable": ("desirable_requirement", "stated"),
    "supporting_documents": ("compliance_requirement", "stated"),
    "disqualification": ("disqualification_condition", "stated"),
    "ambiguity": ("ambiguity", "uncertain"),
    "missing_information": ("missing_referenced_document", "missing_information"),
    "evaluation": ("evaluation_criterion", "stated"),
}


def scripted_provider(reference, sources):
    locations = [(item, normalized_text(item.text)) for item in sources.locations]
    findings = []
    for answer in reference["findings"]:
        if answer["kind"] not in KINDS:
            continue
        evidence = []
        for citation in answer["sources"]:
            excerpt = citation["excerpt"]
            source = next((item for item, text in locations if normalized_text(excerpt) in text), None)
            if source is None:
                break
            evidence.append({"document_id": source.document_id, "document_version": source.document_version,
                             "location": source.location, "excerpt": excerpt})
        else:
            kind, certainty = KINDS[answer["kind"]]
            finding = {"kind": kind, "certainty": certainty, "statement": answer["answer"], "evidence": evidence}
            if kind == "evaluation_criterion":
                for source in evidence:
                    criterion, weight = source["excerpt"].rsplit(": ", 1)
                    findings.append({**finding, "statement": criterion, "evidence": [source],
                                     "weight_percent": float(weight.removesuffix("%."))})
                continue
            if kind == "missing_referenced_document":
                finding["referenced_document"] = "Appendix B"
            findings.append(finding)
            if answer["kind"] == "deadline_conflict":
                for source in evidence:
                    wording = source["excerpt"]
                    findings.append({**finding, "kind": "submission_deadline", "statement": wording,
                                     "evidence": [source], "tender_date": {"original": wording}})
                findings.append({**finding, "kind": "clarification_question",
                                 "statement": "Which of the two submission deadlines governs?"})
    if not findings:
        raise SyntheticFixtureMismatch("No scripted findings matched")
    return FakeAnalysisProvider(json.dumps({"schema_version": "1", "findings": findings}).encode("utf-8"))
