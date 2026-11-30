from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routes.dependencies import require_demo_mode
from app.schemas.analytics import AnalyticsResponse
from app.services.analytics import analytics_report

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("", response_model=AnalyticsResponse, summary="Get database-derived demo fault, repair and knowledge analytics")
def get_analytics(
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    period: Literal["7d", "30d", "all"] = "30d",
    start_date: date | None = None,
    end_date: date | None = None,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    return analytics_report(db, lab_id=lab_id, period=period, start_date=start_date, end_date=end_date)
