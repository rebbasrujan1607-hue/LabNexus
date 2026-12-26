from datetime import datetime
from typing import Literal

from app.schemas.common import APIModel


class AnalyticsResponse(APIModel):
    data_scope: Literal["demo", "institutional"]
    is_demo: bool
    period: str
    date_range: dict
    generated_at: datetime
    faults: dict
    repairs: dict
    knowledge: dict
    trends_last_30_days: list[dict]
    recurrence_limitations: str
