"""Local staff view of common symptoms. No records are changed by these endpoints."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Complaint, Computer, Fault, Laboratory
from app.services.common_faults import common_fault_view, symptom_signature
from app.services.monitoring import MONITORING_SESSION_COOKIE, validate_monitoring_operator_session
from app.services.staff_access import check_lab, current_staff, permitted_labs

router = APIRouter(prefix="/api/monitoring/common-faults", tags=["Common faults"])
Category = Literal["database", "software", "hardware", "resource", "connectivity", "unclassified"]


def scope(db, staff, lab_id):
    if lab_id is not None:
        check_lab(db, staff, lab_id)
    labs = permitted_labs(db, staff)
    return tuple(db.scalars(labs)) if labs is not None else None


def view(db, staff, request, lab_id=None, search="", category=None, record_scope="all"):
    labs = scope(db, staff, lab_id)
    settings = get_settings()
    monitoring = settings.is_cloud_runtime or validate_monitoring_operator_session(
        db, request.cookies.get(MONITORING_SESSION_COOKIE), settings, mark_revoked=False) is not None
    return common_fault_view(db, labs, monitoring_access=monitoring, lab_id=lab_id,
                             search=search, category=category, record_scope=record_scope)


@router.get("")
def list_common_faults(request: Request, response: Response,
                       lab_id: int | None = Query(None, gt=0), search: str = Query("", max_length=160),
                       category: Category | None = None, page: int = Query(1, ge=1),
                       record_scope: Literal["all", "real", "sample"] = "all",
                       limit: int = Query(30, ge=1, le=100), staff=Depends(current_staff),
                       db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    data = view(db, staff, request, lab_id, search, category, record_scope)
    groups = data.pop("groups")
    start = (page - 1) * limit
    return {**data, "total": len(groups), "page": page,
            "groups": [{k: v for k, v in g.items() if k != "computers"} for g in groups[start:start + limit]]}


@router.get("/{group_id}")
def common_fault_details(group_id: str, request: Request, response: Response,
                         offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100),
                         staff=Depends(current_staff), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    data = view(db, staff, request)
    group = next((g for g in data["groups"] if g["id"] == group_id), None)
    if group is None:
        raise HTTPException(404, "This fault group is no longer available in your scope.")
    history = []
    if group["signature"]:
        lab = group["lab_id"]
        computers = select(Computer.id).where(Computer.lab_id == lab, Computer.is_demo == group["is_demo"])
        # Only recent resolved records with the same specific symptom; bounded per source.
        for row in db.scalars(select(Complaint).where(Complaint.lab_id == lab,
                Complaint.computer_id.in_(computers), Complaint.status == "solved")
                .order_by(Complaint.resolved_at.desc()).limit(100)):
            if symptom_signature(row.description, row.category)[0] == group["signature"]:
                history.append(dict(source="student complaint", reference=row.id, computer_id=row.computer_id,
                                    resolved_at=row.resolved_at, description=row.description))
        for row in db.scalars(select(Fault).where(Fault.computer_id.in_(computers),
                Fault.is_demo == group["is_demo"], Fault.status == "resolved")
                .order_by(Fault.resolved_at.desc()).limit(100)):
            if symptom_signature(row.title + " " + row.reported_symptoms)[0] == group["signature"]:
                history.append(dict(source="fault report", reference=row.id, computer_id=row.computer_id,
                                    resolved_at=row.resolved_at, description=row.title))
    end = offset + limit
    return {**group, "computers": group["computers"][offset:end],
            "next_offset": end if end < group["computer_count"] else None,
            "history": history, "history_limit_per_source": 100}
