"""Versioned schema for untrusted extraction provider output."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.documents import normalized_text

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]

FindingKind = Literal[
    "mandatory_requirement", "desirable_requirement", "submission_deadline", "key_date",
    "evaluation_criterion", "compliance_requirement", "disqualification_condition",
    "risk", "ambiguity", "conflict", "missing_referenced_document", "clarification_question",
]
Certainty = Literal["stated", "inferred", "uncertain", "missing_information"]


class ProviderModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class EvidenceReference(ProviderModel):
    document_id: ShortText
    document_version: Annotated[int, Field(ge=1)]
    location: ShortText
    excerpt: Text


class TenderDate(ProviderModel):
    original: ShortText
    normalized: date | datetime | None = None
    supersedes_previous: bool = False


class DraftFinding(ProviderModel):
    kind: FindingKind
    certainty: Certainty
    statement: Text
    evidence: Annotated[tuple[EvidenceReference, ...], Field(min_length=1, max_length=8)]
    tender_date: TenderDate | None = None
    weight_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] | None = None
    referenced_document: ShortText | None = None

    @model_validator(mode="after")
    def check_kind_specific_fields(self):
        if self.kind in {"submission_deadline", "key_date"} and self.tender_date is None:
            raise ValueError("Date findings require the original date wording")
        if self.tender_date is not None and self.kind not in {"submission_deadline", "key_date"}:
            raise ValueError("Date details are only allowed on date findings")
        if self.weight_percent is not None and self.kind != "evaluation_criterion":
            raise ValueError("A weight is only allowed on an evaluation criterion")
        if (self.referenced_document is not None) != (self.kind == "missing_referenced_document"):
            raise ValueError("A missing document finding requires the document name")
        if self.kind == "conflict":
            passages = {(item.document_id, item.document_version, item.location, normalized_text(item.excerpt))
                        for item in self.evidence}
            if len(passages) < 2:
                raise ValueError("A conflict requires distinct cited passages for both sides")
        return self


class ProviderResponse(ProviderModel):
    schema_version: Literal["1"]
    findings: Annotated[tuple[DraftFinding, ...], Field(max_length=150)]
