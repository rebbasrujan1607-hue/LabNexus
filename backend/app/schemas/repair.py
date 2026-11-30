from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, StringConstraints, field_validator

from app.schemas.common import APIModel, PageResponse, reject_inline_credentials

InputMethod = Literal["wispr_flow_dictation", "manual", "monitoring_agent", "other_voice"]
RepairOutcome = Literal["verified", "failed"]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10000)]
VerificationText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class RepairCreate(APIModel):
    fault_id: int = Field(gt=0)
    repair_description: Description
    input_method: InputMethod = "manual"
    transcription: str | None = Field(default=None, max_length=10000)

    @field_validator("repair_description", "transcription")
    @classmethod
    def no_embedded_credentials(cls, value):
        return reject_inline_credentials(value)


class RepairVerify(APIModel):
    outcome: RepairOutcome
    verification_details: VerificationText
    confirmed: Literal[True]

    @field_validator("verification_details")
    @classmethod
    def no_embedded_credentials(cls, value):
        return reject_inline_credentials(value)


class RepairRead(APIModel):
    id: int
    fault_id: int
    performed_by_id: int
    repair_description: str
    verification_details: str | None
    verification_status: Literal["unverified", "verified", "failed"]
    verified_by_id: int | None
    verified_at: datetime | None
    input_method: InputMethod
    transcription: str | None
    is_demo: bool
    created_at: datetime
    updated_at: datetime
    knowledge_entry_id: int | None = None


class RepairPage(PageResponse[RepairRead]):
    pass
