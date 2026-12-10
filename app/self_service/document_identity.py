"""Conservative tender identity checks from explicit, extracted document text."""
import re

LABEL = re.compile(
    r"^\s*(?P<label>procurement (?:reference|id|identifier)|ocid|document (?:reference|identifier)|tender reference|notice (?:reference|number)|"
    r"contract reference|buyer reference|contract title|tender title|contracting authority|buyer(?: name| id| identifier)?)"
    r"\s*:\s*(?P<value>[^\n]{1,300})$", re.I | re.M,
)
NOTICE_REF = re.compile(r"\b(?:ocds-[a-z0-9]+-[a-z0-9]+|\d{6}-\d{4})\b", re.I)


def normal(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def suggested_title(locations):
    """Use only an explicit, consistent title from extracted source text."""
    titles = {}
    for text in locations:
        for match in LABEL.finditer(text):
            if match["label"].casefold() not in {"contract title", "tender title"}:
                continue
            title = " ".join(match["value"].split())
            key = normal(title)
            if key and title.isprintable() and len(title) <= 160:
                titles.setdefault(key, title)
    if len(titles) == 1:
        key, title = next(iter(titles.items()))
        if key not in {"itt", "invitation to tender", "tender", "contract", "request for proposal", "rfp"}:
            return title


def document_identity(doc, notice):
    text = "\n".join(doc["locations"].values())
    evidence = []
    conflicts = []
    strengths = set()
    if re.search(r"^\s*SYNTHETIC TEST DOCUMENT\s*$", text, re.I | re.M):
        conflicts.append("The document is explicitly marked as a synthetic test document.")
    refs = {normal(value) for value in (notice.key, notice.release_id, notice.buyer_reference) if value}
    known_notice_refs = {normal(notice.key), normal(notice.release_id)}
    for match in LABEL.finditer(text):
        label, value = match["label"].casefold(), match["value"].strip()
        normalized = normal(value)
        evidence.append(f"{label.title()}: {value}")
        if label in {"contract title", "tender title"}:
            if normalized == normal(notice.title):
                strengths.add("title")
            else:
                conflicts.append(f"The stated tender title differs: {value}.")
        elif label in {"contracting authority", "buyer", "buyer name", "buyer id", "buyer identifier"}:
            expected = notice.buyer_id if label in {"buyer id", "buyer identifier"} else notice.buyer
            if expected:
                if normalized == normal(expected):
                    strengths.add("buyer")
                else:
                    conflicts.append(f"The stated {label} differs: {value}.")
        elif normalized in refs:
            strengths.add("reference")
        elif (label in {"procurement reference", "procurement id", "procurement identifier", "ocid", "notice reference", "notice number"}
              and any(normal(item) not in known_notice_refs for item in NOTICE_REF.findall(value))):
            conflicts.append(f"The stated procurement reference differs: {value}.")
        elif label in {"contract reference", "buyer reference", "tender reference"} and notice.buyer_reference:
            conflicts.append(f"The stated {label} differs: {value}.")
    outcome = ("mismatch" if conflicts else "matched" if
               "reference" in strengths or {"title", "buyer"} <= strengths else "uncertain")
    return {"outcome": outcome, "evidence": evidence[:6], "conflicts": conflicts[:6]}


def pack_identity(documents, notice):
    if not notice or not notice.url:
        return None
    checked = {doc["document_id"]: document_identity(doc, notice) for doc in documents.values()}
    states = {doc["outcome"] for doc in checked.values()}
    outcome = "mismatch" if "mismatch" in states else "uncertain" if "uncertain" in states else "matched"
    return {"outcome": outcome, "documents": checked}
