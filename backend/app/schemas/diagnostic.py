from datetime import datetime
from typing import Literal

from app.schemas.common import APIModel, PageResponse

DiagnosticResult = Literal["passed", "failed", "warning", "unknown", "unsupported"]
DiagnosticSource = Literal["agent", "manual", "sample"]


class DiagnosticRead(APIModel):
    id: int
    computer_id: int
    check_name: str
    check_category: str
    result: DiagnosticResult
    measured_value: float | None
    details: str | None
    data_source: DiagnosticSource
    is_demo: bool
    checked_at: datetime
    received_at: datetime


class DiagnosticPage(PageResponse[DiagnosticRead]):
    pass


class DiagnosticSummary(APIModel):
    check_name: str
    result: DiagnosticResult
    details: str | None
    data_source: DiagnosticSource
    checked_at: datetime
    received_at: datetime
    is_demo: bool
