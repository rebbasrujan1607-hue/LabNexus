from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import APIModel


class ReadinessRequest(APIModel):
    profile_id: int = Field(gt=0)
    lab_id: int = Field(gt=0)
    computer_ids: list[int] | None = Field(default=None, min_length=1, max_length=100)


class ReadinessCheck(APIModel):
    check_name: str
    expected_result: str
    actual_result: str | None
    state: Literal["passed", "failed", "warning", "unknown", "unsupported", "missing", "stale"]
    data_source: str | None
    checked_at: datetime | None
    explanation: str


class ComputerReadiness(APIModel):
    computer_id: int
    pc_code: str
    health_status: str
    readiness_status: Literal["ready", "not_ready", "attention", "offline", "unchecked"]
    checks_passed: int
    checks_required: int
    main_issue: str
    reasons: list[str]
    checks: list[ReadinessCheck]
    is_demo: bool


class ReadinessSummary(APIModel):
    total_computers: int
    ready_computers: int
    not_ready_computers: int
    attention_computers: int
    offline_computers: int
    unchecked_computers: int
    not_confirmed_ready: int
    readiness_percentage: float
    check_failures: dict[str, dict[str, int]]


class ReadinessResponse(APIModel):
    profile: dict
    laboratory: dict
    assessment_at: datetime
    data_scope: Literal["demo_sample", "institutional"] = "demo_sample"
    is_demo: bool = True
    summary: ReadinessSummary
    computers: list[ComputerReadiness]
