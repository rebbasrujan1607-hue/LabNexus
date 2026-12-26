"""Separate cloud-only identity links, anonymous grants and rate-limit state."""
from datetime import datetime

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, Index
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime


class CloudStaffIdentity(Base):
    __tablename__ = "cloud_staff_identities"
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff_accounts.id", ondelete="RESTRICT"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, unique=True)


class CloudStudentGrant(Base):
    __tablename__ = "cloud_student_grants"
    lab_id: Mapped[int] = mapped_column(ForeignKey("labs.id", ondelete="CASCADE"), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)


class CloudRateBucket(Base):
    __tablename__ = "cloud_rate_buckets"
    __table_args__ = (CheckConstraint("hits > 0", name="positive_hits"), Index("ix_cloud_rate_buckets_window", "window_start"))
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[int] = mapped_column(Integer, primary_key=True)
    hits: Mapped[int] = mapped_column(Integer, nullable=False)
