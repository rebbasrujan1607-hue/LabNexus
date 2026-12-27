"""Demo data and demo actor access boundaries for pre-authentication APIs."""

from collections.abc import Callable
import re

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import User


def require_demo_mode() -> None:
    if not get_settings().demo_mode and not get_settings().is_cloud_runtime:
        raise HTTPException(
            status_code=403,
            detail={"code": "demo_mode_disabled", "message": "Institutional data APIs are disabled until authentication is configured."},
        )


def demo_actor_dependency(*allowed_roles: str) -> Callable:
    """Build a dependency for the explicitly non-production demo actor header."""

    def get_demo_actor(request: Request, db: Session = Depends(get_db)) -> User:
        from app.services.staff_access import current_staff
        settings = get_settings()
        if settings.is_cloud_runtime:
            from app.services.cloud_access import staff_actor
            staff = current_staff(request, db)
            if staff.role not in allowed_roles:
                raise HTTPException(403, "This role cannot perform this operation.")
            return staff_actor(db, staff)
        if not settings.demo_mode or not settings.is_local_runtime:
            raise HTTPException(403, {"code": "demo_mutations_disabled", "message": "Demo actor mutations are disabled."})
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
            raise HTTPException(403, {"code": "demo_mutations_local_only", "message": "Demo mutations are available only on the local installation."})
        staff = current_staff(request, db)
        if staff.role not in allowed_roles:
            raise HTTPException(403, "This role cannot perform this operation.")
        # Existing maintenance records require a demo user foreign key. This is
        # a sample actor, not the identity of the authenticated staff member.
        actor = db.scalar(select(User).where(User.role == staff.role, User.is_demo.is_(True),
                                            User.is_active.is_(True)).order_by(User.id))
        if actor is None:
            raise HTTPException(409, "The matching demonstration actor is unavailable.")
        return actor

    return get_demo_actor


def guard_existing_api(request: Request, db: Session = Depends(get_db)):
    """Staff-only local APIs; hosted previews retain their separate read-only boundary."""
    from app.models import StaffAccount, StaffSession
    from app.services.staff_access import COOKIE, local_only, same_origin, token_hash
    from app.models.base import utc_now

    settings = get_settings()
    if settings.is_hosted_demo:
        return
    if settings.is_cloud_runtime:
        from app.services.cloud_access import cloud_staff
        if request.url.path.startswith("/api/agent/"):
            if settings.cloud_agent_enabled and request.method == "POST" and request.url.path in {
                "/api/agent/enroll", "/api/agent/heartbeat", "/api/agent/diagnostics", "/api/agent/report",
                "/api/agent/icons/check", "/api/agent/icons",
            }:
                return  # Device/grant authentication is performed by the agent route.
            raise HTTPException(403, "Cloud agent operations are disabled.")
        staff = cloud_staff(request, db, settings)
        if request.url.path == "/api/users" and staff.role != "admin":
            raise HTTPException(403, "User management requires an administrator.")
        if request.url.path.startswith("/api/monitoring/devices") and request.method not in {"GET", "HEAD"} and staff.role not in {"admin", "lab_assistant"}:
            raise HTTPException(403, "Device management is not permitted.")
        return
    if request.url.path.startswith("/api/agent/"):
        return  # Agent credentials remain authoritative.
    if request.method == "GET" and (request.url.path in {"/api/monitoring/devices", "/api/monitoring/status"}
            or re.fullmatch(r"/api/monitoring/icons/[0-9]+/[a-f0-9]{64}", request.url.path)):
        authorization = request.headers.get("authorization", "")
        if authorization.startswith("Bearer "):
            return  # The route validates the bearer credential and local boundary.
    local_only(request)
    token = request.cookies.get(COOKIE, "")
    if not token or len(token) > 128:
        raise HTTPException(401, "Staff sign-in required.")
    staff = db.scalar(select(StaffAccount).join(StaffSession, StaffSession.staff_id == StaffAccount.id)
                      .where(StaffSession.token_hash == token_hash(token), StaffSession.expires_at > utc_now(),
                             StaffAccount.active.is_(True)))
    if not staff:
        raise HTTPException(401, "Staff sign-in required.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        same_origin(request)
    if request.url.path == "/api/users" and staff.role != "admin":
        raise HTTPException(403, "User management requires an administrator.")
    if request.url.path.startswith("/api/monitoring/devices") and request.method not in {"GET", "HEAD"} and staff.role not in {"admin", "lab_assistant"}:
        raise HTTPException(403, "Device management is not permitted.")
    request.state.staff_role = staff.role
    if staff.role != "admin":
        from app.models import StaffLab
        db.info["staff_lab_ids"] = tuple(db.scalars(select(StaffLab.lab_id).where(StaffLab.staff_id == staff.id)))
