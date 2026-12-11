"""Registered laboratory computers."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now


class Computer(Base):
    __tablename__ = "computers"
    __table_args__ = (
        UniqueConstraint("lab_id", "pc_code", name="uq_computers_lab_pc_code"),
        CheckConstraint("status IN ('healthy', 'attention', 'critical', 'offline', 'unchecked')", name="status_supported"),
        Index("ix_computers_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    lab_id: Mapped[int] = mapped_column(ForeignKey("labs.id", ondelete="RESTRICT"), nullable=False)
    pc_code: Mapped[str] = mapped_column(String(32), nullable=False)
    hostname: Mapped[str | None] = mapped_column(String(255))
    operating_system: Mapped[str | None] = mapped_column(String(160))
    display_name: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unchecked", server_default="unchecked")
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    lab = relationship("Laboratory", back_populates="computers")
    faults = relationship("Fault", back_populates="computer", passive_deletes="all")
    diagnostics = relationship("Diagnostic", back_populates="computer", passive_deletes="all")
