from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated, Literal
from base64 import b64encode
from io import BytesIO

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from app.database import get_db
from app.config import get_settings
from app.models import Computer, Diagnostic, Fault, Repair
from app.routes.dependencies import require_demo_mode
from app.schemas.computer import ComputerDetail, ComputerPage, ComputerRead
from app.schemas.diagnostic import DiagnosticPage, DiagnosticRead, DiagnosticSummary
from app.schemas.fault import FaultHistory, FaultHistoryPage
from app.schemas.laboratory import LaboratoryBrief
from app.schemas.qr import ComputerQrCode
from app.services.resources import get_demo_computer_or_404
from app.services.serializers import fault_read, repair_read

router = APIRouter(prefix="/api/computers", tags=["computers"])


@router.get("/{computer_id}/qr-code", response_model=ComputerQrCode, summary="Generate a demo computer identification QR code")
def computer_qr_code(
    computer_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    from fastapi import HTTPException
    computer = db.scalar(select(Computer).where(Computer.id == computer_id, Computer.is_demo.is_(demo_scope(db))))
    if computer is None:
        raise HTTPException(status_code=404, detail={"code": "computer_not_found", "message": "Demonstration computer not found."})
    try:
        import qrcode
        from qrcode.constants import ERROR_CORRECT_M
    except ImportError as exc:
        raise HTTPException(status_code=503, detail={"code": "qr_dependency_unavailable", "message": "QR generation is unavailable because the optional qrcode package is not installed in this environment."}) from exc
    destination = f"{get_settings().app_public_base_url}/computers/{computer.id}"
    qr = qrcode.QRCode(version=None, error_correction=ERROR_CORRECT_M, box_size=8, border=4)
    qr.add_data(destination)
    qr.make(fit=True)
    image = qr.make_image(fill_color="#101B35", back_color="#ffffff")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return {
        "computer_id": computer.id,
        "pc_code": computer.pc_code,
        "laboratory": computer.lab.name,
        "destination_url": destination,
        "qr_code_data_url": "data:image/png;base64," + b64encode(buffer.getvalue()).decode("ascii"),
        "is_demo": computer.is_demo,
    }


@router.get("", response_model=ComputerPage, summary="List demo computers")
def list_computers(
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    status: Literal["healthy", "attention", "critical", "offline", "unchecked"] | None = None,
    search: Annotated[str | None, Query(max_length=80)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    query = restrict_query(db, select(Computer).where(Computer.is_demo.is_(demo_scope(db))), Computer)
    if lab_id is not None:
        query = query.where(Computer.lab_id == lab_id)
    if status is not None:
        query = query.where(Computer.status == status)
    if search:
        query = query.where(Computer.pc_code.ilike(f"%{search.strip()}%"))
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    computers = db.scalars(query.order_by(Computer.lab_id, Computer.pc_code, Computer.id).limit(limit).offset(offset)).all()
    return {"items": computers, "total": total, "limit": limit, "offset": offset}


@router.get("/{computer_id}", response_model=ComputerDetail, summary="Get demo computer details")
def get_computer(
    computer_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    computer = db.scalar(
        select(Computer)
        .options(joinedload(Computer.lab))
        .where(Computer.id == computer_id, Computer.is_demo.is_(demo_scope(db)))
    )
    if computer is None:
        get_demo_computer_or_404(db, computer_id)
    active_count = db.scalar(
        select(func.count()).select_from(Fault).where(
            Fault.computer_id == computer.id,
            Fault.is_demo.is_(demo_scope(db)),
            Fault.status.in_(("open", "in_progress", "escalated")),
        )
    ) or 0
    latest_diagnostics = db.scalars(
        select(Diagnostic)
        .where(Diagnostic.computer_id == computer.id, Diagnostic.is_demo.is_(demo_scope(db)))
        .order_by(Diagnostic.check_name, Diagnostic.checked_at.desc(), Diagnostic.id.desc())
    ).all()
    seen: set[str] = set()
    summaries = []
    for diagnostic in latest_diagnostics:
        if diagnostic.check_name in seen:
            continue
        seen.add(diagnostic.check_name)
        summaries.append(DiagnosticSummary.model_validate(diagnostic))

    return ComputerDetail(
        **ComputerRead.model_validate(computer).model_dump(),
        lab=LaboratoryBrief.model_validate(computer.lab),
        active_fault_count=active_count,
        diagnostic_summaries=summaries,
    )


@router.get("/{computer_id}/history", response_model=FaultHistoryPage, summary="Get demo computer fault and repair history")
def computer_history(
    computer_id: Annotated[int, Path(gt=0)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    get_demo_computer_or_404(db, computer_id)
    query = (
        select(Fault)
        .options(
            joinedload(Fault.computer).joinedload(Computer.lab),
            joinedload(Fault.reported_by),
            selectinload(Fault.repairs).selectinload(Repair.knowledge_entry),
        )
        .where(Fault.computer_id == computer_id, Fault.is_demo.is_(demo_scope(db)))
    )
    total = db.scalar(select(func.count()).select_from(Fault).where(Fault.computer_id == computer_id, Fault.is_demo.is_(demo_scope(db)))) or 0
    faults = db.scalars(query.order_by(Fault.reported_at.desc(), Fault.id.desc()).limit(limit).offset(offset)).unique().all()
    items = [
        FaultHistory(**fault_read(fault).model_dump(), repairs=[repair_read(repair) for repair in sorted(fault.repairs, key=lambda item: (item.created_at, item.id), reverse=True)])
        for fault in faults
    ]
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/{computer_id}/diagnostics", response_model=DiagnosticPage, summary="Get demo computer diagnostics")
def computer_diagnostics(
    computer_id: Annotated[int, Path(gt=0)],
    latest_only: bool = True,
    check_name: Annotated[str | None, Query(max_length=80)] = None,
    result: Literal["passed", "failed", "warning", "unknown", "unsupported"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    get_demo_computer_or_404(db, computer_id)
    base_query = select(Diagnostic).where(Diagnostic.computer_id == computer_id, Diagnostic.is_demo.is_(demo_scope(db)))
    if check_name is not None:
        base_query = base_query.where(Diagnostic.check_name == check_name)
    if result is not None:
        base_query = base_query.where(Diagnostic.result == result)

    if latest_only:
        # Select latest IDs before applying result filtering, so a historical pass
        # cannot hide a newer warning or unknown result.
        ranked = (
            select(
                Diagnostic.id.label("diagnostic_id"),
                func.row_number().over(
                    partition_by=Diagnostic.check_name,
                    order_by=(Diagnostic.checked_at.desc(), Diagnostic.id.desc()),
                ).label("rank"),
            )
            .where(Diagnostic.computer_id == computer_id, Diagnostic.is_demo.is_(demo_scope(db)))
            .subquery()
        )
        query = select(Diagnostic).join(ranked, ranked.c.diagnostic_id == Diagnostic.id).where(ranked.c.rank == 1)
        if check_name is not None:
            query = query.where(Diagnostic.check_name == check_name)
        if result is not None:
            query = query.where(Diagnostic.result == result)
    else:
        query = base_query

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc()).limit(limit).offset(offset)).all()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}
