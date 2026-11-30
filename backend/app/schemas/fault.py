from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from app.schemas.common import APIModel, PageResponse, reject_inline_credentials
from app.schemas.computer import ComputerBrief
from app.schemas.laboratory import LaboratoryBrief
from app.schemas.repair import InputMethod, RepairRead
from app.schemas.user import UserRead

FaultSeverity = Literal["unknown", "low", "medium", "high", "critical"]
FaultStatus = Literal["open", "in_progress", "resolved", "escalated"]
NonEmptyTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240)]
RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
ReportedText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class FaultCreate(APIModel):
    computer_id: int = Field(gt=0)
    application: str | None = Field(default=None, max_length=120)
    title: NonEmptyTitle
    description: RequiredText
    reported_symptoms: ReportedText
    severity: FaultSeverity = "unknown"
    input_method: InputMethod = "manual"
    transcription: str | None = Field(default=None, max_length=10000)

    @field_validator("description", "reported_symptoms", "transcription")
    @classmethod
    def no_embedded_credentials(cls, value):
        return reject_inline_credentials(value)


class FaultStatusUpdate(APIModel):
    status: FaultStatus


class FaultRead(APIModel):
    id: int
    computer_id: int
    reported_by_id: int
    application: str | None
    title: str
    description: str
    reported_symptoms: str
    severity: FaultSeverity
    status: FaultStatus
    input_method: InputMethod
    transcription: str | None
    is_demo: bool
    reported_at: datetime
    updated_at: datetime
    resolved_at: datetime | None
    computer: ComputerBrief
    laboratory: LaboratoryBrief
    reported_by: UserRead


class FaultPage(PageResponse[FaultRead]):
    pass


class FaultHistory(FaultRead):
    repairs: list[RepairRead]


class FaultHistoryPage(PageResponse[FaultHistory]):
    pass
