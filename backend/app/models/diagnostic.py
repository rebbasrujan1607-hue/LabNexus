"""Append-only diagnostic observations; missing observations remain unknown."""

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, Index, JSON, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.models.base import Base, UTCDateTime, utc_now
from app.models.constants import DIAGNOSTIC_CHECK_NAMES


class Diagnostic(Base):
    __tablename__ = "diagnostics"
    __table_args__ = (
        CheckConstraint("result IN ('passed', 'failed', 'warning', 'unknown', 'unsupported')", name="result_supported"),
        CheckConstraint("data_source IN ('agent', 'manual', 'sample')", name="data_source_supported"),
        CheckConstraint("(data_source = 'sample') = is_demo", name="sample_source_is_demo"),
        CheckConstraint("length(trim(check_category)) > 0", name="category_not_empty"),
        CheckConstraint(
            "check_name IN ('mysql_installed', 'mysql_service_running', 'mysql_connection', 'mysql_query_execution', "
            "'python_installed', 'java_installed', 'java_compiler_available', 'java_program_execution', "
            "'python_program_execution', 'jupyter_installed', 'numpy_installed', 'pandas_installed', "
            "'sklearn_installed', 'nodejs_installed', 'browser_available', 'network_connected', "
            "'disk_space', 'cpu_usage', 'ram_usage')",
            name="check_name_supported",
        ),
        Index("ix_diagnostics_computer_check_latest", "computer_id", "check_name", "checked_at"),
        Index("ix_diagnostics_agent_latest", "computer_id", "check_name", text("checked_at DESC"), text("id DESC"),
              postgresql_where=text("data_source = 'agent' AND NOT is_demo"),
              sqlite_where=text("data_source = 'agent' AND NOT is_demo")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), nullable=False)
    check_name: Mapped[str] = mapped_column(String(80), nullable=False)
    check_category: Mapped[str] = mapped_column(String(80), nullable=False)
    result: Mapped[str] = mapped_column(String(24), nullable=False)
    measured_value: Mapped[float | None] = mapped_column(Float)
    metric_data: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    details: Mapped[str | None] = mapped_column(Text)
    data_source: Mapped[str] = mapped_column(String(24), nullable=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)
    received_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, default=utc_now)

    computer = relationship("Computer", back_populates="diagnostics")

    @validates("check_name")
    def validate_check_name(self, _key, value):
        if value not in DIAGNOSTIC_CHECK_NAMES:
            raise ValueError(f"Unsupported diagnostic check name: {value}")
        return value
