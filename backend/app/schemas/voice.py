"""Validated, provider-independent voice interpretation contracts."""

from typing import Literal

from pydantic import Field, StringConstraints, field_validator
from typing import Annotated

from app.schemas.common import APIModel, reject_inline_credentials

VoiceIntent = Literal[
    "REPORT_FAULT",
    "FIND_SOLUTION",
    "LOG_REPAIR",
    "VERIFY_REPAIR",
    "CHECK_PC_STATUS",
    "CHECK_EXAM_READINESS",
]
VoiceResponseKind = Literal["action", "clarification", "greeting", "help", "unsupported", "unsafe_action"]
VoiceInputMethod = Literal["wispr_flow_dictation", "manual", "other_voice", "example"]
OptionalText = Annotated[str | None, StringConstraints(max_length=1000)]


class VoiceContext(APIModel):
    previous_text: str | None = Field(default=None, max_length=1000)

    @field_validator("previous_text")
    @classmethod
    def reject_credentials(cls, value):
        return reject_inline_credentials(value)


class VoiceInterpretRequest(APIModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
    input_method: VoiceInputMethod = "manual"
    laboratory_id: int | None = Field(default=None, gt=0)
    computer_id: int | None = Field(default=None, gt=0)
    fault_id: int | None = Field(default=None, gt=0)
    context: VoiceContext | None = None

    @field_validator("text")
    @classmethod
    def reject_credentials(cls, value):
        return reject_inline_credentials(value)


class VoiceExtraction(APIModel):
    intents: list[VoiceIntent] = Field(default_factory=list, max_length=6)
    response_kind: VoiceResponseKind = "action"
    response_message: OptionalText = None
    computer_code: OptionalText = None
    laboratory_name: OptionalText = None
    application: OptionalText = None
    problem_title: OptionalText = None
    reported_symptoms: OptionalText = None
    repair_description: OptionalText = None
    verification_details: OptionalText = None
    exam_subject: OptionalText = None
    clarification_question: OptionalText = None


class VoiceStatus(APIModel):
    provider: str
    configured: bool
    fallback_enabled: bool
    wispr_flow: str
    message: str


class VoiceInterpretation(APIModel):
    source: Literal["local_rules", "live_ai"]
    input_method: VoiceInputMethod
    intents: list[VoiceIntent] = Field(default_factory=list, max_length=6)
    response_kind: VoiceResponseKind = "action"
    response_message: str | None = None
    requested_computer_code: str | None = None
    computer: dict | None = None
    computer_candidates: list[dict] = Field(default_factory=list)
    fault: dict | None = None
    fault_candidates: list[dict] = Field(default_factory=list)
    application: str | None = None
    problem_title: str | None = None
    reported_symptoms: str | None = None
    repair_description: str | None = None
    clarification_question: str | None = None
    missing_information: list[str] = Field(default_factory=list)
    possible_duplicates: list[dict] = Field(default_factory=list)
    possible_recurring: list[dict] = Field(default_factory=list)
    knowledge_matches: list[dict] = Field(default_factory=list)
    computer_status: dict | None = None
    examination_profile: dict | None = None
    readiness_assessment: dict | None = None
    readiness_available: bool = False
    confirmation_required: bool = True
    provider_message: str
