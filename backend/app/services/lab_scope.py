"""Apply assigned-lab boundaries to existing ORM reads in staff requests."""
import re

from sqlalchemy import event, select
from sqlalchemy.orm import Session, with_loader_criteria


WORKSPACE_HEADER = "X-LabNexus-Workspace"
_DEMO_READ = re.compile(
    r"/api/(?:dashboard|(?:labs|faults|repairs|diagnostics|exam-profiles)(?:/[0-9]+)?"
    r"|computers(?:/[0-9]+(?:/history|/diagnostics|/qr-code)?)?)"
)


def workspace_allowed(request) -> bool:
    """Deny unfamiliar selectors and routes, including agent and student APIs."""
    values = request.headers.getlist(WORKSPACE_HEADER)
    if not values or values == ["live"]:
        return True
    if values != ["demo"]:
        return False
    path = request.scope["path"]
    # Assessment computes a result without storing it. Normal CSRF checks apply.
    return ((request.method == "GET" and _DEMO_READ.fullmatch(path) is not None)
            or (request.method == "POST" and path == "/api/exam-readiness/check"))


@event.listens_for(Session, "do_orm_execute")
def restrict_staff_reads(state):
    ids = state.session.info.get("staff_lab_ids")
    if not state.is_select or not state.is_orm_statement:
        return
    from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair, User, ExaminationProfile, Complaint
    if state.session.info.get("cloud_staff"):
        state.statement = state.statement.options(*[
            with_loader_criteria(model, model.is_demo.is_(demo_scope(state.session)), include_aliases=True)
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
    """Cloud defaults to Live. Other runtimes retain their existing scope."""
    return not session.info.get("cloud_staff", False) or session.info.get("demo_workspace", False)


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
