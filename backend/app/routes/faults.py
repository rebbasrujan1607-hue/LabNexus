from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models import Computer, Fault
from app.routes.dependencies import demo_actor_dependency, require_demo_mode
from app.schemas.fault import FaultCreate, FaultPage, FaultRead, FaultStatusUpdate
from app.services.faults import create_fault, fault_list_query, transition_fault
from app.services.resources import get_demo_computer_or_404, get_demo_fault_or_404, get_demo_lab_or_404
from app.services.serializers import fault_read

router = APIRouter(prefix="/api/faults", tags=["faults"])
FAULT_REPORTER = demo_actor_dependency("admin", "faculty", "lab_assistant")
FAULT_MANAGER = demo_actor_dependency("admin", "lab_assistant")


@router.get("", response_model=FaultPage, summary="List demo faults")
def list_faults(
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    computer_id: Annotated[int | None, Query(gt=0)] = None,
    application: Annotated[str | None, Query(max_length=120)] = None,
    status: Literal["open", "in_progress", "resolved", "escalated"] | None = None,
    severity: Literal["unknown", "low", "medium", "high", "critical"] | None = None,
    search: Annotated[str | None, Query(max_length=160)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    if lab_id is not None:
        get_demo_lab_or_404(db, lab_id)
    if computer_id is not None:
        computer = get_demo_computer_or_404(db, computer_id)
        if lab_id is not None and computer.lab_id != lab_id:
            return {"items": [], "total": 0, "limit": limit, "offset": offset}
    query, total = fault_list_query(
        db,
        lab_id=lab_id,
        computer_id=computer_id,
        application=application,
        status=status,
        severity=severity,
        search=search,
    )
    faults = db.scalars(query.order_by(Fault.reported_at.desc(), Fault.id.desc()).limit(limit).offset(offset)).unique().all()
    return {"items": [fault_read(fault) for fault in faults], "total": total, "limit": limit, "offset": offset}


@router.post("", response_model=FaultRead, status_code=201, summary="Create a demo fault report")
def report_fault(
    payload: FaultCreate,
    actor=Depends(FAULT_REPORTER),
    db: Session = Depends(get_db),
):
    computer = get_demo_computer_or_404(db, payload.computer_id)
    fault = create_fault(session=db, computer=computer, reported_by=actor, fields=payload.model_dump())
    return fault_read(fault)


@router.get("/{fault_id}", response_model=FaultRead, summary="Get one demo fault")
def get_fault(
    fault_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    fault = db.scalar(
        select(Fault)
        .options(joinedload(Fault.computer).joinedload(Computer.lab), joinedload(Fault.reported_by))
        .where(Fault.id == fault_id, Fault.is_demo.is_(demo_scope(db)))
    )
    if fault is None:
        get_demo_fault_or_404(db, fault_id)
    return fault_read(fault)


@router.patch("/{fault_id}/status", response_model=FaultRead, summary="Change a demo fault status")
def patch_fault_status(
    payload: FaultStatusUpdate,
    fault_id: Annotated[int, Path(gt=0)],
    _actor=Depends(FAULT_MANAGER),
    db: Session = Depends(get_db),
):
    fault = transition_fault(db, fault_id=fault_id, status=payload.status)
    return fault_read(fault)
