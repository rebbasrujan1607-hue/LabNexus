"""Validation for subject profile check requirements."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from app.models.constants import DIAGNOSTIC_CHECK_NAMES


class CheckRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_name: str
    expected_result: Literal["passed", "failed", "warning", "unknown", "unsupported"]

    @field_validator("check_name")
    @classmethod
    def check_name_is_supported(cls, value: str) -> str:
        if value not in DIAGNOSTIC_CHECK_NAMES:
            raise ValueError(f"Unsupported diagnostic check name: {value}")
        return value
