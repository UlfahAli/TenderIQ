from io import BytesIO
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from openpyxl import load_workbook
from pypdf import PdfReader

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 500_000


def normalized_text(value):
    return " ".join(value.split())


def extract(filename, data):
    extension = filename.rsplit(".", 1)[-1].lower()
    if extension not in {"pdf", "docx", "xlsx"}:
        raise ValueError("Supported types are PDF, DOCX and XLSX")
    locations = {}
    issue = None
    if extension == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("File contents do not match PDF")
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            return {}, "Password-protected PDF"
        if len(reader.pages) > 150:
            return {}, "PDF exceeds the 150-page extraction limit"
        total = 0
        for index, page in enumerate(reader.pages, 1):
            value = (page.extract_text() or "").strip()
            total += len(value)
            if total > MAX_CHARS:
                return {}, "Extracted text exceeds the character limit"
            if value:
                locations[f"page:{index}"] = value
            else:
                issue = "One or more PDF pages have no extractable text"
    else:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if (len(entries) > 1000 or sum(e.file_size for e in entries) > 40 * 1024 * 1024
                    or any(e.flag_bits & 1 or "vbaproject" in e.filename.lower() for e in entries)):
                raise ValueError("Unsupported or oversized Office archive")
            names = set(archive.namelist())
            expected = "word/document.xml" if extension == "docx" else "xl/workbook.xml"
            if expected not in names or "[Content_Types].xml" not in names:
                raise ValueError("File contents do not match the Office format")
            if extension == "docx":
                root = fromstring(archive.read(expected))
                ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
                for index, paragraph in enumerate(root.iter(f"{ns}p"), 1):
                    value = "".join(node.text or "" for node in paragraph.iter(f"{ns}t")).strip()
                    if value:
                        locations[f"paragraph:{index}"] = value
                if root.find(f".//{ns}drawing") is not None:
                    issue = "Word document contains drawings or images that require manual review"
        if extension == "xlsx":
            book = load_workbook(BytesIO(data), read_only=True, data_only=False, keep_links=False)
            try:
                if len(book.worksheets) > 30:
                    return {}, "Workbook exceeds the 30-worksheet extraction limit"
                for sheet in book.worksheets:
                    sheet.reset_dimensions()
                    for index, row in enumerate(sheet.iter_rows(), 1):
                        if index > 5000 or len(row) > 100:
                            return {}, "Worksheet exceeds extraction bounds"
                        for cell in row:
                            if cell.value is not None:
                                locations[f"sheet:{sheet.title}!{cell.coordinate}"] = str(cell.value)
                                if cell.data_type == "f":
                                    issue = "Workbook contains formulas that require manual review"
                        if len(locations) > 15000:
                            return {}, "Workbook exceeds the cell extraction limit"
            finally:
                book.close()
    if sum(map(len, locations.values())) > MAX_CHARS:
        return {}, "Extracted text exceeds the character limit"
    return locations, issue or (None if locations else "No readable text found")
