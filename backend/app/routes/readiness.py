from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated

from fastapi import APIRouter, Depends, Path
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ExaminationProfile, Laboratory
from app.routes.dependencies import require_demo_mode
from app.schemas.readiness import ReadinessRequest, ReadinessResponse
from app.services.exam_readiness import assess_laboratory

router = APIRouter(prefix="/api/exam-readiness", tags=["examination readiness"])


@router.post("/check", response_model=ReadinessResponse, summary="Assess demo computers against stored examination requirements")
def check_readiness(
    payload: ReadinessRequest,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    profile = db.scalar(select(ExaminationProfile).where(ExaminationProfile.id == payload.profile_id, ExaminationProfile.is_demo.is_(demo_scope(db)), ExaminationProfile.is_active.is_(True)))
    lab = db.scalar(select(Laboratory).where(Laboratory.id == payload.lab_id, Laboratory.is_demo.is_(demo_scope(db))))
    if profile is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail={"code": "exam_profile_not_found", "message": "Active demonstration examination profile not found."})
    if lab is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail={"code": "laboratory_not_found", "message": "Demonstration laboratory not found."})
    return assess_laboratory(db, profile, lab, computer_ids=payload.computer_ids)
