"""Check provenance and excerpts independently of a draft's interpretation."""

from dataclasses import dataclass
from typing import Literal

from app.documents import normalized_text

from .provider import AnalysisProvider, extract_drafts
from .schemas import DraftFinding, EvidenceReference, ProviderResponse
from .sources import PreparedSources

EvidenceStatus = Literal[
    "excerpt_matched", "outside_manifest", "wrong_document_version",
    "location_not_prepared", "excerpt_mismatch",
]


@dataclass(frozen=True)
class EvidenceCheck:
    reference: EvidenceReference
    status: EvidenceStatus


@dataclass(frozen=True)
class CheckedDraft:
    finding: DraftFinding
    evidence_checks: tuple[EvidenceCheck, ...]
    interpretation_status: Literal["not_reviewed"] = "not_reviewed"

    @property
    def all_excerpts_match(self) -> bool:
        return all(check.status == "excerpt_matched" for check in self.evidence_checks)


@dataclass(frozen=True)
class DraftAnalysis:
    sources: PreparedSources
    findings: tuple[CheckedDraft, ...]


def validate_evidence(response: ProviderResponse, sources: PreparedSources) -> tuple[CheckedDraft, ...]:
    manifest = {doc.document_id: doc.version for doc in sources.manifest}
    allowed = {(item.document_id, item.document_version, item.location): normalized_text(item.text)
               for item in sources.locations}

    def check(reference: EvidenceReference) -> EvidenceCheck:
        if reference.document_id not in manifest:
            return EvidenceCheck(reference, "outside_manifest")
        if manifest[reference.document_id] != reference.document_version:
            return EvidenceCheck(reference, "wrong_document_version")
        text = allowed.get((reference.document_id, reference.document_version, reference.location))
        if text is None:
            return EvidenceCheck(reference, "location_not_prepared")
        if normalized_text(reference.excerpt) not in text:
            return EvidenceCheck(reference, "excerpt_mismatch")
        return EvidenceCheck(reference, "excerpt_matched")

    return tuple(CheckedDraft(finding, tuple(check(ref) for ref in finding.evidence))
                 for finding in response.findings)


def analyse(provider: AnalysisProvider, sources: PreparedSources) -> DraftAnalysis:
    """Extract and check draft citations. Leave verification and approval to later stages."""
    return DraftAnalysis(sources, validate_evidence(extract_drafts(provider, sources), sources))
