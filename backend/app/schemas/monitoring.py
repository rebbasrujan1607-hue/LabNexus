from datetime import datetime
from typing import Literal
import re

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
    display_name: str | None = None
    description: str | None = None
    monitoring_enabled: bool = True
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
    display_name: str | None = None
    created_at: datetime
    connection_status: Literal["online", "offline"]
    awaiting_first_connection: bool
    diagnostic_status: Literal["healthy", "attention", "critical", "offline", "unchecked"]
    diagnostic_data_state: Literal["current", "stale", "unavailable"] = "unavailable"
    last_seen_at: datetime | None = None
    credential_status: Literal["active", "awaiting_enrollment", "enrollment_expired", "revoked", "deactivated"]
    monitoring_enabled: bool = True


class RegisteredMonitoringDirectory(APIModel):
    items: list[RegisteredMonitoringDevice]
    total: int
    generated_at: datetime


class MonitoringSessionCreate(APIModel):
    operator_token: SecretStr = Field(min_length=1, max_length=4096)


class MonitoringSessionStatus(APIModel):
    authenticated: bool
    expires_at: datetime | None = None


class MonitoringOperatorLab(APIModel):
    id: int
    lab_code: str
    name: str
    location: str


class MonitoringOperatorLabPage(APIModel):
    items: list[MonitoringOperatorLab]


class EligibleMonitoringComputer(APIModel):
    computer_id: int
    pc_code: str
    display_name: str | None
    lab_id: int
    lab_name: str
    operating_system: str | None
    credential_status: Literal["available", "revoked", "deactivated", "deleted"]


class EligibleMonitoringComputerPage(APIModel):
    items: list[EligibleMonitoringComputer]


class MonitoringDeviceProvisionRequest(APIModel):
    existing_computer_id: int | None = Field(default=None, gt=0)
    lab_id: int | None = Field(default=None, gt=0)
    pc_code: str | None = Field(default=None, min_length=1, max_length=32)
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    operating_system: Literal["Windows", "macOS", "Linux"] | None = None
    description: str | None = Field(default=None, max_length=1000)
    check_interval_seconds: int = Field(default=60, ge=10, le=3600)
    confirm_reprovision: bool = False

    @field_validator("pc_code")
    @classmethod
    def validate_pc_code(cls, value):
        if value is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,31}", value.strip()):
            raise ValueError("Computer code must use letters, numbers, dots, underscores, or hyphens.")
        return value.strip() if value else value

    @field_validator("display_name", "description")
    @classmethod
    def clean_metadata(cls, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            return None
        return reject_inline_credentials(value)

    @model_validator(mode="after")
    def validate_mode(self):
        if self.existing_computer_id is None and (self.lab_id is None or not self.pc_code or not self.display_name or self.operating_system is None):
            raise ValueError("New device registration requires laboratory, computer code, display name, and operating system.")
        if self.existing_computer_id is not None and any((self.lab_id is not None, self.pc_code is not None, self.display_name is not None)):
            raise ValueError("Existing-device provisioning must use existing_computer_id without new-computer fields.")
        if self.confirm_reprovision and self.existing_computer_id is None:
            raise ValueError("Reprovision confirmation applies only to an existing device.")
        return self


class AgentEnrollmentRequest(APIModel):
    enrollment_token: SecretStr = Field(min_length=32, max_length=512)


class DeviceRevocationRequest(APIModel):
    confirm: Literal[True]


class DeviceDeletionRequest(APIModel):
    confirm: Literal[True]


class MonitoringDeviceUpdateRequest(APIModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    operating_system: str | None = Field(default=None, max_length=160)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("display_name", "operating_system", "description")
    @classmethod
    def clean_metadata(cls, value):
        if value is None:
            return value
        value = value.strip()
        return reject_inline_credentials(value) if value else None
