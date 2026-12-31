"""Phase 4 cloud-only authentication and authorization primitives."""
import hashlib
import hmac
import re
import secrets
from datetime import timedelta
from uuid import uuid4
from threading import BoundedSemaphore, Lock
from contextlib import contextmanager
from weakref import WeakKeyDictionary

from fastapi import HTTPException
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import CloudRateBucket, CloudStaffIdentity, CloudStudentGrant, Laboratory, StaffAccount, StaffLab, StaffSession, User
from app.models.base import utc_now

CLOUD_COOKIE = "__Host-labnexus_staff"
CSRF_HEADER = "X-CSRF-Token"
STUDENT_HEADER = "X-LabNexus-Student-Access"
_rate_engines = WeakKeyDictionary()
_rate_lock = Lock()
# Argon2id consumes 32 MiB per invocation. A persistent request rate limit
# alone does not bound simultaneous memory use on a small hosted instance.
# The deployment runs one worker; this caps that worker to two hash jobs.
_password_slots = BoundedSemaphore(2)


@contextmanager
def _password_slot():
    if not _password_slots.acquire(timeout=2):
        raise HTTPException(503, "Authentication is temporarily busy. Please retry shortly.",
                            headers={"Retry-After": "3"})
    try:
        yield
    finally:
        _password_slots.release()


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def hash_token(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def csrf_token(token: str) -> str:
    return hashlib.sha256(b"labnexus-cloud-csrf-v1\0" + token.encode()).hexdigest()


def _hasher():
    from argon2 import PasswordHasher, Type
    return PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1, type=Type.ID)


def cloud_password_hash(password: str) -> str:
    if not 14 <= len(password) <= 256:
        raise HTTPException(422, "Cloud staff passwords must contain 14–256 characters.")
    with _password_slot():
        return _hasher().hash(password)


def cloud_password_valid(password: str, stored: str) -> bool:
    from argon2.exceptions import VerificationError, InvalidHashError
    try:
        with _password_slot():
            return stored.startswith("$argon2id$") and _hasher().verify(stored, password)
    except (VerificationError, InvalidHashError, ValueError):
        return False


def normalize_username(value: str) -> str:
    return value.strip().lower()


def create_cloud_staff(db: Session, username: str, password: str, role: str) -> StaffAccount:
    username = normalize_username(username)
    if not re.fullmatch(r"[a-z0-9_.-]{3,80}", username) or role not in {"admin", "faculty", "lab_assistant"}:
        raise HTTPException(422, "Invalid staff account fields.")
    staff = StaffAccount(username=username, password_hash=cloud_password_hash(password), role=role)
    # Maintenance provenance references the actual provisioned staff account.
    # The legacy User email is an internal, non-deliverable identifier.
    actor = User(name=username, email=f"{uuid4().hex}@staff.labnexus.invalid", role=role, is_demo=False)
    db.add_all([staff, actor])
    db.flush()
    db.add(CloudStaffIdentity(staff_id=staff.id, user_id=actor.id))
    db.flush()
    return staff


def provision_initial_admin(db: Session, username: str, password: str) -> StaffAccount:
    if db.get_bind().dialect.name != "postgresql":
        raise RuntimeError("Cloud administrator provisioning requires PostgreSQL.")
    db.execute(text("SELECT pg_advisory_xact_lock(716403, 4)"))
    if db.scalar(select(StaffAccount.id).limit(1)) is not None:
        raise HTTPException(409, "Initial provisioning is permitted only before staff accounts exist.")
    return create_cloud_staff(db, username, password, "admin")


def enforce_origin(request, settings):
    if request.headers.getlist("origin") != [settings.app_public_base_url.rstrip("/")]:
        raise HTTPException(403, "A trusted HTTPS origin is required.")
    if request.headers.get("sec-fetch-site", "same-origin") not in {"same-origin", "none"}:
        raise HTTPException(403, "Cross-site request rejected.")


def rate_limit(db: Session, settings, *buckets: tuple[str, int]):
    """Atomic persistent fixed-window tallies; failed requests consume quota.

    Separate short transaction intentionally survives request rollback.
    Only keyed digests and counters are stored; no usernames/IPs/codes.
    """
    secret = settings.cloud_rate_limit_secret.get_secret_value().encode()
    denied = False
    engine = db.get_bind()
    if engine.dialect.name != "postgresql":
        raise HTTPException(503, "Cloud rate limiting unavailable.")
    # Never borrow a second connection from the request pool while holding
    # locks in that pool. A dedicated bounded pool prevents pool starvation.
    with _rate_lock:
        if engine not in _rate_engines:
            from app.db_engine import build_engine
            _rate_engines[engine] = build_engine(engine.url.render_as_string(hide_password=False))
        rate_engine = _rate_engines[engine]
    with rate_engine.begin() as connection:
        window = int(connection.scalar(text("SELECT floor(extract(epoch FROM clock_timestamp()) / 60)")))
        # Sort keys to hold conflicting row locks in a consistent order.
        keyed = sorted((hmac.new(secret, label.encode(), hashlib.sha256).hexdigest(), maximum)
                       for label, maximum in buckets)
        for key, maximum in keyed:
            statement = insert(CloudRateBucket).values(key=key, window_start=window, hits=1)
            statement = statement.on_conflict_do_update(
                index_elements=["key", "window_start"],
                set_={"hits": CloudRateBucket.hits + 1},
                where=CloudRateBucket.hits < maximum,
            ).returning(CloudRateBucket.hits)
            if connection.scalar(statement) is None:
                denied = True
        # Expire counters promptly, never store raw caller identities.
        connection.execute(delete(CloudRateBucket).where(CloudRateBucket.window_start < window - 10))
    if denied:
        raise HTTPException(429, "Request limit reached. Try again shortly.", headers={"Retry-After": "60"})


