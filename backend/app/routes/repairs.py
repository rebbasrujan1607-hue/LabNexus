from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Fault, Repair
from app.routes.dependencies import demo_actor_dependency, require_demo_mode
from app.schemas.repair import RepairCreate, RepairPage, RepairRead, RepairVerify
from app.services.repairs import create_repair_attempt, repair_list, verify_repair
from app.services.resources import get_demo_fault_or_404, get_demo_lab_or_404, get_demo_repair_or_404
from app.services.serializers import repair_read

router = APIRouter(prefix="/api/repairs", tags=["repairs"])
REPAIR_CREATOR = demo_actor_dependency("admin", "lab_assistant")
REPAIR_VERIFIER = demo_actor_dependency("admin", "lab_assistant")


@router.get("", response_model=RepairPage, summary="List demo repair attempts")
def list_repairs(
    fault_id: Annotated[int | None, Query(gt=0)] = None,
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    verification_status: Literal["unverified", "verified", "failed"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    if fault_id is not None:
        get_demo_fault_or_404(db, fault_id)
    if lab_id is not None:
        get_demo_lab_or_404(db, lab_id)
    items, total = repair_list(db, fault_id=fault_id, verification_status=verification_status, lab_id=lab_id, limit=limit, offset=offset)
    return {"items": [repair_read(item) for item in items], "total": total, "limit": limit, "offset": offset}


@router.post("", response_model=RepairRead, status_code=201, summary="Create an unverified demo repair attempt")
def create_repair(
    payload: RepairCreate,
    actor=Depends(REPAIR_CREATOR),
    db: Session = Depends(get_db),
):
    repair = create_repair_attempt(
        db,
        fault_id=payload.fault_id,
        actor=actor,
        repair_description=payload.repair_description,
        input_method=payload.input_method,
        transcription=payload.transcription,
    )
    return repair_read(repair)


@router.get("/{repair_id}", response_model=RepairRead, summary="Get one demo repair attempt")
def get_repair(
    repair_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    repair = db.scalar(
        select(Repair).options(joinedload(Repair.knowledge_entry)).where(Repair.id == repair_id, Repair.is_demo.is_(demo_scope(db)))
    )
    if repair is None:
        get_demo_repair_or_404(db, repair_id)
    return repair_read(repair)


@router.post("/{repair_id}/verify", response_model=RepairRead, summary="Verify a demo repair attempt")
def verify_repair_endpoint(
    payload: RepairVerify,
    repair_id: Annotated[int, Path(gt=0)],
    actor=Depends(REPAIR_VERIFIER),
    db: Session = Depends(get_db),
):
    repair = verify_repair(
        db,
        repair_id=repair_id,
        actor=actor,
        outcome=payload.outcome,
        verification_details=payload.verification_details,
    )
    return repair_read(repair)
