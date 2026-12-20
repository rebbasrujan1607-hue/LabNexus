"""Validated, provider-independent voice interpretation contracts."""

from typing import Literal

from pydantic import Field, StringConstraints, field_validator
from typing import Annotated

from app.schemas.common import APIModel, reject_inline_credentials
from app.schemas.voice_guidance import VoiceGuidance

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


def safe_voice_validation_details(errors: list[dict]) -> list[dict]:
    """Describe invalid fields without echoing submitted text or arbitrary keys."""
    fields = {"text", "input_method", "laboratory_id", "computer_id", "fault_id", "context",
              "previous_text", "external_ai_consent", "consent_session_id"}
    messages = {
        "missing": "This field is required.",
        "extra_forbidden": "This field is not supported. Restart LabNexus if versions differ.",
        "string_too_long": "This text exceeds the allowed length.",
        "string_too_short": "Enter some text.",
        "string_pattern_mismatch": "The session reference is invalid. Sign in again.",
        "value_error": "Remove credentials from the text before submitting.",
    }
    details = []
    for error in errors:
        location = [part for part in error.get("loc", ()) if part in fields]
        kind = error.get("type", "")
        details.append({"location": location or ["request"], "type": kind,
                        "message": messages.get(kind, "Check the value of this field.")})
    return details


class VoiceContext(APIModel):
    previous_text: str | None = Field(default=None, max_length=1000)

    @field_validator("previous_text")
    @classmethod
    def reject_credentials(cls, value):
        return reject_inline_credentials(value)


class VoiceInterpretRequest(APIModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=3000)]
    input_method: VoiceInputMethod | None = None
    laboratory_id: int | None = Field(default=None, gt=0)
    computer_id: int | None = Field(default=None, gt=0)
    fault_id: int | None = Field(default=None, gt=0)
    context: VoiceContext | None = None
    external_ai_consent: bool = False
    consent_session_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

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
    contract_version: Literal["voice-2"] = "voice-2"
    provider: str
    configured: bool
    fallback_enabled: bool
    wispr_flow: str
    message: str
    isolated_full_demo: bool = False


class VoiceInterpretation(APIModel):
    source: Literal["local_rules", "live_ai"]
    input_method: VoiceInputMethod | None = None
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
    guidance: VoiceGuidance | None = None
    provider_message: str
