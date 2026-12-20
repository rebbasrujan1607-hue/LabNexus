"""Apply assigned-lab boundaries to existing ORM reads in staff requests."""
from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria


@event.listens_for(Session, "do_orm_execute")
def restrict_staff_reads(state):
    ids = state.session.info.get("staff_lab_ids")
    if ids is None or not state.is_select or not state.is_orm_statement:
        return
    from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair

    computers = select(Computer.__table__.c.id).where(Computer.__table__.c.lab_id.in_(ids))
    faults = select(Fault.__table__.c.id).where(Fault.__table__.c.computer_id.in_(computers))
    repairs = select(Repair.__table__.c.id).where(Repair.__table__.c.fault_id.in_(faults))
    state.statement = state.statement.options(
        with_loader_criteria(Laboratory, Laboratory.id.in_(ids), include_aliases=True),
        with_loader_criteria(Computer, Computer.lab_id.in_(ids), include_aliases=True),
        with_loader_criteria(Fault, Fault.computer_id.in_(computers), include_aliases=True),
        with_loader_criteria(Diagnostic, Diagnostic.computer_id.in_(computers), include_aliases=True),
        with_loader_criteria(Repair, Repair.fault_id.in_(faults), include_aliases=True),
        with_loader_criteria(KnowledgeBaseEntry, KnowledgeBaseEntry.repair_id.in_(repairs), include_aliases=True),
    )
