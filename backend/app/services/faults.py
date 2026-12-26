"""Fault creation, filtering and permitted state transitions."""
from app.services.lab_scope import demo_scope, restrict_query

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.models import Computer, Fault
from app.services.resources import get_demo_fault_or_404

ALLOWED_FAULT_TRANSITIONS = {
    "open": {"in_progress", "escalated"},
    "in_progress": {"escalated"},
    "escalated": {"in_progress"},
    "resolved": set(),
}


def fault_list_query(
    session: Session,
    *,
    lab_id: int | None,
    computer_id: int | None,
    application: str | None,
    status: str | None,
    severity: str | None,
    search: str | None,
):
    query = (
        select(Fault)
        .join(Fault.computer)
        .options(joinedload(Fault.computer).joinedload(Computer.lab), joinedload(Fault.reported_by))
        .where(Fault.is_demo.is_(demo_scope(session)), Computer.is_demo.is_(demo_scope(session)))
    )
    if lab_id is not None:
        query = query.where(Computer.lab_id == lab_id)
    if computer_id is not None:
        query = query.where(Fault.computer_id == computer_id)
    if application:
        query = query.where(Fault.application.ilike(f"%{application.strip()}%"))
    if status:
        query = query.where(Fault.status == status)
    if severity:
        query = query.where(Fault.severity == severity)
    if search:
        needle = f"%{search.strip()}%"
        query = query.where(or_(Fault.title.ilike(needle), Fault.description.ilike(needle), Fault.reported_symptoms.ilike(needle)))
    query = restrict_query(session, query, Fault)
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    return query, total


def create_fault(session: Session, *, computer: Computer, reported_by, fields: dict) -> Fault:
    fault = Fault(
        computer_id=computer.id,
        reported_by_id=reported_by.id,
        application=fields["application"],
        title=fields["title"],
        description=fields["description"],
        reported_symptoms=fields["reported_symptoms"],
        severity=fields["severity"],
        status="open",
        input_method=fields["input_method"],
        transcription=fields["transcription"],
        is_demo=demo_scope(session),
        computer=computer,
        reported_by=reported_by,
    )
    session.add(fault)
    session.flush()
    return fault


def transition_fault(session: Session, *, fault_id: int, status: str) -> Fault:
    fault = get_demo_fault_or_404(session, fault_id)
    if status == "resolved":
        from fastapi import HTTPException

        raise HTTPException(
            status_code=409,
            detail={"code": "verified_repair_required", "message": "Resolve a fault by verifying a successful repair, not by changing its status directly."},
        )
    if status == fault.status:
        return fault
    if status not in ALLOWED_FAULT_TRANSITIONS[fault.status]:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=409,
            detail={"code": "invalid_fault_transition", "message": f"A fault cannot transition from {fault.status} to {status}."},
        )
    fault.status = status
    session.flush()
    return fault
