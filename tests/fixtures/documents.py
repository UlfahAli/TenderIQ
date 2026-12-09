"""Generate small synthetic uploads with predictable source locations."""

from io import BytesIO
from pathlib import Path
import sys
from xml.sax.saxutils import escape
from zipfile import ZipFile

from openpyxl import Workbook
from reportlab.pdfgen.canvas import Canvas

REFERENCE = Path(__file__).with_name("synthetic-tender.txt")
EXPERIENCE = "Suppliers must provide two examples of comparable public-sector work."
CERTIFICATE = "Suppliers must provide a current Cyber Essentials Plus certificate."


def make_pdf(*pages):
    buffer = BytesIO()
    canvas = Canvas(buffer)
    for page in pages:
        text = canvas.beginText(42, 790)
        text.setFont("Helvetica", 10)
        for line in page.splitlines():
            text.textLine(line)
        canvas.drawText(text)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def make_docx(text):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as package:
        package.writestr("[Content_Types].xml", """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>""")
        package.writestr("_rels/.rels", """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>""")
        package.writestr("word/document.xml", f"""<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
<w:body><w:p><w:r><w:t>{escape(text)}</w:t></w:r></w:p><w:sectPr/></w:body></w:document>""")
    return buffer.getvalue()


def make_xlsx(text):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Requirements"
    sheet["B2"] = text
    buffer = BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


if __name__ == "__main__":
    sys.stdout.buffer.write(make_pdf(REFERENCE.read_text(encoding="utf-8")))
