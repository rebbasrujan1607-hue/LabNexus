"""Provisioned staff access; no student accounts or self-selected privileges."""
import secrets
import time
from collections import deque
from functools import lru_cache
from datetime import timedelta
from sqlalchemy import delete
from threading import Lock
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.config import get_settings
from app.models import CloudStaffIdentity, CloudStudentGrant, User
from app.models.base import utc_now
from app.services import cloud_access as cloud
from app.models import Laboratory, StaffAccount, StaffLab, StaffSession
from app.services.staff_access import (
    COOKIE, SESSION_SECONDS, check_password, consent_session_metadata, create_session, current_staff,
    hash_password, local_only, require_roles, same_origin, token_hash,
)

router = APIRouter(prefix="/api/staff", tags=["staff access"])
Role = Literal["admin", "faculty", "lab_assistant"]
_attempts = deque()
_lock = Lock()
# Fixed dummy hash prevents an unknown username from skipping password derivation.
_dummy = hash_password(secrets.token_urlsafe(32))


@lru_cache(maxsize=1)
def _cloud_dummy():
    return cloud.cloud_password_hash(secrets.token_urlsafe(32))


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(StrictModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class AccountCreate(StrictModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=80, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=256)
    role: Role
    lab_ids: list[int] = Field(default_factory=list, max_length=200)


def profile(db, staff):
    labs = list(db.scalars(select(StaffLab.lab_id).where(StaffLab.staff_id == staff.id)))
    return {"id": staff.id, "username": staff.username, "role": staff.role, "active": staff.active, "lab_ids": labs}


@router.post("/session")
def login(payload: Login, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    if settings.is_cloud_runtime:
        cloud.enforce_origin(request, settings)
        username = cloud.normalize_username(payload.username)
        cloud.rate_limit(db, settings, ("auth-global", 60))
        cloud.rate_limit(db, settings, (f"auth-name:{username}", 8))
        staff = db.scalar(select(StaffAccount).join(CloudStaffIdentity, CloudStaffIdentity.staff_id == StaffAccount.id)
                          .where(StaffAccount.username == username).with_for_update(of=StaffAccount))
        valid = cloud.cloud_password_valid(payload.password, staff.password_hash if staff else _cloud_dummy())
        if not valid or not staff or not staff.active:
            raise HTTPException(401, "Invalid staff credentials.")
        previous = request.cookies.get(cloud.CLOUD_COOKIE)
        if previous and len(previous) == 43:
            db.execute(delete(StaffSession).where(StaffSession.token_hash == cloud.hash_token(previous)))
        return {**profile(db, staff), **cloud.issue_session(db, staff, settings, response)}
    local_only(request)
    same_origin(request)
    with _lock:
        now = time.monotonic()
        while _attempts and _attempts[0] < now - 60:
            _attempts.popleft()
        if len(_attempts) >= 30:
            raise HTTPException(429, "Too many sign-in attempts. Try again shortly.")
        _attempts.append(now)
    staff = db.scalar(select(StaffAccount).where(StaffAccount.username == payload.username))
    valid = check_password(payload.password, staff.password_hash if staff else _dummy)
    if not valid or not staff or not staff.active:
        raise HTTPException(401, "Invalid staff credentials.")
    token = create_session(db, staff)
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True,
                        secure=request.url.scheme == "https", samesite="strict", path="/api")
    response.headers["Cache-Control"] = "no-store"
    return {**profile(db, staff), **consent_session_metadata(db, token)}


@router.get("/session")
def session(request: Request, response: Response, staff=Depends(current_staff), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    if get_settings().is_cloud_runtime:
        return {**profile(db, staff), **cloud.session_metadata(request, db)}
    return {**profile(db, staff), **consent_session_metadata(db, request.cookies.get(COOKIE, ""))}


@router.delete("/session")
def logout(request: Request, response: Response, staff=Depends(current_staff), db: Session = Depends(get_db)):
    if get_settings().is_cloud_runtime:
        db.scalar(select(StaffAccount).where(StaffAccount.id == staff.id).with_for_update())
        deleted = db.execute(delete(StaffSession).where(StaffSession.token_hash == cloud.hash_token(request.cookies[cloud.CLOUD_COOKIE])))
        # If a concurrently authorized rotation already replaced this cookie,
        # fail closed by revoking the account's sessions rather than leaving a
        # freshly rotated token valid after sign-out.
        if deleted.rowcount == 0:
            db.execute(delete(StaffSession).where(StaffSession.staff_id == staff.id))
        cloud.revoke_cookie(response)
        return {"ok": True}
    row = db.get(StaffSession, token_hash(request.cookies.get(COOKIE, "")))
    if row:
        db.delete(row)
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"
    return {"ok": True}


@router.get("/accounts")
def accounts(_admin=Depends(require_roles("admin")), db: Session = Depends(get_db)):
    query = select(StaffAccount).order_by(StaffAccount.username)
    if get_settings().is_cloud_runtime:
        query = query.join(CloudStaffIdentity, CloudStaffIdentity.staff_id == StaffAccount.id)
    return [profile(db, staff) for staff in db.scalars(query)]


@router.post("/accounts", status_code=201)
def create_account(payload: AccountCreate, _admin=Depends(require_roles("admin")), db: Session = Depends(get_db)):
    is_cloud = get_settings().is_cloud_runtime
    username = cloud.normalize_username(payload.username) if is_cloud else payload.username
    if db.scalar(select(StaffAccount.id).where(StaffAccount.username == username)):
        raise HTTPException(409, "Staff username already exists.")
    ids = set(payload.lab_ids)
    found = set(db.scalars(select(Laboratory.id).where(Laboratory.id.in_(ids)))) if ids else set()
    if found != ids or (payload.role != "admin" and not ids):
        raise HTTPException(422, "Select valid laboratory assignments for this staff role.")
    if is_cloud:
        staff = cloud.create_cloud_staff(db, username, payload.password, payload.role)
    else:
        staff = StaffAccount(username=username, password_hash=hash_password(payload.password), role=payload.role)
        db.add(staff)
        db.flush()
    db.add_all(StaffLab(staff_id=staff.id, lab_id=lab_id) for lab_id in ids)
    db.flush()
    return profile(db, staff)


class AccountUpdate(StrictModel):
    role: Role
    active: bool
    lab_ids: list[int] = Field(default_factory=list, max_length=200)


@router.patch("/accounts/{staff_id}")
def update_account(staff_id: int, payload: AccountUpdate, admin=Depends(require_roles("admin")), db: Session = Depends(get_db)):
    from sqlalchemy import delete
    staff = db.scalar(select(StaffAccount).where(StaffAccount.id == staff_id).with_for_update()) if get_settings().is_cloud_runtime else db.get(StaffAccount, staff_id)
    if not staff:
        raise HTTPException(404, "Staff account not found.")
    if staff.id == admin.id:
        raise HTTPException(409, "An administrator cannot change their own access here.")
    ids = set(payload.lab_ids)
    found = set(db.scalars(select(Laboratory.id).where(Laboratory.id.in_(ids)))) if ids else set()
    if ids != found or (payload.role != "admin" and not ids):
        raise HTTPException(422, "Select valid laboratory assignments for this staff role.")
    staff.role, staff.active = payload.role, payload.active
    if get_settings().is_cloud_runtime:
        identity = db.get(CloudStaffIdentity, staff_id)
        if not identity:
            raise HTTPException(404, "Staff account not found.")
        actor = db.get(User, identity.user_id)
        actor.role, actor.is_active = payload.role, payload.active
    db.flush()
    db.execute(delete(StaffLab).where(StaffLab.staff_id == staff_id))
    db.execute(delete(StaffSession).where(StaffSession.staff_id == staff_id))
    db.add_all(StaffLab(staff_id=staff_id, lab_id=lab_id) for lab_id in ids)
    db.flush()
    return profile(db, staff)


class LabCreate(StrictModel):
    lab_code: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    name: str = Field(min_length=2, max_length=160)
    location: str = Field(min_length=1, max_length=240)


class ComputerCreate(StrictModel):
    pc_code: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/labs", status_code=201)
def create_lab(payload: LabCreate, request: Request, staff=Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if db.scalar(select(Laboratory.id).where(Laboratory.lab_code == payload.lab_code)):
        raise HTTPException(409, "Laboratory code already exists.")
    lab = Laboratory(**payload.model_dump(), is_demo=bool(getattr(request.app.state, "isolated_full_demo", False)))
    db.add(lab)
    db.flush()
    return {"id": lab.id, "name": lab.name}


@router.post("/labs/{lab_id}/computers", status_code=201)
def create_computer(lab_id: int, payload: ComputerCreate, staff=Depends(require_roles("admin", "lab_assistant")), db: Session = Depends(get_db)):
    from app.models import Computer
    from app.services.staff_access import check_lab
    lab = db.get(Laboratory, lab_id)
    if not lab:
        raise HTTPException(404, "Laboratory not found.")
    check_lab(db, staff, lab_id)
    if db.scalar(select(Computer.id).where(Computer.lab_id == lab_id, Computer.pc_code == payload.pc_code)):
        raise HTTPException(409, "Computer code already exists in this laboratory.")
    computer = Computer(lab_id=lab_id, pc_code=payload.pc_code, is_demo=lab.is_demo)
    db.add(computer)
    db.flush()
    return {"id": computer.id, "pc_code": computer.pc_code}


@router.get("/labs")
def list_managed_labs(staff=Depends(current_staff), db: Session = Depends(get_db)):
    from app.models import Computer
    from app.services.staff_access import permitted_labs
    query = select(Laboratory).order_by(Laboratory.name)
    scope = permitted_labs(db, staff)
    if scope is not None:
        query = query.where(Laboratory.id.in_(scope))
    return [{"id": lab.id, "name": lab.name, "lab_code": lab.lab_code, "location": lab.location,
             "computers": [{"id": c.id, "pc_code": c.pc_code, "display_name": c.display_name} for c in db.scalars(
                 select(Computer).where(Computer.lab_id == lab.id, Computer.deleted_at.is_(None)).order_by(Computer.pc_code))]}
            for lab in db.scalars(query)]


class LabUpdate(StrictModel):
    name: str = Field(min_length=2, max_length=160)
    location: str = Field(min_length=1, max_length=240)


@router.patch("/labs/{lab_id}")
def update_lab(lab_id: int, payload: LabUpdate, staff=Depends(require_roles("admin", "lab_assistant")), db: Session = Depends(get_db)):
    from app.services.staff_access import check_lab
    lab = db.get(Laboratory, lab_id)
    if not lab:
        raise HTTPException(404, "Laboratory not found.")
    check_lab(db, staff, lab_id)
    lab.name, lab.location = payload.name, payload.location
    return {"id": lab.id, "name": lab.name}


class ComputerUpdate(StrictModel):
    display_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=1000)


@router.patch("/computers/{computer_id}")
def update_computer(computer_id: int, payload: ComputerUpdate, staff=Depends(require_roles("admin", "lab_assistant")),
                    db: Session = Depends(get_db)):
    from app.models import Computer
    from app.services.staff_access import check_lab
    computer = db.get(Computer, computer_id)
    if not computer or computer.deleted_at:
        raise HTTPException(404, "Computer not found.")
    check_lab(db, staff, computer.lab_id)
    if "display_name" in payload.model_fields_set:
        computer.display_name = payload.display_name
    if "description" in payload.model_fields_set:
        computer.description = payload.description
    return {"id": computer.id, "pc_code": computer.pc_code, "display_name": computer.display_name}


@router.post("/session/rotate")
def rotate_session(request: Request, response: Response, staff=Depends(current_staff), db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.is_cloud_runtime:
        raise HTTPException(404, "Not found.")
    cloud.rate_limit(db, settings, (f"session-rotate:{staff.id}", 10))
    locked_staff = db.scalar(select(StaffAccount).where(StaffAccount.id == staff.id, StaffAccount.active.is_(True)).with_for_update())
    if locked_staff is None:
        raise HTTPException(401, "Staff sign-in required.")
    old = db.scalar(select(StaffSession).where(
        StaffSession.token_hash == cloud.hash_token(request.cookies[cloud.CLOUD_COOKIE]),
        StaffSession.staff_id == staff.id, StaffSession.expires_at > utc_now()).with_for_update())
    if old is None:
        raise HTTPException(401, "Staff sign-in required.")
    db.delete(old)
    db.flush()
    return {**profile(db, staff), **cloud.issue_session(db, staff, settings, response)}


@router.delete("/session/all")
def revoke_all_sessions(request: Request, response: Response, staff=Depends(current_staff), db: Session = Depends(get_db)):
    if not get_settings().is_cloud_runtime:
        raise HTTPException(404, "Not found.")
    db.scalar(select(StaffAccount).where(StaffAccount.id == staff.id).with_for_update())
    db.execute(delete(StaffSession).where(StaffSession.staff_id == staff.id))
    cloud.revoke_cookie(response)
    return {"ok": True}


class StudentGrantCreate(StrictModel):
    expires_in_minutes: int = Field(default=60, ge=5, le=1440)


@router.post("/labs/{lab_id}/student-access", status_code=201)
def rotate_student_access(lab_id: int, payload: StudentGrantCreate, admin=Depends(require_roles("admin")), db: Session = Depends(get_db)):
    settings = get_settings()
    if not settings.is_cloud_runtime or not settings.cloud_student_enabled:
        raise HTTPException(404, "Not found.")
    lab = db.scalar(select(Laboratory).where(Laboratory.id == lab_id, Laboratory.is_demo.is_(False)).with_for_update())
    if lab is None:
        raise HTTPException(404, "Laboratory not found.")
    token = secrets.token_urlsafe(32)
    expiry = utc_now() + timedelta(minutes=payload.expires_in_minutes)
    grant = db.get(CloudStudentGrant, lab_id)
    if grant:
        grant.token_hash, grant.expires_at = cloud.hash_token(token), expiry
    else:
        db.add(CloudStudentGrant(lab_id=lab_id, token_hash=cloud.hash_token(token), expires_at=expiry))
    return {"access_code": token, "expires_at": expiry.isoformat(), "lab_id": lab_id}


@router.delete("/labs/{lab_id}/student-access")
def revoke_student_access(lab_id: int, admin=Depends(require_roles("admin")), db: Session = Depends(get_db)):
    if not get_settings().is_cloud_runtime:
        raise HTTPException(404, "Not found.")
    db.execute(delete(CloudStudentGrant).where(CloudStudentGrant.lab_id == lab_id))
    return {"ok": True}
