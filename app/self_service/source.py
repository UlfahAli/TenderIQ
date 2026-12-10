"""A bounded adapter for Find a Tender's public OCDS release packages."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import PurePosixPath
import re
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from app.analysis.sources import ExtractedDocument
from app.documents import extract

HOST = "www.find-tender.service.gov.uk"
PACKAGES = "/api/1.0/ocdsReleasePackages"
NOTICE_ID = re.compile(r"\d{6}-\d{4}")
MAX_DOWNLOAD = 2 * 1024 * 1024


class SourceError(RuntimeError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def official_url(url):
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.netloc == HOST
    except ValueError:
        return False


def download(url):
    if not official_url(url):
        raise SourceError("Only direct Find a Tender URLs are supported")
    try:
        request = Request(url, headers={"User-Agent": "TenderIQ prototype"})
        with build_opener(NoRedirect).open(request, timeout=8) as response:
            data = response.read(MAX_DOWNLOAD + 1)
    except OSError as error:
        raise SourceError("Find a Tender request failed") from error
    if len(data) > MAX_DOWNLOAD:
        raise SourceError("Find a Tender response exceeded the download limit")
    return data


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.astimezone(timezone.utc).isoformat() if parsed.tzinfo is not None else None
    except (ValueError, TypeError):
        return None


@dataclass(frozen=True)
class Notice:
    key: str
    release_id: str
    published: str
    title: str
    description: str
    deadline: str | None
    status: str
    url: str | None
    amended: bool
    documents: tuple[ExtractedDocument, ...] = ()
    limitations: tuple[str, ...] = ()
    portal_url: str | None = None
    value: dict | None = None
    requirements: tuple[str, ...] = ()
    document_links: tuple[str, ...] = ()
    buyer: str | None = None
    buyer_id: str | None = None
    buyer_reference: str | None = None


def public_link(value):
    try:
        parsed = urlsplit(value or "")
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username and not parsed.password:
            return value
    except (TypeError, ValueError):
        pass
    return None


def from_release(release, *, load_documents=True, fetch=download):
    tender = release.get("tender") or {}
    release_id, key = release.get("id"), release.get("ocid")
    published = timestamp(release.get("date"))
    if not (isinstance(key, str) and 0 < len(key) <= 200 and isinstance(release_id, str)
            and NOTICE_ID.fullmatch(release_id) and published and tender.get("title")):
        return None
    buyer = (release.get("buyer") or {}).get("name")
    if not buyer:
        buyer = next((party.get("name") for party in release.get("parties") or []
                      if "buyer" in (party.get("roles") or []) and party.get("name")), None)
    documents = []
    limits = ["Find a Tender does not establish whether its notice includes the entire buyer document pack."]
    if load_documents:
        links = [(index, item["url"]) for index, item in enumerate(tender.get("documents") or [])
                 if isinstance(item.get("url"), str)]
        for index, url in links[:3]:
            if not official_url(url):
                limits.append("A document is hosted outside the supported official origin.")
                continue
            filename = PurePosixPath(urlsplit(url).path).name
            if not filename.lower().endswith((".pdf", ".docx", ".xlsx")):
                limits.append("A linked document is not a direct supported file.")
                continue
            try:
                locations, issue = extract(filename, fetch(url))
            except Exception:
                limits.append("A linked document could not be downloaded or extracted.")
                continue
            documents.append(ExtractedDocument(f"{release_id}:{index}", 1, filename, locations, issue))
        if len(links) > 3:
            limits.append("Some linked documents exceed the three-file polling limit.")
    if not documents:
        limits.append("No readable tender pack is available from the notice.")
    return Notice(key, release_id, published, tender["title"][:300], (tender.get("description") or "")[:8000],
                  timestamp((tender.get("tenderPeriod") or {}).get("endDate")), tender.get("status") or "unknown",
                  f"https://{HOST}/Notice/{release_id}",
                  any(tag in (release.get("tag") or []) for tag in ("tenderAmendment", "tenderUpdate"))
                  or bool(tender.get("amendments")), tuple(documents), tuple(dict.fromkeys(limits)),
                  public_link(tender.get("submissionMethodDetails")), tender.get("value"),
                  tuple(item["description"][:1000] for item in tender.get("documents", [])
                        if item.get("documentType") in {"economicSelectionCriteria", "technicalSelectionCriteria"}
                        and isinstance(item.get("description"), str)),
                  tuple(sorted({item["url"] for item in tender.get("documents", []) if isinstance(item.get("url"), str)})),
                  buyer[:300] if isinstance(buyer, str) else None,
                  str((release.get("buyer") or {}).get("id") or "")[:300] or None,
                  str(tender.get("id") or "")[:300] or None)


def release_page(url, get=download):
    if not official_url(url) or urlsplit(url).path != PACKAGES:
        raise SourceError("Invalid Find a Tender release cursor")
    try:
        package = json.loads(get(url))
        releases = package["releases"]
        if not isinstance(releases, list) or len(releases) > 20:
            raise ValueError("Invalid release page")
        notices = [notice for release in releases if (notice := from_release(release, fetch=get))]
        cursor = (package.get("links") or {}).get("next")
        if cursor and (not official_url(cursor) or urlsplit(cursor).path != PACKAGES or cursor == url):
            raise ValueError("Invalid release cursor")
        return sorted(notices, key=lambda notice: (notice.published, notice.release_id)), cursor
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise SourceError("Find a Tender returned an invalid release package") from error


def fetch_recent(get=download):
    url = f"https://{HOST}{PACKAGES}?" + urlencode({"stages": "tender", "limit": 20})
    found = []
    for _ in range(2):
        notices, url = release_page(url, get)
        found.extend(notices)
        if not url:
            break
    return sorted(found, key=lambda notice: (notice.published, notice.release_id))