def cloud_staff(request, db: Session, settings) -> StaffAccount:
    cached = getattr(request.state, "cloud_staff", None)
    if cached is not None:
        return cached
    token = request.cookies.get(CLOUD_COOKIE, "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        raise HTTPException(401, "Staff sign-in required.")
    query = (select(StaffAccount).join(StaffSession, StaffSession.staff_id == StaffAccount.id)
                        .join(CloudStaffIdentity, CloudStaffIdentity.staff_id == StaffAccount.id)
                        .where(StaffSession.token_hash == hash_token(token), StaffSession.expires_at > utc_now(),
                               StaffAccount.active.is_(True)))
    if request.method not in SAFE_METHODS and not request.url.path.startswith("/api/staff/session"):
        query = query.with_for_update(read=True, of=StaffAccount)
    account = db.scalar(query)
    if account is None:
        raise HTTPException(401, "Staff sign-in required.")
    if request.method not in SAFE_METHODS:
        enforce_origin(request, settings)
        supplied = request.headers.getlist(CSRF_HEADER)
        if len(supplied) != 1 or not hmac.compare_digest(supplied[0], csrf_token(token)):
            raise HTTPException(403, "Invalid CSRF token.")
        rate_limit(db, settings, (f"staff-write:{account.id}", 120))
    elif request.url.path.startswith("/api/monitoring/"):
        rate_limit(db, settings, (f"staff-monitoring:{account.id}", 180))
    from app.services.lab_scope import WORKSPACE_HEADER
    if request.headers.get(WORKSPACE_HEADER) == "demo":
        if account.role != "admin":
            raise HTTPException(403, "Demo workspace requires an administrator.")
        db.info["demo_workspace"] = True
    db.info["cloud_staff"] = True
    if account.role != "admin":
        db.info["staff_lab_ids"] = tuple(db.scalars(select(StaffLab.lab_id).where(StaffLab.staff_id == account.id)))
    request.state.cloud_staff = account
    request.state.staff_role = account.role
    return account


def staff_actor(db: Session, staff: StaffAccount) -> User:
    actor = db.scalar(select(User).join(CloudStaffIdentity, CloudStaffIdentity.user_id == User.id)
                      .where(CloudStaffIdentity.staff_id == staff.id, User.is_demo.is_(False),
                             User.is_active.is_(True), User.role == staff.role))
    if not actor:
        raise HTTPException(403, "Staff maintenance identity is not provisioned.")
    return actor


def issue_session(db: Session, staff: StaffAccount, settings, response) -> dict:
    token = secrets.token_urlsafe(32)
    expiry = utc_now() + timedelta(seconds=settings.cloud_session_seconds)
    db.add(StaffSession(token_hash=hash_token(token), staff_id=staff.id, expires_at=expiry))
    db.flush()
    response.set_cookie(CLOUD_COOKIE, token, max_age=settings.cloud_session_seconds,
                        httponly=True, secure=True, samesite="strict", path="/")
    return {"csrf_token": csrf_token(token), "consent_session_id": __import__("hashlib").sha256(b"labnexus-groq-consent\0" + token.encode()).hexdigest(), "session_expires_at": expiry.isoformat(), "runtime_mode": "cloud"}


def session_metadata(request, db):
    token = request.cookies.get(CLOUD_COOKIE, "")
    row = db.get(StaffSession, hash_token(token))
    if not row or row.expires_at <= utc_now():
        raise HTTPException(401, "Staff sign-in required.")
    return {"csrf_token": csrf_token(token), "consent_session_id": __import__("hashlib").sha256(b"labnexus-groq-consent\0" + token.encode()).hexdigest(), "session_expires_at": row.expires_at.isoformat(), "runtime_mode": "cloud"}


def revoke_cookie(response):
    response.delete_cookie(CLOUD_COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def student_lab(request, db: Session, settings) -> int:
    if not settings.cloud_student_enabled:
        raise HTTPException(403, "Anonymous complaint access is disabled.")
    if request.cookies.get(CLOUD_COOKIE):
        raise HTTPException(403, "Sign out of staff access to submit an anonymous complaint.")
    # Count invalid and valid access before doing any lookups.
    rate_limit(db, settings, ("student-access", 180))
    values = request.headers.getlist(STUDENT_HEADER)
    if len(values) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]{43}", values[0]):
        raise HTTPException(401, "A valid laboratory access code is required.")
    grant = db.scalar(select(CloudStudentGrant).join(Laboratory, Laboratory.id == CloudStudentGrant.lab_id)
                      .where(CloudStudentGrant.token_hash == hash_token(values[0]),
                             CloudStudentGrant.expires_at > utc_now(), Laboratory.is_demo.is_(False)))
    if grant is None:
        raise HTTPException(401, "A valid laboratory access code is required.")
    rate_limit(db, settings, (f"student-grant:{grant.lab_id}", 90))
    return grant.lab_id
