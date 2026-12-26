"""Anonymous local complaints. No student account, identifier or session."""
from collections import deque
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.config import get_settings
from app.services import cloud_access as cloud
from app.models import Complaint, Computer, Laboratory, StaffAccount, StaffSession
from app.models.base import utc_now
from app.services.complaints import serialize, submit
from app.services.staff_access import COOKIE, check_lab, current_staff, local_only, permitted_labs, require_roles, same_origin, token_hash

router = APIRouter(prefix="/api/complaints", tags=["student complaints"])
Category = Literal["software", "hardware"]
Status = Literal["pending", "solved"]
_submissions = deque()
_lock = Lock()


class ComplaintCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lab_id: int = Field(gt=0)
    computer_id: int = Field(gt=0)
    category: Category
    description: str = Field(min_length=3, max_length=1000)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value):
        value = value.strip()
        if len(value) < 3 or not any(c.isalnum() for c in value):
            raise ValueError("Enter a problem description.")
        return value


def optional_staff(request, db):
    token = request.cookies.get(COOKIE, "")
    if not token or len(token) > 128:
        return None
    return db.scalar(select(StaffAccount).join(StaffSession, StaffSession.staff_id == StaffAccount.id)
                     .where(StaffSession.token_hash == token_hash(token), StaffSession.expires_at > utc_now(),
                            StaffAccount.active.is_(True)))


@router.get("/labs")
def labs(request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    if settings.is_cloud_runtime:
        if request.cookies.get(cloud.CLOUD_COOKIE):
            staff = current_staff(request, db)
            query = select(Laboratory).where(Laboratory.is_demo.is_(False)).order_by(Laboratory.name)
            if staff.role != "admin":
                query = query.where(Laboratory.id.in_(permitted_labs(db, staff)))
        else:
            lab_id = cloud.student_lab(request, db, settings)
            query = select(Laboratory).where(Laboratory.id == lab_id, Laboratory.is_demo.is_(False))
        return [{"id": lab.id, "name": lab.name} for lab in db.scalars(query)]
    local_only(request)
    response.headers["Cache-Control"] = "no-store"
    query = select(Laboratory).order_by(Laboratory.name)
    staff = optional_staff(request, db)
    if staff and staff.role != "admin":
        query = query.where(Laboratory.id.in_(permitted_labs(db, staff)))
    return [{"id": lab.id, "name": lab.name} for lab in db.scalars(query)]


@router.get("/labs/{lab_id}/computers")
def computers(lab_id: int, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    if settings.is_cloud_runtime:
        if request.cookies.get(cloud.CLOUD_COOKIE):
            staff = current_staff(request, db)
            check_lab(db, staff, lab_id)
        elif cloud.student_lab(request, db, settings) != lab_id:
            raise HTTPException(404, "Laboratory not found.")
        return [{"id": c.id, "pc_code": c.pc_code} for c in db.scalars(select(Computer).where(
            Computer.lab_id == lab_id, Computer.is_demo.is_(False), Computer.deleted_at.is_(None)).order_by(Computer.pc_code))]
    local_only(request)
    staff = optional_staff(request, db)
    if staff:
        check_lab(db, staff, lab_id)
    if not db.get(Laboratory, lab_id):
        raise HTTPException(404, "Laboratory not found.")
    response.headers["Cache-Control"] = "no-store"
    return [{"id": c.id, "pc_code": c.pc_code} for c in db.scalars(select(Computer).where(
        Computer.lab_id == lab_id, Computer.deleted_at.is_(None)).order_by(Computer.pc_code))]


def complaint_query(db, category, status, lab_id, scope=None):
    query = select(Complaint, Laboratory.name, Computer.pc_code).join(
        Laboratory, Laboratory.id == Complaint.lab_id).join(Computer, Computer.id == Complaint.computer_id)
    if scope is not None:
        query = query.where(Complaint.lab_id.in_(scope))
    if category:
        query = query.where(Complaint.category == category)
    if status:
        query = query.where(Complaint.status == status)
    if lab_id:
        query = query.where(Complaint.lab_id == lab_id)
    return [serialize(row, name, code) for row, name, code in db.execute(query.order_by(Complaint.reported_at.desc(), Complaint.id.desc()))]


@router.get("")
def list_complaints(request: Request, response: Response, category: Category | None = None,
                    status: Status | None = None, lab_id: int | None = Query(None, gt=0),
                    db: Session = Depends(get_db)):
    if get_settings().is_cloud_runtime:
        staff = current_staff(request, db)
        if lab_id:
            check_lab(db, staff, lab_id)
        return complaint_query(db, category, status, lab_id, permitted_labs(db, staff))
    local_only(request)
    response.headers["Cache-Control"] = "no-store"
    staff = optional_staff(request, db)
    if staff and lab_id:
        check_lab(db, staff, lab_id)
    return complaint_query(db, category, status, lab_id, permitted_labs(db, staff) if staff else None)


@router.post("", status_code=201)
def create(payload: ComplaintCreate, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    if settings.is_cloud_runtime:
        cloud.enforce_origin(request, settings)
        lab_id = cloud.student_lab(request, db, settings)
        cloud.rate_limit(db, settings, ("student-submit-global", 60), (f"student-submit:{lab_id}", 20))
        if payload.lab_id != lab_id:
            raise HTTPException(404, "Laboratory or computer not found.")
        try:
            submit(db, payload)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            # Do not expose the existence or identifier of another student's complaint.
        return {"accepted": True, "status": "pending"}
    local_only(request)
    same_origin(request)
    if COOKIE in request.cookies:
        raise HTTPException(403, "Sign out of staff access to submit an anonymous complaint.")
    # Global, short-lived limiter: no student identifiers or IP history.
    with _lock:
        now = monotonic()
        while _submissions and _submissions[0] < now - 60:
            _submissions.popleft()
        if len(_submissions) >= 120:
            raise HTTPException(429, "Too many submissions. Please try again shortly.")
        _submissions.append(now)
    row = submit(db, payload)
    lab = db.get(Laboratory, row.lab_id)
    computer = db.get(Computer, row.computer_id)
    response.headers["Cache-Control"] = "no-store"
    return serialize(row, lab.name, computer.pc_code)


@router.get("/staff")
def staff_list(response: Response, category: Category | None = None, status: Status | None = None,
               lab_id: int | None = Query(None, gt=0), staff=Depends(current_staff), db: Session = Depends(get_db)):
    if lab_id:
        check_lab(db, staff, lab_id)
    response.headers["Cache-Control"] = "no-store"
    return complaint_query(db, category, status, lab_id, permitted_labs(db, staff))


@router.post("/{complaint_id}/solve")
def solve(complaint_id: int, request: Request, response: Response,
          staff=Depends(require_roles("lab_assistant")), db: Session = Depends(get_db)):
    row = db.get(Complaint, complaint_id)
    if not row:
        raise HTTPException(404, "Complaint not found.")
    check_lab(db, staff, row.lab_id)
    # Conditional update preserves the first resolution time under concurrent requests.
    from sqlalchemy import update
    db.execute(update(Complaint).where(Complaint.id == row.id, Complaint.status == "pending")
               .values(status="solved", resolved_at=utc_now()).execution_options(synchronize_session=False))
    db.refresh(row)
    response.headers["Cache-Control"] = "no-store"
    return serialize(row, db.get(Laboratory, row.lab_id).name, db.get(Computer, row.computer_id).pc_code)
