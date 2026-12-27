"""Short-lived, single-use enrollment grants for provisioning monitoring agents."""

from datetime import datetime

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, UTCDateTime, utc_now


class AgentEnrollment(Base):
    __tablename__ = "agent_enrollments"
    __table_args__ = (
        Index("ix_agent_enrollments_computer_expiry", "computer_id", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), nullable=False)
    runtime_mode: Mapped[str] = mapped_column(String(8), nullable=False, default="local", server_default="local")
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    check_interval_seconds: Mapped[int] = mapped_column(default=60, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
