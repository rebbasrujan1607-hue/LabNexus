from datetime import datetime
from typing import Literal

from app.schemas.common import APIModel, PageResponse
from app.schemas.exam_profile import CheckRequirement


class ExaminationProfileRead(APIModel):
    id: int
    name: str
    subject: str
    description: str | None
    required_checks: list[CheckRequirement]
    is_active: bool
    is_demo: bool
    created_at: datetime
    updated_at: datetime


class ExaminationProfilePage(PageResponse[ExaminationProfileRead]):
    pass


class DemoIndicator(APIModel):
    is_demo: Literal[True] = True
    data_scope: Literal["demo"] = "demo"
