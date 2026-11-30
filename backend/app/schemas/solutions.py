"""Contracts for read-only, explainable solution retrieval."""

from datetime import datetime
from typing import Literal

from pydantic import Field, StringConstraints, model_validator
from typing import Annotated

from app.schemas.common import APIModel, PageResponse, reject_inline_credentials
from app.schemas.laboratory import LaboratoryBrief
from app.schemas.user import UserRead

SolutionText = Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=2000)]


class SolutionSearchRequest(APIModel):
    query: SolutionText = None
    application: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=120)] = None
    reported_symptoms: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=1000)] = None
    computer_id: int | None = Field(default=None, gt=0)
    laboratory_id: int | None = Field(default=None, gt=0)
    fault_id: int | None = Field(default=None, gt=0)
    limit: int = Field(default=5, ge=1, le=20)

    @model_validator(mode="after")
    def validate_search(self):
        if not any((self.query, self.application, self.reported_symptoms)):
            raise ValueError("Provide a query, application, or reported symptoms.")
        for value in (self.query, self.application, self.reported_symptoms):
            reject_inline_credentials(value)
        return self


class DiagnosticCompatibility(APIModel):
    status: Literal["supporting_evidence", "conflicting_evidence", "insufficient_evidence"]
    supporting_evidence: list[dict] = Field(default_factory=list)
    conflicting_evidence: list[dict] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)


class SolutionMatch(APIModel):
    id: int
    application: str | None
    problem_title: str
    symptoms: str
    solution: str
    verification_details: str
    verified_by: UserRead
    verified_at: datetime
    source_computer_id: int
    source_pc_code: str
    source_lab: LaboratoryBrief
    associated_fault_id: int
    associated_repair_id: int
    source_location: Literal["same_computer", "same_laboratory", "another_laboratory", "unspecified"]
    match_category: Literal["strong_match", "related_issue", "limited_match"]
    match_explanation: str
    diagnostic_compatibility: DiagnosticCompatibility
    applicability_limitations: list[str] = Field(default_factory=list)
    is_demo: bool


class SolutionSearchResponse(APIModel):
    query: str
    items: list[SolutionMatch]
    total: int
    limit: int
    no_results_message: str | None = None
    demo_data: bool = True


class SolutionSearchPage(PageResponse[SolutionMatch]):
    pass
