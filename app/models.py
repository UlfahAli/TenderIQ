from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
Percent = Annotated[int, Field(strict=True, ge=0, le=100)]
Tier = Literal["free", "professional", "business"]
Classification = Literal["fact", "interpretation", "assumption", "missing_evidence"]
FindingKind = Literal["deadline", "requirement", "evaluation", "risk", "clarification", "overview"]
Category = Literal["experience", "delivery_capacity", "financial_suitability", "strategic_alignment", "commercial_attractiveness"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CaseCreate(Input):
    title: Short
    tier: Tier = "free"


class Assignment(Input):
    relationship_manager: Short
    analyst: Short
    approver: Short
    due_date: date | None = None


class Profile(Input):
    capabilities: Note
    experience: Note
    certifications: Note
    delivery_capacity: Note
    financial_suitability: Note
    commercial_objectives: Note


class Reason(Input):
    reason: Note


class Message(Input):
    body: Note


class Citation(Input):
    document_id: Short
    location: Short
    excerpt: Note
    document_version: Annotated[int, Field(strict=True, ge=1)] | None = None


class Finding(Input):
    kind: FindingKind
    classification: Classification
    statement: Note
    explanation: Note
    citation: Citation | None = None
    supporting_citations: list[Citation] = Field(default_factory=list, max_length=7)
    evaluation_weight: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] | None = None
    mandatory: bool = False
    critical: bool = False
    resolution: Note | None = None
    eligibility: Literal["verified_met", "verified_failed", "clarification", "unknown"] = "unknown"
    eligibility_rationale: Note | None = None


class ScoreInput(Input):
    category: Category
    weight: Percent
    score: Percent | None = None
    rationale: Note
    finding_indices: list[Annotated[int, Field(strict=True, ge=0)]] = Field(default_factory=list, max_length=30)


class Conclusion(Input):
    decision: Literal["bid", "dont_bid", "check_first"]
    reasons: Note
    limitations: Note
    next_actions: list[Note] = Field(min_length=1, max_length=8)
    confirmed: Annotated[bool, Field(strict=True)]
    evidence_indices: list[Annotated[int, Field(strict=True, ge=0)]] = Field(min_length=1, max_length=20)


class ReviewTime(Input):
    activity: Literal["triage", "evidence_verification", "finding_review", "gap_investigation",
                      "assessment_preparation", "independent_review", "rework"]
    seconds: Annotated[int, Field(strict=True, ge=1, le=14400)]


class EligibilityCheck(Input):
    status: Literal["verified_met", "verified_failed", "clarification"]
    evidence: Note


class Assessment(Input):
    summary: Note
    conclusion: Conclusion | None = None
    findings: list[Finding] = Field(max_length=150)
    scores: list[ScoreInput] = Field(default_factory=list, max_length=5)
    profile_version: Short | None = None
    analysis_run_id: Short | None = None
    candidate_ids: list[Short] = Field(default_factory=list, max_length=150)
    eligibility_checks: dict[Short, EligibilityCheck] = Field(default_factory=dict, max_length=150)


class CaseView(BaseModel):
    id: str
    title: str
    tier: Tier
    state: str
    created_at: str
    due_date: date | None
    relationship_manager: str | None
    relationship_manager_name: str | None = None
    org: str | None = None
    analyst: str | None = None
    approver: str | None = None
    version: int | None = None


class DocumentView(BaseModel):
    id: str
    filename: str
    version: int
    issue: str | None


class MessageView(BaseModel):
    id: str
    author_name: str
    author_role: str
    body: str
    created_at: str


class ReleasedReport(BaseModel):
    version: int
    released_at: str
