"""Fault reports distinguish user-reported symptoms from verified diagnostics."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now


class Fault(Base):
    __tablename__ = "faults"
    __table_args__ = (
        CheckConstraint("severity IN ('unknown', 'low', 'medium', 'high', 'critical')", name="severity_supported"),
        CheckConstraint("status IN ('open', 'in_progress', 'resolved', 'escalated')", name="status_supported"),
        CheckConstraint("input_method IN ('wispr_flow_dictation', 'manual', 'monitoring_agent', 'other_voice')", name="input_method_supported"),
        Index("ix_faults_status_reported_at", "status", "reported_at"),
        Index("ix_faults_application", "application"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), nullable=False, index=True)
    reported_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    application: Mapped[str | None] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reported_symptoms: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(String(24), nullable=False, default="unknown", server_default="unknown")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", server_default="open")
    input_method: Mapped[str] = mapped_column(String(32), nullable=False, default="manual", server_default="manual")
    transcription: Mapped[str | None] = mapped_column(Text)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    computer = relationship("Computer", back_populates="faults")
    reported_by = relationship("User", back_populates="reported_faults", foreign_keys=[reported_by_id])
    repairs = relationship("Repair", back_populates="fault", passive_deletes="all")
