from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from app.schemas.common import APIModel, reject_inline_credentials


class HeartbeatRequest(APIModel):
    operating_system: str | None = Field(default=None, max_length=160)
    hostname: str | None = Field(default=None, max_length=255)


class AgentDiagnosticInput(APIModel):
    check_name: str = Field(min_length=1, max_length=80)
    check_category: str = Field(min_length=1, max_length=80)
    result: Literal["passed", "failed", "warning", "unknown", "unsupported"]
    measured_value: float | None = Field(default=None, ge=0, le=1000000000000)
    details: str | None = Field(default=None, max_length=2000)
    checked_at: datetime

    @field_validator("details")
    @classmethod
    def reject_credentials(cls, value):
        return reject_inline_credentials(value)


class DiagnosticBatchRequest(APIModel):
    diagnostics: list[AgentDiagnosticInput] = Field(min_length=1, max_length=100)


class MonitoringDiagnostic(APIModel):
    id: int
    check_name: str
    check_category: str
    result: str
    measured_value: float | None
    details: str | None
    checked_at: datetime
    received_at: datetime
    data_source: str
    is_stale: bool


class MonitoringComputer(APIModel):
    computer_id: int
    pc_code: str
    lab_name: str
    operating_system: str | None
    status: str
    last_seen_at: datetime | None
    latest_diagnostic_at: datetime | None
    data_scope: Literal["agent_data"] = "agent_data"
    diagnostics: list[MonitoringDiagnostic]


class MonitoringStatusResponse(APIModel):
    items: list[MonitoringComputer]
    total: int
    generated_at: datetime
