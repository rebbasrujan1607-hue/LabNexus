"""Institutional user identity; authentication is intentionally out of scope."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'faculty', 'lab_assistant')", name="role_supported"),
        Index("ix_users_role_active", "role", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    reported_faults = relationship("Fault", back_populates="reported_by", foreign_keys="Fault.reported_by_id", passive_deletes="all")
    performed_repairs = relationship("Repair", back_populates="performed_by", foreign_keys="Repair.performed_by_id", passive_deletes="all")
    verified_repairs = relationship("Repair", back_populates="verified_by", foreign_keys="Repair.verified_by_id", passive_deletes="all")
