"""Anonymous complaints and installation-managed staff access."""
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, utc_now


class StaffAccount(Base):
    __tablename__ = "staff_accounts"
    __table_args__ = (CheckConstraint("role IN ('admin','faculty','lab_assistant')", name="staff_role_supported"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class StaffLab(Base):
    __tablename__ = "staff_labs"
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff_accounts.id", ondelete="CASCADE"), primary_key=True)
    lab_id: Mapped[int] = mapped_column(ForeignKey("labs.id", ondelete="RESTRICT"), primary_key=True)


class StaffSession(Base):
    __tablename__ = "staff_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff_accounts.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class Complaint(Base):
    __tablename__ = "student_complaints"
    __table_args__ = (
        CheckConstraint("length(trim(description)) BETWEEN 3 AND 1000", name="complaint_description_length"),
        CheckConstraint("category IN ('software','hardware')", name="complaint_category"),
        CheckConstraint("status IN ('pending','solved')", name="complaint_status"),
        CheckConstraint("(status = 'pending' AND resolved_at IS NULL) OR (status = 'solved' AND resolved_at IS NOT NULL)", name="complaint_resolution"),
        Index("uq_complaint_pending_normalized", "lab_id", "computer_id", "category", "normalized",
              unique=True, sqlite_where=text("status = 'pending'")).ddl_if(dialect="sqlite"),
        Index("uq_complaint_pending_normalized_hash", "lab_id", "computer_id", "category",
              text("sha256(CAST(replace(normalized, chr(92), chr(92) || chr(92)) AS BYTEA))"),
              unique=True, postgresql_where=text("status = 'pending'")).ddl_if(dialect="postgresql"),
        Index("ix_complaints_status_lab", "status", "lab_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    lab_id: Mapped[int] = mapped_column(ForeignKey("labs.id", ondelete="RESTRICT"), nullable=False)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    normalized: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    reported_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
