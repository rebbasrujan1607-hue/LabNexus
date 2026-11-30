"""Repair attempts and human verification records."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now


class Repair(Base):
    __tablename__ = "repairs"
    __table_args__ = (
        CheckConstraint("verification_status IN ('unverified', 'verified', 'failed')", name="verification_status_supported"),
        CheckConstraint("input_method IN ('wispr_flow_dictation', 'manual', 'monitoring_agent', 'other_voice')", name="input_method_supported"),
        CheckConstraint(
            "verification_status <> 'verified' OR "
            "(verification_details IS NOT NULL AND length(trim(verification_details)) > 0 "
            "AND verified_by_id IS NOT NULL AND verified_at IS NOT NULL)",
            name="verified_requires_evidence",
        ),
        Index("ix_repairs_fault_created_at", "fault_id", "created_at"),
        Index("ix_repairs_verification_status", "verification_status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    fault_id: Mapped[int] = mapped_column(ForeignKey("faults.id", ondelete="RESTRICT"), nullable=False)
    performed_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    repair_description: Mapped[str] = mapped_column(Text, nullable=False)
    verification_details: Mapped[str | None] = mapped_column(Text)
    verification_status: Mapped[str] = mapped_column(String(24), nullable=False, default="unverified", server_default="unverified")
    verified_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    input_method: Mapped[str] = mapped_column(String(32), nullable=False, default="manual", server_default="manual")
    transcription: Mapped[str | None] = mapped_column(Text)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    fault = relationship("Fault", back_populates="repairs")
    performed_by = relationship("User", back_populates="performed_repairs", foreign_keys=[performed_by_id])
    verified_by = relationship("User", back_populates="verified_repairs", foreign_keys=[verified_by_id])
    knowledge_entry = relationship("KnowledgeBaseEntry", back_populates="repair", uselist=False, passive_deletes="all")
