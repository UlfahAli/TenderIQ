"""Prepare bounded, location-preserving data from existing document extraction."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

GapSeverity = Literal["critical", "non_critical", "unclassified"]


@dataclass(frozen=True)
class ExtractedDocument:
    document_id: str
    version: int
    filename: str
    locations: Mapping[str, str]
    extraction_issue: str | None = None


@dataclass(frozen=True)
class SourceLimits:
    max_document_count: int = 20
    max_location_count: int = 1000
    max_location_characters: int = 20_000
    max_total_characters: int = 120_000

    def __post_init__(self):
        if min(self.max_document_count, self.max_location_count,
               self.max_location_characters, self.max_total_characters) < 1:
            raise ValueError("Source limits must be positive")


@dataclass(frozen=True)
class ManifestDocument:
    document_id: str
    version: int
    filename: str
    extracted_locations: int
    prepared_locations: int


@dataclass(frozen=True)
class SourceLocation:
    document_id: str
    document_version: int
    location: str
    text: str


@dataclass(frozen=True)
class CoverageGap:
    document_id: str
    document_version: int
    reason: Literal["extraction_issue", "no_readable_text", "location_too_large", "source_budget"]
    detail: str
    omitted_locations: int | None = None


@dataclass(frozen=True)
class PreparedSources:
    manifest: tuple[ManifestDocument, ...]
    locations: tuple[SourceLocation, ...]
    gaps: tuple[CoverageGap, ...]

    @property
    def coverage(self) -> Literal["complete", "partial"]:
        """Complete refers to prepared extraction, not semantic coverage."""
        return "partial" if self.gaps else "complete"


def prepare_sources(
    documents: Sequence[ExtractedDocument], limits: SourceLimits = SourceLimits(),
) -> PreparedSources:
    """Keep whole locations in input order and explicitly count omissions."""
    if not 1 <= len(documents) <= limits.max_document_count:
        raise ValueError("Document count is outside the analysis limit")
    if len({doc.document_id for doc in documents}) != len(documents):
        raise ValueError("Choose one manifest entry per document ID")
    manifest, locations, gaps = [], [], []
    used_characters = 0
    for doc in documents:
        if not doc.document_id or doc.version < 1:
            raise ValueError("A document ID and positive version are required")
        if doc.extraction_issue:
            gaps.append(CoverageGap(doc.document_id, doc.version, "extraction_issue", doc.extraction_issue))

        initial_count = len(locations)
        blank = oversized = budgeted_out = 0
        for location, source in doc.locations.items():
            if not source.strip():
                blank += 1
            elif len(source) > limits.max_location_characters:
                oversized += 1
            elif (len(locations) >= limits.max_location_count
                  or used_characters + len(source) > limits.max_total_characters):
                budgeted_out += 1
            else:
                locations.append(SourceLocation(doc.document_id, doc.version, location, source))
                used_characters += len(source)

        if blank or not doc.locations:
            gaps.append(CoverageGap(doc.document_id, doc.version, "no_readable_text",
                                    "One or more source locations have no readable text.", blank))
        if oversized:
            gaps.append(CoverageGap(doc.document_id, doc.version, "location_too_large",
                                    "Whole locations exceeded the per-location size limit.", oversized))
        if budgeted_out:
            gaps.append(CoverageGap(doc.document_id, doc.version, "source_budget",
                                    "Whole locations exceeded the total analysis input budget.", budgeted_out))
        manifest.append(ManifestDocument(doc.document_id, doc.version, doc.filename,
                                         len(doc.locations), len(locations) - initial_count))
    return PreparedSources(tuple(manifest), tuple(locations), tuple(gaps))
