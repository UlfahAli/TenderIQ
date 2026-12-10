from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def render_report(case, report, payload):
    stream = BytesIO()
    styles = getSampleStyleSheet()
    styles["Title"].textColor = HexColor("#25272D")
    styles["Heading2"].textColor = HexColor("#176657")
    story = []

    def add(content, style="BodyText"):
        story.append(Paragraph(escape(str(content)).replace("\n", "<br/>"), styles[style]))
        story.append(Spacer(1, 6))

    def add_citation(citation):
        add(f'{citation["filename"]} v{citation["document_version"]} • {citation["location"]}')
        add(citation["excerpt"])

    add("TenderIQ | Tender assessment", "Title")
    add(case["title"], "Heading2")
    add(f'{case["tier"].title()} report • Version {report["version"]}')
    conclusion = payload.get("conclusion")
    if conclusion:
        labels = {"bid": "Bid", "dont_bid": "Don't bid", "check_first": "Check this first"}
        add(labels[conclusion["decision"]], "Heading2")
        add(conclusion["reasons"])
        if case["tier"] == "professional":
            add("Tender-specific assessment. Supplier eligibility has not been verified.")
        add("Limitations: " + conclusion["limitations"])
        for index, action in enumerate(conclusion["next_actions"], 1):
            add(f"{index}. {action}")
        evidence = set(conclusion["finding_ids"])
        for finding in payload["findings"]:
            if finding["id"] in evidence:
                for citation in [finding["citation"], *finding.get("supporting_citations", [])]:
                    add_citation(citation)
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
    criteria = [item for item in findings if item["kind"] == "evaluation"]
    if criteria:
        add("Tender evaluation criteria", "Heading2")
        table = Table([["Criterion", "Weight"]] + [
            [Paragraph(escape(item["statement"]), styles["BodyText"]),
             f'{item["evaluation_weight"]:g}%' if item.get("evaluation_weight") is not None else "Not stated"]
            for item in criteria
        ], colWidths=[350, 85], repeatRows=1)
        table.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), HexColor("#e9f5ef")),
                                   ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        story.append(table)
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
        add(f'{finding["id"]} | {finding["classification"].replace("_", " ")} | '
            f'{finding["verification"].replace("_", " ")}')
        if finding["citation"]:
            add_citation(finding["citation"])
        for citation in finding.get("supporting_citations", []):
            add_citation(citation)
    if payload.get("analysis_notes"):
        add("Reviewed limitations and uncertainties", "Heading2")
        for item in payload["analysis_notes"]:
            add(item["note"])
            for citation in item["evidence"]:
                add_citation(citation)
    for item in payload["scores"]:
        add(f'{item["category"].replace("_", " ").title()} | Weight {item["weight"]}% | '
            f'Score {item["score"] if item["score"] is not None else "incomplete"}')
        add(item["rationale"])
    for item in payload["document_dispositions"]:
        add(f'{item["filename"]} v{item["version"]} • {item["issue"]} • {item["disposition"]}')
    add(f'First approval — {report["first_by"]} • {report["first_at"]}')
    add(f'Second approval — {report["second_by"]} • {report["second_at"]}')
    SimpleDocTemplate(stream, title="TenderIQ tender assessment").build(story)
    return stream.getvalue()
