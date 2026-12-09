from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer


def render_report(case, report, payload):
    stream = BytesIO()
    styles = getSampleStyleSheet()
    styles["Title"].textColor = HexColor("#25272D")
    styles["Heading2"].textColor = HexColor("#176657")
    story = []

    def add(content, style="BodyText"):
        story.append(Paragraph(escape(str(content)).replace("\n", "<br/>"), styles[style]))
        story.append(Spacer(1, 6))

    add("BidGenuis | Tender assessment", "Title")
    add(case["title"], "Heading2")
    add(f'{case["tier"].title()} report • Version {report["version"]}')
    add("Executive brief", "Heading2")
    add(payload["summary"])
    if case["tier"] == "business":
        add(f'Eligibility — {payload["eligibility"].replace("_", " ")}')
        score = payload["strategic_score"]
        add("Strategic suitability — incomplete" if score is None else f"Strategic suitability — {score}/100")
    add("The customer retains the final bidding decision.")
    findings = payload["findings"]
    if case["tier"] == "free":
        findings = [
            item for item in findings
            if item["kind"] in {"overview", "deadline", "requirement"} or item["critical"]
        ]
    add("Detailed analysis", "Heading2")
    for finding in findings:
        label = f'{finding["id"]} | {finding["kind"].title()}'
        if finding["mandatory"]:
            label += " | Mandatory"
        if finding["critical"]:
            label += " | Critical"
        add(label, "Heading3")
        add(finding["statement"])
        add(finding["explanation"])
        if finding["resolution"]:
            add(finding["resolution"])
        if case["tier"] == "business" and finding["mandatory"]:
            add(f'Eligibility — {finding["eligibility"].replace("_", " ")}')
            if finding["eligibility_rationale"]:
                add(finding["eligibility_rationale"])
    add("Evidence appendix", "Heading2")
    for finding in findings:
        citation = finding["citation"]
        add(f'{finding["id"]} | {finding["classification"].replace("_", " ")} | '
            f'{finding["verification"].replace("_", " ")}')
        if citation:
            add(f'{citation["filename"]} v{citation["document_version"]} • {citation["location"]}')
            add(citation["excerpt"])
    for item in payload["scores"]:
        add(f'{item["category"].replace("_", " ").title()} | Weight {item["weight"]}% | '
            f'Score {item["score"] if item["score"] is not None else "incomplete"}')
        add(item["rationale"])
    for item in payload["document_dispositions"]:
        add(f'{item["filename"]} v{item["version"]} • {item["issue"]} • {item["disposition"]}')
    add(f'First approval — {report["first_by"]} • {report["first_at"]}')
    add(f'Second approval — {report["second_by"]} • {report["second_at"]}')
    SimpleDocTemplate(stream, title="BidGenuis tender assessment").build(story)
    return stream.getvalue()
