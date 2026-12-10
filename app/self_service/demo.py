"""A deterministic extraction adapter for a labelled synthetic PDF reference pack."""
from datetime import datetime, timedelta, timezone
from io import BytesIO

from reportlab.pdfgen.canvas import Canvas

from app.analysis.schemas import ProviderResponse, DraftFinding, EvidenceReference, TenderDate
from app.analysis.sources import ExtractedDocument
from app.documents import extract
from app.self_service.source import Notice

KEY = "synthetic-westmere"
ORG = "Synthetic Westmere Supplier"

LABELS = {
    "Mandatory certification:": "mandatory_requirement",
    "Mandatory licence:": "mandatory_requirement",
    "Mandatory:": "mandatory_requirement",
    "Desirable:": "desirable_requirement",
    "Buyer addendum:": "risk",
    "Material risk:": "risk",
    "Contract ambiguity:": "ambiguity",
}


class SyntheticProvider:
    def extract(self, sources):
        findings = []
        for location in sources.locations:
            for line in location.text.splitlines():
                override = line.startswith("Buyer addendum 01 replaces the original submission deadline: ")
                if line.startswith("Submission deadline: ") or override:
                    original = line.split(": ", 1)[1]
                    date = TenderDate(original=original, normalized=datetime.fromisoformat(original),
                                      supersedes_previous=override)
                    kind = "submission_deadline"
                else:
                    date = None
                    kind = next((kind for prefix, kind in LABELS.items() if line.startswith(prefix)), None)
                missing_doc = None
                if line.startswith("Missing appendix: "):
                    kind = "missing_referenced_document"
                    missing_doc = line.removeprefix("Missing appendix: ")
                if kind:
                    evidence = EvidenceReference(document_id=location.document_id, document_version=location.document_version,
                                                 location=location.location, excerpt=line)
                    findings.append(DraftFinding(kind=kind, certainty="stated", statement=line,
                                                evidence=(evidence,), tender_date=date, referenced_document=missing_doc))
        return ProviderResponse(schema_version="1", findings=tuple(findings)).model_dump_json().encode()


def pdf_document(doc_id, version, filename, lines):
    buffer = BytesIO()
    canvas = Canvas(buffer)
    text = canvas.beginText(36, 780)
    text.setFont("Helvetica", 9)
    for line in lines:
        text.textLine(line)
    canvas.drawText(text)
    canvas.save()
    locations, issue = extract(filename, buffer.getvalue())
    return ExtractedDocument(doc_id, version, filename, locations, issue)


def synthetic_notice(version=1, original=None, *, conflict=False):
    published = datetime.now(timezone.utc).replace(microsecond=0)
    if original:
        due = datetime.fromisoformat(original.deadline) + timedelta(days=3)
        # Keep deterministic ordering even when an amendment is replayed immediately.
        published = max(published, datetime.fromisoformat(original.published) + timedelta(seconds=1))
    else:
        due = (published + timedelta(days=14)).replace(hour=12, minute=0, second=0)
    deadline = due.isoformat()
    lines = [
        "SYNTHETIC: Westmere Council cloud hosting",
        "Submission deadline: " + deadline,
        "Mandatory certification: Hold current Cyber Essentials Plus at submission.",
        "Mandatory licence: Hold a current waste carrier licence at submission.",
        "Material risk: Budget for weekend incident cover.",
    ]
    if version > 1:
        lines.insert(1, "Buyer addendum 01 replaces the original deadline and reissues the tender pack.")
    if conflict:
        lines.append("Submission deadline: " + (due - timedelta(days=2)).isoformat())
    title = "Synthetic Westmere cloud hosting"
    doc = pdf_document(KEY, version, "Westmere ITT and addendum.pdf" if version > 1 else "Westmere ITT.pdf", lines)
    return Notice(KEY, f"synthetic-{version}", published.isoformat(), title, "Cloud hosting, managed support and licensed disposal of retired hardware.",
                  deadline, "active", None, version > 1, (doc,))
