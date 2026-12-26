from app.services.lab_scope import demo_scope, restrict_query
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Computer, Diagnostic
from app.routes.dependencies import require_demo_mode
from app.schemas.diagnostic import DiagnosticPage, DiagnosticRead
from app.services.resources import get_demo_computer_or_404, get_demo_lab_or_404

router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])


@router.get("", response_model=DiagnosticPage, summary="List demo diagnostic history")
def list_diagnostics(
    computer_id: Annotated[int | None, Query(gt=0)] = None,
    lab_id: Annotated[int | None, Query(gt=0)] = None,
    check_name: Annotated[str | None, Query(max_length=80)] = None,
    result: Literal["passed", "failed", "warning", "unknown", "unsupported"] | None = None,
    data_source: Literal["agent", "manual", "sample"] | None = None,
    latest_only: bool = False,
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

    scope = select(Diagnostic).join(Computer).where(
        Diagnostic.is_demo.is_(demo_scope(db)),
        Computer.is_demo.is_(demo_scope(db)),
    )
    if computer_id is not None:
        scope = scope.where(Diagnostic.computer_id == computer_id)
    if lab_id is not None:
        scope = scope.where(Computer.lab_id == lab_id)

    if latest_only:
        ranked = (
            select(
                Diagnostic.id.label("diagnostic_id"),
                func.row_number().over(
                    partition_by=(Diagnostic.computer_id, Diagnostic.check_name),
                    order_by=(Diagnostic.checked_at.desc(), Diagnostic.id.desc()),
                ).label("rank"),
            )
            .join(Computer)
            .where(Diagnostic.is_demo.is_(demo_scope(db)), Computer.is_demo.is_(demo_scope(db)))
        )
        if computer_id is not None:
            ranked = ranked.where(Diagnostic.computer_id == computer_id)
        if lab_id is not None:
            ranked = ranked.where(Computer.lab_id == lab_id)
        ranked_subquery = ranked.subquery()
        query = select(Diagnostic).join(ranked_subquery, ranked_subquery.c.diagnostic_id == Diagnostic.id).where(ranked_subquery.c.rank == 1)
    else:
        query = scope

    if check_name is not None:
        query = query.where(Diagnostic.check_name == check_name)
    if result is not None:
        query = query.where(Diagnostic.result == result)
    if data_source is not None:
        query = query.where(Diagnostic.data_source == data_source)

    query = restrict_query(db, query, Diagnostic)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.scalars(query.order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc()).limit(limit).offset(offset)).all()
    return {"items": rows, "total": total, "limit": limit, "offset": offset}


@router.get("/{diagnostic_id}", response_model=DiagnosticRead, summary="Get one demo diagnostic")
def get_diagnostic(
    diagnostic_id: Annotated[int, Path(gt=0)],
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    diagnostic = db.scalar(select(Diagnostic).where(Diagnostic.id == diagnostic_id, Diagnostic.is_demo.is_(demo_scope(db))))
    if diagnostic is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "diagnostic_not_found", "message": "Diagnostic not found."})
    return diagnostic
