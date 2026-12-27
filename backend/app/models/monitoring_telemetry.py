"""Latest optional agent inventory and bounded resource history, separate from audit diagnostics."""

from datetime import datetime

from sqlalchemy import Float, ForeignKey, Index, JSON, String, UniqueConstraint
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


class CloudAgentReport(Base):
    """Minimal idempotency receipt; no diagnostic payload or secret is duplicated."""
    __tablename__ = "cloud_agent_reports"

    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), primary_key=True)
    report_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
