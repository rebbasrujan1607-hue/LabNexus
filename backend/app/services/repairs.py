"""Repair attempts and atomic human verification workflow."""

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Computer, Fault, Repair, User
from app.models.base import utc_now
from app.services.knowledge import create_knowledge_entry
from app.services.resources import get_demo_fault_or_404, get_demo_repair_or_404


def repair_list(session: Session, *, fault_id: int | None, verification_status: str | None, lab_id: int | None, limit: int, offset: int):
    query = (
        select(Repair)
        .join(Repair.fault)
        .join(Fault.computer)
        .options(joinedload(Repair.knowledge_entry))
        .where(Repair.is_demo.is_(True), Fault.is_demo.is_(True), Computer.is_demo.is_(True))
    )
    if fault_id is not None:
        query = query.where(Repair.fault_id == fault_id)
    if verification_status is not None:
        query = query.where(Repair.verification_status == verification_status)
    if lab_id is not None:
        query = query.where(Computer.lab_id == lab_id)
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = session.scalars(query.order_by(Repair.created_at.desc(), Repair.id.desc()).limit(limit).offset(offset)).unique().all()
    return rows, total


def create_repair_attempt(session: Session, *, fault_id: int, actor: User, repair_description: str, input_method: str, transcription: str | None) -> Repair:
    fault = get_demo_fault_or_404(session, fault_id)
    if fault.status == "resolved":
        raise HTTPException(status_code=409, detail={"code": "fault_already_resolved", "message": "A repair attempt cannot be added to a resolved fault."})
    repair = Repair(
        fault_id=fault.id,
        performed_by_id=actor.id,
        repair_description=repair_description,
        verification_status="unverified",
        input_method=input_method,
        transcription=transcription,
        is_demo=True,
    )
    session.add(repair)
    session.flush()
    return repair


def verify_repair(session: Session, *, repair_id: int, actor: User, outcome: str, verification_details: str) -> Repair:
    repair = session.scalar(
        select(Repair)
        .options(joinedload(Repair.fault).joinedload(Fault.computer))
        .where(Repair.id == repair_id, Repair.is_demo.is_(True))
    )
    if repair is None:
        get_demo_repair_or_404(session, repair_id)

    if repair.verification_status != "unverified":
        raise HTTPException(
            status_code=409,
            detail={"code": "repair_already_finalized", "message": "This repair attempt already has a final verification outcome."},
        )
    fault = repair.fault
    if fault.status == "resolved":
        raise HTTPException(status_code=409, detail={"code": "fault_already_resolved", "message": "The associated fault is already resolved."})
    if fault.is_demo is not True or not repair.is_demo:
        raise HTTPException(status_code=404, detail={"code": "repair_not_found", "message": "Repair not found."})

    verified_at = utc_now()
    repair.verification_status = outcome
    repair.verification_details = verification_details
    repair.verified_by_id = actor.id
    repair.verified_at = verified_at

    if outcome == "verified":
        fault.status = "resolved"
        fault.resolved_at = verified_at
        create_knowledge_entry(
            session,
            repair_id=repair.id,
            application=fault.application,
            problem_title=fault.title,
            symptoms=fault.reported_symptoms,
            solution=repair.repair_description,
            keywords=f"{fault.application or ''}, {fault.title}, verified demo repair".strip(", "),
        )

    session.flush()
    return repair
