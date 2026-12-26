"""Apply assigned-lab boundaries to existing ORM reads in staff requests."""
from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria


@event.listens_for(Session, "do_orm_execute")
def restrict_staff_reads(state):
    ids = state.session.info.get("staff_lab_ids")
    if not state.is_select or not state.is_orm_statement:
        return
    from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair, User, ExaminationProfile, Complaint
    if state.session.info.get("cloud_staff"):
        state.statement = state.statement.options(*[
            with_loader_criteria(model, model.is_demo.is_(False), include_aliases=True)
            for model in (Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair, User, ExaminationProfile)
        ])
        # Complaints have no demo marker; scope through the real computer/lab.
        state.statement = state.statement.options(with_loader_criteria(
            Complaint, Complaint.computer_id.in_(select(Computer.__table__.c.id).where(
                Computer.__table__.c.is_demo.is_(False))), include_aliases=True))
    if ids is None:
        return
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
    if state.session.info.get("cloud_staff"):
        state.statement = state.statement.options(with_loader_criteria(Complaint, Complaint.lab_id.in_(ids), include_aliases=True))


def demo_scope(session: Session) -> bool:
    """Default to demo. Only authenticated cloud sessions select institutional data."""
    return not session.info.get("cloud_staff", False)


def restrict_query(session: Session, query, model):
    """Apply explicit lead-resource scope before pagination/count subqueries."""
    ids = session.info.get("staff_lab_ids")
    if ids is None:
        return query
    from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair, Complaint
    computers = select(Computer.__table__.c.id).where(Computer.__table__.c.lab_id.in_(ids))
    faults = select(Fault.__table__.c.id).where(Fault.__table__.c.computer_id.in_(computers))
    repairs = select(Repair.__table__.c.id).where(Repair.__table__.c.fault_id.in_(faults))
    conditions = {Laboratory: Laboratory.id.in_(ids), Computer: Computer.lab_id.in_(ids),
                  Fault: Fault.computer_id.in_(computers), Diagnostic: Diagnostic.computer_id.in_(computers),
                  Repair: Repair.fault_id.in_(faults), KnowledgeBaseEntry: KnowledgeBaseEntry.repair_id.in_(repairs),
                  Complaint: Complaint.lab_id.in_(ids)}
    return query.where(conditions[model]) if model in conditions else query
