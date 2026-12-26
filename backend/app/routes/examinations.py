from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ExaminationProfile
from app.routes.dependencies import require_demo_mode
from app.schemas.examination import ExaminationProfilePage, ExaminationProfileRead

router = APIRouter(prefix="/api/exam-profiles", tags=["examinations"])


@router.get("", response_model=ExaminationProfilePage, summary="List demo examination profiles")
def list_exam_profiles(
    active_only: bool = True,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    query = select(ExaminationProfile).where(ExaminationProfile.is_demo.is_(demo_scope(db)))
    if active_only:
        query = query.where(ExaminationProfile.is_active.is_(True))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(ExaminationProfile.subject, ExaminationProfile.name).limit(limit).offset(offset)).all()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@router.get("/{profile_id}", response_model=ExaminationProfileRead, summary="Get one demo examination profile")
def get_exam_profile(
    profile_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    profile = db.scalar(select(ExaminationProfile).where(ExaminationProfile.id == profile_id, ExaminationProfile.is_demo.is_(demo_scope(db))))
    if profile is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "exam_profile_not_found", "message": "Examination profile not found."})
    return profile
