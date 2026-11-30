from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.routes.dependencies import require_demo_mode
from app.schemas.dashboard import DashboardRead
from app.services.dashboard import dashboard_summary
from app.services.resources import get_demo_lab_or_404

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("", response_model=DashboardRead, summary="Get demo dashboard statistics")
def get_dashboard(
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    if lab_id is not None:
        get_demo_lab_or_404(db, lab_id)
    return dashboard_summary(db, lab_id)
