"""Database-derived dashboard aggregates."""
from app.services.lab_scope import demo_scope, restrict_query

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.models import Computer, Fault, KnowledgeBaseEntry, Laboratory, Repair
from app.schemas.dashboard import DashboardFault, DashboardRead, DashboardRepair
from app.schemas.laboratory import LaboratoryBrief


def dashboard_summary(session: Session, lab_id: int | None = None) -> DashboardRead:
    computer_count_stmt = select(Computer.status, func.count()).where(Computer.is_demo.is_(demo_scope(session)))
    if lab_id is not None:
        computer_count_stmt = computer_count_stmt.where(Computer.lab_id == lab_id)
    computer_count_stmt = restrict_query(session, computer_count_stmt, Computer)
    computer_counts = dict(session.execute(computer_count_stmt.group_by(Computer.status)).all())

    fault_count_stmt = select(Fault.status, func.count()).join(Computer, Fault.computer_id == Computer.id).where(
        Fault.is_demo.is_(demo_scope(session)), Computer.is_demo.is_(demo_scope(session))
    )
    if lab_id is not None:
        fault_count_stmt = fault_count_stmt.where(Computer.lab_id == lab_id)
    fault_count_stmt = restrict_query(session, fault_count_stmt, Fault)
    fault_counts = dict(session.execute(fault_count_stmt.group_by(Fault.status)).all())

    lab_query = select(func.count()).select_from(Laboratory).where(Laboratory.is_demo.is_(demo_scope(session)))
    if lab_id is not None:
        lab_query = lab_query.where(Laboratory.id == lab_id)
    lab_query = restrict_query(session, lab_query, Laboratory)
    total_labs = session.scalar(lab_query) or 0

    verified_query = select(func.count()).select_from(Repair).join(Fault).join(Computer).where(
        Repair.is_demo.is_(demo_scope(session)),
        Repair.verification_status == "verified",
        Repair.verification_details.is_not(None),
        Repair.verified_by_id.is_not(None),
        Repair.verified_at.is_not(None),
        Fault.is_demo.is_(demo_scope(session)),
        Computer.is_demo.is_(demo_scope(session)),
    )
    if lab_id is not None:
        verified_query = verified_query.where(Computer.lab_id == lab_id)

    knowledge_query = select(func.count()).select_from(KnowledgeBaseEntry).join(Repair).join(Fault).join(Computer).where(
        KnowledgeBaseEntry.is_demo.is_(demo_scope(session)),
        KnowledgeBaseEntry.is_active.is_(True),
        Repair.is_demo.is_(demo_scope(session)),
        Repair.verification_status == "verified",
        Repair.verification_details.is_not(None),
        Repair.verified_by_id.is_not(None),
        Repair.verified_at.is_not(None),
        Fault.is_demo.is_(demo_scope(session)),
        Computer.is_demo.is_(demo_scope(session)),
    )
    if lab_id is not None:
        knowledge_query = knowledge_query.where(Computer.lab_id == lab_id)

    recent_fault_query = (
        select(Fault)
        .join(Fault.computer)
        .options(joinedload(Fault.computer).joinedload(Computer.lab))
        .where(Fault.is_demo.is_(demo_scope(session)), Computer.is_demo.is_(demo_scope(session)))
        .order_by(Fault.reported_at.desc(), Fault.id.desc())
        .limit(5)
    )
    recent_repair_query = (
        select(Repair)
        .join(Repair.fault)
        .join(Fault.computer)
        .options(joinedload(Repair.fault).joinedload(Fault.computer).joinedload(Computer.lab))
        .where(Repair.is_demo.is_(demo_scope(session)), Fault.is_demo.is_(demo_scope(session)), Computer.is_demo.is_(demo_scope(session)))
        .order_by(Repair.created_at.desc(), Repair.id.desc())
        .limit(5)
    )
    if lab_id is not None:
        recent_fault_query = recent_fault_query.where(Computer.lab_id == lab_id)
        recent_repair_query = recent_repair_query.where(Computer.lab_id == lab_id)

    recent_faults = [
        DashboardFault(
            id=fault.id,
            title=fault.title,
            application=fault.application,
            status=fault.status,
            reported_at=fault.reported_at,
            pc_code=fault.computer.pc_code,
            lab=LaboratoryBrief.model_validate(fault.computer.lab),
        )
        for fault in session.scalars(recent_fault_query).all()
    ]
    recent_repairs = [
        DashboardRepair(
            id=repair.id,
            fault_id=repair.fault_id,
            verification_status=repair.verification_status,
            created_at=repair.created_at,
            repair_description=repair.repair_description,
            pc_code=repair.fault.computer.pc_code,
            lab=LaboratoryBrief.model_validate(repair.fault.computer.lab),
        )
        for repair in session.scalars(recent_repair_query).all()
    ]

    return DashboardRead(
        total_laboratories=total_labs,
        total_computers=sum(computer_counts.values()),
        healthy_computers=computer_counts.get("healthy", 0),
        computers_requiring_attention=computer_counts.get("attention", 0),
        critical_computers=computer_counts.get("critical", 0),
        offline_computers=computer_counts.get("offline", 0),
        unchecked_computers=computer_counts.get("unchecked", 0),
        open_faults=fault_counts.get("open", 0),
        in_progress_faults=fault_counts.get("in_progress", 0),
        escalated_faults=fault_counts.get("escalated", 0),
        resolved_faults=fault_counts.get("resolved", 0),
        verified_repairs=session.scalar(restrict_query(session, verified_query, Repair)) or 0,
        knowledge_base_entries=session.scalar(restrict_query(session, knowledge_query, KnowledgeBaseEntry)) or 0,
        recent_faults=recent_faults,
        recent_repair_activity=recent_repairs,
        is_demo=demo_scope(session),
        data_scope="demo" if demo_scope(session) else "institutional",
    )
