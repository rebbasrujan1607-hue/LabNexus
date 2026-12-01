from datetime import datetime
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator

from app.schemas.common import APIModel, reject_inline_credentials


class HeartbeatRequest(APIModel):
    operating_system: str | None = Field(default=None, max_length=160)
    hostname: str | None = Field(default=None, max_length=255)


class DiagnosticMetricData(APIModel):
    """Optional raw resource measurements; byte values are never inferred from rounded percentages."""

    utilization_percent: float | None = Field(default=None, ge=0, le=100)
    warning_threshold: float | None = Field(default=None, ge=0, le=100)
    total_bytes: int | None = Field(default=None, ge=0)
    used_bytes: int | None = Field(default=None, ge=0)
    available_bytes: int | None = Field(default=None, ge=0)
    free_bytes: int | None = Field(default=None, ge=0)
    scope: Literal["root_volume"] | None = None


class AgentDiagnosticInput(APIModel):
    check_name: str = Field(min_length=1, max_length=80)
    check_category: str = Field(min_length=1, max_length=80)
    result: Literal["passed", "failed", "warning", "unknown", "unsupported"]
    measured_value: float | None = Field(default=None, ge=0, le=1000000000000)
    metric_data: DiagnosticMetricData | None = None
    details: str | None = Field(default=None, max_length=2000)
    checked_at: datetime

    @field_validator("details")
    @classmethod
    def reject_credentials(cls, value):
        return reject_inline_credentials(value)

    @model_validator(mode="after")
    def validate_metric_data(self):
        if self.metric_data is None:
            return self
        if self.check_name not in {"cpu_usage", "ram_usage", "disk_space"}:
            raise ValueError("Structured metric data is supported only for CPU, RAM, and disk measurements.")
        if self.metric_data.utilization_percent is not None and self.measured_value is not None:
            if abs(self.metric_data.utilization_percent - self.measured_value) > 0.01:
                raise ValueError("Structured utilization must match the recorded measurement.")
        return self


class DiagnosticBatchRequest(APIModel):
    diagnostics: list[AgentDiagnosticInput] = Field(min_length=1, max_length=100)


class MonitoringDiagnostic(APIModel):
    id: int
    check_name: str
    check_category: str
    result: str
    measured_value: float | None
    metric_data: DiagnosticMetricData | None = None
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
    connection_status: Literal["connected", "offline"]
    last_seen_at: datetime | None
    latest_diagnostic_at: datetime | None
    data_scope: Literal["agent_data"] = "agent_data"
    diagnostics: list[MonitoringDiagnostic]


class MonitoringStatusResponse(APIModel):
    items: list[MonitoringComputer]
    total: int
    generated_at: datetime


class RegisteredMonitoringDevice(APIModel):
    """Minimal directory identity and connection state; never includes diagnostics or credentials."""

    computer_id: int
    pc_code: str
    lab_name: str
    operating_system: str | None
    connection_status: Literal["online", "offline"]
    awaiting_first_connection: bool


class RegisteredMonitoringDirectory(APIModel):
    items: list[RegisteredMonitoringDevice]
    total: int
    generated_at: datetime


class MonitoringSessionCreate(APIModel):
    operator_token: SecretStr = Field(min_length=1, max_length=4096)


class MonitoringSessionStatus(APIModel):
    authenticated: bool
    expires_at: datetime | None = None
