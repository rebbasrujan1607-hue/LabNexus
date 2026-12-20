"""Content-addressed application artwork and device-specific access grants."""

from sqlalchemy import ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class MonitoringIcon(Base):
    __tablename__ = "monitoring_icons"

    sha256: Mapped[str] = mapped_column(String(64), primary_key=True)
    png: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)


class ComputerIcon(Base):
    __tablename__ = "computer_icons"

    computer_id: Mapped[int] = mapped_column(ForeignKey("computers.id", ondelete="RESTRICT"), primary_key=True)
    sha256: Mapped[str] = mapped_column(ForeignKey("monitoring_icons.sha256", ondelete="RESTRICT"), primary_key=True)
