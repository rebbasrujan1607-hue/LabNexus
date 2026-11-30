"""Subject-specific examination requirements; readiness is calculated elsewhere."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Index, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, validates

from app.models.base import Base, UTCDateTime, utc_now
from app.schemas.exam_profile import CheckRequirement


class ExaminationProfile(Base):
    __tablename__ = "exam_profiles"
    __table_args__ = (Index("ix_exam_profiles_subject_active", "subject", "is_active"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    required_checks: Mapped[list[dict[str, str]]] = mapped_column(JSON, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    @validates("required_checks")
    def validate_required_checks(self, _key, value):
        if not isinstance(value, list) or not value:
            raise ValueError("required_checks must be a non-empty list")
        validated = [CheckRequirement.model_validate(item) for item in value]
        names = [item.check_name for item in validated]
        if len(names) != len(set(names)):
            raise ValueError("required_checks cannot contain duplicate check names")
        return [item.model_dump() for item in validated]
