"""Strict contracts for human reviewed troubleshooting suggestions."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class TroubleshootingStep(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)
    step_number: int = Field(ge=1, le=10)
    title: str = Field(min_length=4, max_length=100)
    instruction: str = Field(min_length=8, max_length=700)
    command: str | None = Field(default=None, min_length=1, max_length=120)
    command_environment: Literal["Windows PowerShell", "Windows Command Prompt", "macOS Terminal", "Linux Terminal", "MySQL SQL editor"] | None = None
    expected_result: str = Field(min_length=3, max_length=350)
    requires_admin: bool
    conditional_action: str | None = Field(default=None, min_length=3, max_length=500)

    @field_validator("title")
    @classmethod
    def actionable_heading(cls, value):
        if len(re.findall(r"[A-Za-z]+", value)) < 2 or re.fullmatch(
            r"(?i)(?:step|part|stage)\s*\d+|(?:next|next step|troubleshoot|check issue)", value
        ):
            raise ValueError("Use an action-specific heading")
        return value


class TroubleshootingResponse(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    steps: list[TroubleshootingStep] = Field(min_length=1, max_length=10)
    clarification: str | None = Field(default=None, max_length=350)

    @model_validator(mode="after")
    def sequential(self):
        if [s.step_number for s in self.steps] != list(range(1, len(self.steps) + 1)):
            raise ValueError("Steps must be sequential")
        return self


def troubleshooting_wire_schema():
    """Small provider schema; the full application contract is validated locally."""
    nullable_string = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    step = {
        "type": "object",
        "properties": {
            "step_number": {"type": "integer"},
            "title": {"type": "string"},
            "instruction": {"type": "string"},
            "command": nullable_string,
            "command_environment": {"anyOf": [
                {"type": "string", "enum": ["Windows PowerShell", "Windows Command Prompt",
                    "macOS Terminal", "Linux Terminal", "MySQL SQL editor"]}, {"type": "null"}]},
            "expected_result": {"type": "string"},
            "requires_admin": {"type": "boolean"},
            "conditional_action": nullable_string,
        },
        "additionalProperties": False,
    }
    step["required"] = list(step["properties"])
    return {"type": "object", "properties": {
        "steps": {"type": "array", "items": step}, "clarification": nullable_string,
    }, "required": ["steps", "clarification"], "additionalProperties": False}
