from datetime import datetime
from typing import Literal

from pydantic import Field

from app.schemas.common import APIModel, PageResponse
from app.schemas.diagnostic import DiagnosticSummary
from app.schemas.laboratory import LaboratoryBrief

ComputerStatus = Literal["healthy", "attention", "critical", "offline", "unchecked"]


class ComputerRead(APIModel):
    id: int
    lab_id: int
    pc_code: str
    hostname: str | None
    operating_system: str | None
    status: ComputerStatus
    last_seen_at: datetime | None
    is_demo: bool


class ComputerPage(PageResponse[ComputerRead]):
    pass


class ComputerDetail(ComputerRead):
    lab: LaboratoryBrief
    active_fault_count: int = Field(ge=0)
    diagnostic_summaries: list[DiagnosticSummary]


class ComputerBrief(APIModel):
    id: int
    pc_code: str
    status: ComputerStatus
    is_demo: bool
