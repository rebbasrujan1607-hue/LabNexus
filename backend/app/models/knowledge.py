"""Knowledge entries retaining provenance through a verified repair."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UTCDateTime, utc_now


class KnowledgeBaseEntry(Base):
    __tablename__ = "knowledge_base"
    __table_args__ = (
        CheckConstraint("length(trim(problem_title)) > 0", name="problem_title_not_empty"),
        CheckConstraint("length(trim(symptoms)) > 0", name="symptoms_not_empty"),
        CheckConstraint("length(trim(solution)) > 0", name="solution_not_empty"),
        Index("ix_knowledge_base_application_active", "application", "is_active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    repair_id: Mapped[int] = mapped_column(ForeignKey("repairs.id", ondelete="RESTRICT"), nullable=False, unique=True)
    application: Mapped[str | None] = mapped_column(String(120))
    problem_title: Mapped[str] = mapped_column(String(240), nullable=False)
    symptoms: Mapped[str] = mapped_column(Text, nullable=False)
    solution: Mapped[str] = mapped_column(Text, nullable=False)
    keywords: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now, onupdate=utc_now)

    repair = relationship("Repair", back_populates="knowledge_entry")
