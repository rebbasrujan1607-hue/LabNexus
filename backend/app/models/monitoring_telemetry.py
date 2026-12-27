"""Latest optional agent inventory and bounded resource history, separate from audit diagnostics."""

from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, JSON, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, utc_now


class MonitoringSnapshot(Base):
    __tablename__ = "monitoring_snapshots"

    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), primary_key=True)
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    # Only combined Cloud reports split the stable inventory from live metrics.
    software_payload: Mapped[list | None] = mapped_column(JSON, nullable=True)
    software_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    telemetry_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AgentMonitoringCapability(Base):
    """Last authenticated collection setting; contains no inventory or credentials."""

    __tablename__ = "agent_monitoring_capabilities"

    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), primary_key=True)
    extended_enabled: Mapped[bool] = mapped_column(nullable=False)
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)


class ResourceSample(Base):
    __tablename__ = "resource_samples"
    __table_args__ = (
        UniqueConstraint("computer_id", "checked_at"),
        Index("ix_resource_samples_computer_time", "computer_id", "checked_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, index=True)
    cpu_percent: Mapped[float | None] = mapped_column(Float)
    ram_percent: Mapped[float | None] = mapped_column(Float)


class DiagnosticState(Base):
    """Mutable current observation; Diagnostic remains sparse event history."""

    __tablename__ = "diagnostic_states"
    __table_args__ = (
        UniqueConstraint("computer_id", "check_name", name="uq_diagnostic_states_computer_check"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), nullable=False)
    check_name: Mapped[str] = mapped_column(String(80), nullable=False)
    check_category: Mapped[str] = mapped_column(String(80), nullable=False)
    result: Mapped[str] = mapped_column(String(24), nullable=False)
    measured_value: Mapped[float | None] = mapped_column(Float)
    metric_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    details: Mapped[str | None] = mapped_column(Text)
    data_source: Mapped[str] = mapped_column(String(24), nullable=False, server_default="agent")
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    first_observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    state_started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    observation_count: Mapped[int] = mapped_column(nullable=False, server_default="1")
    last_event_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class ResourceSampleBucket(Base):
    """Time-bucket aggregates retaining latest values, extrema and means."""

    __tablename__ = "resource_sample_buckets"
    __table_args__ = ()

    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(UTCDateTime(), primary_key=True)
    latest_observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    sample_count: Mapped[int] = mapped_column(nullable=False, server_default="1")
    cpu_percent: Mapped[float | None] = mapped_column(Float)
    cpu_min: Mapped[float | None] = mapped_column(Float)
    cpu_max: Mapped[float | None] = mapped_column(Float)
    cpu_average: Mapped[float | None] = mapped_column(Float)
    cpu_count: Mapped[int] = mapped_column(nullable=False, server_default="0")
    ram_percent: Mapped[float | None] = mapped_column(Float)
    ram_min: Mapped[float | None] = mapped_column(Float)
    ram_max: Mapped[float | None] = mapped_column(Float)
    ram_average: Mapped[float | None] = mapped_column(Float)
    ram_count: Mapped[int] = mapped_column(nullable=False, server_default="0")
    storage_percent: Mapped[float | None] = mapped_column(Float)
    storage_min: Mapped[float | None] = mapped_column(Float)
    storage_max: Mapped[float | None] = mapped_column(Float)
    storage_average: Mapped[float | None] = mapped_column(Float)
    storage_count: Mapped[int] = mapped_column(nullable=False, server_default="0")
    battery_percent: Mapped[float | None] = mapped_column(Float)
    battery_min: Mapped[float | None] = mapped_column(Float)
    battery_max: Mapped[float | None] = mapped_column(Float)
    battery_average: Mapped[float | None] = mapped_column(Float)
    battery_count: Mapped[int] = mapped_column(nullable=False, server_default="0")


class CloudAgentReport(Base):
    """Minimal idempotency receipt; no diagnostic payload or secret is duplicated."""
    __tablename__ = "cloud_agent_reports"

    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), primary_key=True)
    report_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
