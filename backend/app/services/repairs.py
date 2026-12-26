"""Repair attempts and atomic human verification workflow."""
from app.services.lab_scope import demo_scope, restrict_query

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
        .where(Repair.is_demo.is_(demo_scope(session)), Fault.is_demo.is_(demo_scope(session)), Computer.is_demo.is_(demo_scope(session)))
    )
    if fault_id is not None:
        query = query.where(Repair.fault_id == fault_id)
    if verification_status is not None:
        query = query.where(Repair.verification_status == verification_status)
    if lab_id is not None:
        query = query.where(Computer.lab_id == lab_id)
    query = restrict_query(session, query, Repair)
    total = session.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = session.scalars(query.order_by(Repair.created_at.desc(), Repair.id.desc()).limit(limit).offset(offset)).unique().all()
    return rows, total


def create_repair_attempt(session: Session, *, fault_id: int, actor: User, repair_description: str, input_method: str, transcription: str | None) -> Repair:
    fault = get_demo_fault_or_404(session, fault_id)
    if session.info.get("cloud_staff"):
        # Serialize competing creation/verification against the same fault.
        fault = session.scalar(select(Fault).where(Fault.id == fault.id).with_for_update().execution_options(populate_existing=True))
    if fault.status == "resolved":
        raise HTTPException(status_code=409, detail={"code": "fault_already_resolved", "message": "A repair attempt cannot be added to a resolved fault."})
    repair = Repair(
        fault_id=fault.id,
        performed_by_id=actor.id,
        repair_description=repair_description,
        verification_status="unverified",
        input_method=input_method,
        transcription=transcription,
        is_demo=demo_scope(session),
    )
    session.add(repair)
    session.flush()
    return repair


def verify_repair(session: Session, *, repair_id: int, actor: User, outcome: str, verification_details: str) -> Repair:
    repair = session.scalar(
        select(Repair)
        .options(joinedload(Repair.fault).joinedload(Fault.computer))
        .where(Repair.id == repair_id, Repair.is_demo.is_(demo_scope(session)))
    )
    if repair is None:
        get_demo_repair_or_404(session, repair_id)

    if session.info.get("cloud_staff"):
        session.scalar(select(Fault).where(Fault.id == repair.fault_id).with_for_update().execution_options(populate_existing=True))
        repair = session.scalar(select(Repair).where(Repair.id == repair_id).with_for_update().execution_options(populate_existing=True))
    if repair.verification_status != "unverified":
        raise HTTPException(
            status_code=409,
            detail={"code": "repair_already_finalized", "message": "This repair attempt already has a final verification outcome."},
        )
    fault = repair.fault
    if fault.status == "resolved":
        raise HTTPException(status_code=409, detail={"code": "fault_already_resolved", "message": "The associated fault is already resolved."})
    if fault.is_demo != demo_scope(session) or repair.is_demo != demo_scope(session):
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
            keywords=f"{fault.application or ''}, {fault.title}, verified repair".strip(", "),
        )

    session.flush()
    return repair
