from datetime import datetime
from typing import Literal
import re

from pydantic import Field, SecretStr, UUID4, field_validator, model_validator

from app.schemas.common import APIModel, reject_inline_credentials


class HeartbeatRequest(APIModel):
    operating_system: str | None = Field(default=None, max_length=160)
    hostname: str | None = Field(default=None, max_length=255)
    extended_monitoring_enabled: bool | None = None
    application_icons_enabled: bool | None = None
    hostname_reporting_enabled: bool | None = None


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
    report_id: UUID4 | None = None
    diagnostics: list[AgentDiagnosticInput] = Field(min_length=1, max_length=100)
    telemetry: "AdvancedTelemetry | None" = None
    extended_monitoring_enabled: bool | None = None
    icon_references_unchanged: bool = False

    @model_validator(mode="after")
    def validate_collection_setting(self):
        if self.extended_monitoring_enabled is False and self.telemetry is not None:
            raise ValueError("Extended telemetry cannot accompany a disabled collection setting.")
        if self.icon_references_unchanged and (self.telemetry is None or any(
                item.icon_sha256 for item in self.telemetry.software + self.telemetry.activity)):
            raise ValueError("Unchanged icon references require telemetry without explicit icon hashes.")
        return self


class SoftwareEntry(APIModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[\w .+()#&,'®™\-]+$")
    category: Literal["desktop", "runtimes", "tools", "databases", "libraries"]
    version: str | None = Field(default=None, max_length=80, pattern=r"^[\w .+()#&,'®™\-]+$")
    source: Literal["installed", "desktop_entry", "executable", "package_metadata"]
    environment: Literal["academic_python", "agent_python"] | None = None
    process_key: str | None = Field(default=None, max_length=80, pattern=r"^[\w .+()#&,'®™\-]+$")
    running_state: Literal["running", "not_running", "unknown"] | None = None
    icon_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_running_identity(self):
        if self.running_state is not None and (self.source != "installed" or not self.process_key):
            raise ValueError("Running state requires an installed application process identity.")
        return self


class ApplicationActivity(APIModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[\w .+()#&,'®™\-]+$")
    state: Literal["window", "background", "unknown"]
    count: int = Field(ge=1, le=100000)
    focused: bool = False
    icon_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class IconCheckRequest(APIModel):
    hashes: list[str] = Field(max_length=500)

    @field_validator("hashes")
    @classmethod
    def valid_hashes(cls, values):
        if any(not re.fullmatch(r"[a-f0-9]{64}", value) for value in values):
            raise ValueError("Invalid icon hash.")
        return values


class IconUpload(APIModel):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    png_base64: str = Field(min_length=1, max_length=43692)


class IconUploadRequest(APIModel):
    icons: list[IconUpload] = Field(min_length=1, max_length=16)


class BatteryReading(APIModel):
    state: Literal["available", "not_applicable", "unsupported", "unavailable"]
    percent: float | None = Field(default=None, ge=0, le=100)
    plugged: bool | None = None
    charging: bool | None = None

    @model_validator(mode="after")
    def validate_state(self):
        if (self.state == "available") != (self.percent is not None):
            raise ValueError("Battery percentage is required only for an available battery.")
        return self


class IconCollectionStatus(APIModel):
    state: Literal["disabled", "no_icons", "partial", "available", "extraction_failed", "upload_failed"]
    desktop_total: int = Field(ge=0, le=500)
    desktop_with_icons: int = Field(ge=0, le=500)
    activity_with_icons: int = Field(ge=0, le=300)

    @model_validator(mode="after")
    def validate_counts(self):
        if self.desktop_with_icons > self.desktop_total:
            raise ValueError("Icon count cannot exceed the desktop inventory.")
        return self


class AdvancedTelemetry(APIModel):
    software: list[SoftwareEntry] = Field(max_length=500)
    inventory_checked_at: datetime | None = None
    desktop_state: Literal["available", "partial", "unsupported", "unavailable"]
    package_state: Literal["available", "partial", "unsupported", "unavailable"]
    activity: list[ApplicationActivity] = Field(max_length=300)
    activity_state: Literal["available", "partial", "unsupported", "unavailable", "permission_unavailable"]
    activity_issues: list[Literal["activity_limit", "process_enumeration_incomplete", "window_metadata_unavailable", "process_identity_unavailable"]] = Field(default_factory=list, max_length=4)
    icon_collection: IconCollectionStatus | None = None
    focus_supported: bool = False
    cpu_model: str | None = Field(default=None, max_length=80, pattern=r"^[\w .+()#&,'®™@\-]+$")
    os_version: str | None = Field(default=None, max_length=80, pattern=r"^[\w .+()#&,'®™\-]+$")
    physical_cores: int | None = Field(default=None, ge=1, le=100000)
    logical_cores: int | None = Field(default=None, ge=1, le=100000)
    uptime_seconds: int | None = Field(default=None, ge=0, le=10**12)
    battery: BatteryReading


class CloudTelemetryDelta(AdvancedTelemetry):
    """Omitted software references a previously acknowledged inventory digest."""
    software: list[SoftwareEntry] | None = Field(default=None, max_length=500)


class CloudCombinedReport(APIModel):
    report_id: UUID4
    heartbeat: HeartbeatRequest
    diagnostics: list[AgentDiagnosticInput] = Field(min_length=1, max_length=100)
    telemetry: CloudTelemetryDelta | None = None
    inventory_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def validate_inventory(self):
        if (self.telemetry is None) != (self.inventory_digest is None):
            raise ValueError("Extended telemetry requires an inventory digest.")
        if self.telemetry is not None and self.heartbeat.extended_monitoring_enabled is not True:
            raise ValueError("Extended telemetry requires explicit consent.")
        return self


class MonitoringSnapshotView(APIModel):
    checked_at: datetime
    is_stale: bool
    data: AdvancedTelemetry


class ResourceSampleView(APIModel):
    checked_at: datetime
    cpu_percent: float | None
    ram_percent: float | None
    cpu_min: float | None = None
    cpu_max: float | None = None
    cpu_average: float | None = None
    ram_min: float | None = None
    ram_max: float | None = None
    ram_average: float | None = None
    storage_percent: float | None = None
    storage_min: float | None = None
    storage_max: float | None = None
    storage_average: float | None = None
    battery_percent: float | None = None
    battery_min: float | None = None
    battery_max: float | None = None
    battery_average: float | None = None
    sample_count: int = Field(default=1, ge=1)


DiagnosticBatchRequest.model_rebuild()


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
    advanced: MonitoringSnapshotView | None = None
    extended_monitoring_state: Literal["enabled", "disabled", "unknown"] = "unknown"
    resource_history: list[ResourceSampleView] = Field(default_factory=list)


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
