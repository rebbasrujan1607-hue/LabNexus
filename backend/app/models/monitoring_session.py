"""Hashed, revocable browser sessions for the local monitoring operator."""

from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, utc_now


class MonitoringOperatorSession(Base):
    __tablename__ = "monitoring_operator_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    credential_version: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    last_activity_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
