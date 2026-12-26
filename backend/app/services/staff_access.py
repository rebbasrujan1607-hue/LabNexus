"""Local staff authentication. Students never receive an identity or session."""
import hashlib
import hmac
import secrets
import socket
from datetime import timedelta
from ipaddress import ip_address

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import StaffAccount, StaffLab, StaffSession
from app.models.base import utc_now
from app.services.password_hash import hash_password

COOKIE = "labnexus_staff"
SESSION_SECONDS = 28800


def check_password(password: str, stored: str) -> bool:
    try:
        salt, expected = stored.split(":")
        digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1)
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def consent_session_metadata(db: Session, token: str) -> dict:
    """Non-authenticating browser reference for this specific login session."""
    session = db.get(StaffSession, token_hash(token))
    if session is None:
        raise HTTPException(401, "Staff sign-in required.")
    reference = hashlib.sha256(b"labnexus-groq-consent\0" + token.encode()).hexdigest()
    return {"consent_session_id": reference, "session_expires_at": session.expires_at.isoformat()}


def validate_groq_consent_session(db: Session, token: str, reference: str | None) -> None:
    expected = consent_session_metadata(db, token)["consent_session_id"]
    if not reference or not hmac.compare_digest(expected, reference):
        raise HTTPException(401, "Staff session changed. Sign in again to review AI consent.")


def local_only(request: Request):
    settings = get_settings()
    if not settings.is_local_runtime:
        raise HTTPException(403, "This operation is available only on the local installation.")
    try:
        loopback = ip_address(request.client.host).is_loopback if request.client else False
    except ValueError:
        loopback = False
    if settings.monitoring_lan_enabled and request.client and request.client.host == settings.monitoring_lan_address:
        # The central host may reach its own verified LAN listener.
        loopback = True
    if not loopback and settings.local_trusted_proxy and not settings.monitoring_lan_enabled:
        # Compose explicitly trusts only its frontend service's socket address.
        # Its published port must remain bound to host loopback.
        try:
            addresses = {item[4][0] for item in socket.getaddrinfo(settings.local_trusted_proxy, None)}
            loopback = bool(request.client and request.client.host in addresses)
        except OSError:
            pass
    if not loopback:
        raise HTTPException(403, "Local access required.")


def same_origin(request: Request):
    # Compare with configured origins, never with a caller-supplied Host header.
    allowed = set(get_settings().allowed_origins) | {"http://127.0.0.1:8000", "http://localhost:8000", "http://localhost", "http://127.0.0.1", "https://localhost", "https://127.0.0.1"}
    if request.headers.get("origin") not in allowed:
        raise HTTPException(403, "A trusted local origin is required.")


def current_staff(request: Request, db: Session = Depends(get_db)) -> StaffAccount:
    settings = get_settings()
    if settings.is_cloud_runtime:
        from app.services.cloud_access import cloud_staff
        return cloud_staff(request, db, settings)
    local_only(request)
    token = request.cookies.get(COOKIE, "")
    if not token or len(token) > 128:
        raise HTTPException(401, "Staff sign-in required.")
    account = db.scalar(select(StaffAccount).join(StaffSession, StaffSession.staff_id == StaffAccount.id)
                        .where(StaffSession.token_hash == token_hash(token), StaffSession.expires_at > utc_now(), StaffAccount.active.is_(True)))
    if account is None:
        raise HTTPException(401, "Staff sign-in required.")
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        same_origin(request)
    return account


def require_roles(*roles):
    def dependency(staff: StaffAccount = Depends(current_staff)):
        if staff.role not in roles:
            raise HTTPException(403, "This role cannot perform this operation.")
        return staff
    return dependency


def permitted_labs(db: Session, staff: StaffAccount):
    if staff.role == "admin":
        return None
    return select(StaffLab.lab_id).where(StaffLab.staff_id == staff.id)


def check_lab(db: Session, staff: StaffAccount, lab_id: int):
    if db.info.get("cloud_staff"):
        from app.models import Laboratory
        if db.scalar(select(Laboratory.id).where(Laboratory.id == lab_id, Laboratory.is_demo.is_(False))) is None:
            raise HTTPException(404, "Laboratory not found.")
    if staff.role != "admin" and db.get(StaffLab, (staff.id, lab_id)) is None:
        raise HTTPException(403, "This laboratory is outside your assigned scope.")


def create_session(db: Session, account: StaffAccount) -> str:
    token = secrets.token_urlsafe(32)
    db.add(StaffSession(token_hash=token_hash(token), staff_id=account.id,
                        expires_at=utc_now() + timedelta(seconds=SESSION_SECONDS)))
    db.flush()
    return token
