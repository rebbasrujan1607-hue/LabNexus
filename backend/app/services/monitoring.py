"""Authentication and deterministic live pilot status rules."""

from datetime import timedelta
from collections import defaultdict, deque
import hashlib
import hmac
from ipaddress import AddressValueError, ip_address
import re
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload

from app.config import Settings, get_settings
from app.models import AgentCredential, AgentEnrollment, Computer, Diagnostic, DiagnosticState, Laboratory, MonitoringOperatorSession
from app.models.base import utc_now

MONITORING_SESSION_COOKIE = "labnexus_monitoring_session"
_AUTH_FAILURE_WINDOW_SECONDS = 300
_AUTH_FAILURE_LIMIT = 5
_auth_failures: dict[str, deque[float]] = defaultdict(deque)
_auth_failures_lock = Lock()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def lock_cloud_computer(db, computer_id):
    """Serialize cloud credential lifecycle and ingestion on the stable device row."""
    return db.scalar(select(Computer).options(joinedload(Computer.lab, innerjoin=True)).where(
                         Computer.id == computer_id, Computer.is_demo.is_(False))
                     .with_for_update(of=Computer).execution_options(populate_existing=True))


def authenticate_agent(db: Session, token: str | None) -> AgentCredential:
    settings = get_settings()
    cloud = settings.is_cloud_runtime and settings.cloud_agent_enabled
    if not settings.is_local_runtime and not cloud:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Real-device monitoring ingestion is disabled."})
    mode = "cloud" if cloud else "local"
    def unauthorized():
        if cloud:
            from app.services.cloud_access import rate_limit
            rate_limit(db, settings, ("cloud-agent-invalid", 120))
        raise HTTPException(status_code=401, detail={"code": "agent_unauthorized", "message": "A valid monitoring agent credential is required."})
    if not token or len(token) > 512 or (cloud and not re.fullmatch(r"[A-Za-z0-9_-]{43}", token)):
        unauthorized()
    digest = token_digest(token)
    query = select(AgentCredential).where(AgentCredential.token_hash == digest, AgentCredential.runtime_mode == mode)
    credential = db.scalar(query)
    if credential is None:
        unauthorized()
    if cloud:
        # Re-check credential after acquiring the computer lock: rotation or
        # retirement may have committed while this request was waiting.
        computer = lock_cloud_computer(db, credential.computer_id)
        credential = db.scalar(query.execution_options(populate_existing=True))
        if computer is None or credential is None:
            unauthorized()
    if (not credential.is_active or credential.computer.is_demo
            or credential.computer.lab.is_demo or credential.computer.deleted_at is not None
            or not credential.computer.monitoring_enabled):
        unauthorized()
    if cloud:
        from app.services.cloud_access import rate_limit
        rate_limit(db, settings, (f"cloud-agent-device:{credential.computer_id}", 120))
    return credential


def require_operator(settings: Settings, token: str | None) -> None:
    if not settings.is_local_runtime:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Real-device monitoring is disabled in hosted preview environments."})
    configured = settings.monitoring_operator_token
    if not configured:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Configure MONITORING_OPERATOR_TOKEN to enable the local monitoring pilot view."})
    if not token or not hmac.compare_digest(token, configured):
        raise HTTPException(status_code=401, detail={"code": "monitoring_unauthorized", "message": "A valid monitoring operator credential is required."})


def operator_credential_version(token: str) -> str:
    """Fingerprint the configured operator credential without persisting the credential itself."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def check_same_origin_request(request, settings: Settings) -> None:
    """Require a browser same-origin request for cookie-authentication mutations."""
    origin = request.headers.get("origin")
    if not origin:
        raise HTTPException(status_code=403, detail={"code": "monitoring_csrf_rejected", "message": "A same-origin browser request is required."})
    parsed = urlsplit(origin)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise HTTPException(status_code=403, detail={"code": "monitoring_csrf_rejected", "message": "A same-origin browser request is required."})
    normalized_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
    request_origin = f"{request.url.scheme}://{request.url.netloc}".lower()
    allowed = {request_origin, *(value.rstrip("/").lower() for value in settings.allowed_origins)}
    if normalized_origin not in allowed or request.headers.get("sec-fetch-site", "same-origin").lower() not in {"same-origin", "none"}:
        raise HTTPException(status_code=403, detail={"code": "monitoring_csrf_rejected", "message": "A same-origin browser request is required."})


def _rate_limit_auth_failure(request) -> None:
    client = request.client.host if request.client else "unknown"
    now = monotonic()
    with _auth_failures_lock:
        failures = _auth_failures[client]
        while failures and now - failures[0] >= _AUTH_FAILURE_WINDOW_SECONDS:
            failures.popleft()
        if len(failures) >= _AUTH_FAILURE_LIMIT:
            raise HTTPException(status_code=429, detail={"code": "monitoring_auth_rate_limited", "message": "Too many invalid monitoring authentication attempts. Wait before trying again."}, headers={"Retry-After": str(_AUTH_FAILURE_WINDOW_SECONDS)})
        failures.append(now)


def _clear_auth_failures(request) -> None:
    client = request.client.host if request.client else "unknown"
    with _auth_failures_lock:
        _auth_failures.pop(client, None)


def create_monitoring_operator_session(db: Session, request, settings: Settings, operator_token: str) -> tuple[str, MonitoringOperatorSession]:
    """Verify the configured operator secret and persist only a hash of a random session id."""
    try:
        require_operator(settings, operator_token)
    except HTTPException as error:
        if error.status_code == 401:
            _rate_limit_auth_failure(request)
        raise
    _clear_auth_failures(request)
    now = utc_now()
    raw_session_id = secrets.token_urlsafe(32)
    session = MonitoringOperatorSession(
        session_id_hash=hashlib.sha256(raw_session_id.encode("utf-8")).hexdigest(),
        credential_version=operator_credential_version(settings.monitoring_operator_token or ""),
        created_at=now,
        expires_at=now + timedelta(seconds=settings.monitoring_session_ttl_seconds),
        last_activity_at=now,
    )
    db.add(session)
    db.flush()
    return raw_session_id, session


def validate_monitoring_operator_session(db: Session, raw_session_id: str | None, settings: Settings, *, touch: bool = False, mark_revoked: bool = True) -> MonitoringOperatorSession | None:
    if not settings.is_local_runtime or not settings.monitoring_operator_token or not raw_session_id:
        return None
    digest = hashlib.sha256(raw_session_id.encode("utf-8")).hexdigest()
    session = db.scalar(select(MonitoringOperatorSession).where(MonitoringOperatorSession.session_id_hash == digest))
    if session is None:
        return None
    now = utc_now()
    if session.revoked_at is not None or session.expires_at <= now or not hmac.compare_digest(session.credential_version, operator_credential_version(settings.monitoring_operator_token)):
        if mark_revoked and session.revoked_at is None:
            session.revoked_at = now
        return None
    if touch:
        session.last_activity_at = now
    return session


def require_monitoring_session_access(db: Session, request, settings: Settings) -> MonitoringOperatorSession:
    if not settings.is_local_runtime:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Real-device monitoring is disabled in hosted preview environments."})
    raw_session_id = request.cookies.get(MONITORING_SESSION_COOKIE)
    if not raw_session_id:
        raise HTTPException(status_code=401, detail={"code": "monitoring_unauthorized", "message": "A valid monitoring operator session is required."})
    session = validate_monitoring_operator_session(db, raw_session_id, settings, touch=True)
    if session is None:
        raise HTTPException(status_code=401, detail={"code": "monitoring_unauthorized", "message": "The monitoring session is invalid or expired. Authenticate again."})
    return session


def authorize_monitoring_request(db: Session, request, settings: Settings, legacy_bearer_token: str | None) -> None:
    """Accept a valid persistent browser session, or retain legacy bearer access for local integrations."""
    if settings.is_cloud_runtime:
        from app.services.cloud_access import cloud_staff
        cloud_staff(request, db, settings)
        if legacy_bearer_token:
            raise HTTPException(403, "Shared monitoring credentials are not accepted in Cloud Mode.")
        return
    if request.cookies.get(MONITORING_SESSION_COOKIE):
        require_monitoring_session_access(db, request, settings)
        return
    require_operator(settings, legacy_bearer_token)


def require_local_device_directory(request, settings: Settings) -> None:
    """Keep the identity-only registry on the local app boundary, separate from operator auth.

    Docker Compose binds the frontend proxy to host loopback and does not publish
    the backend port. The host check is paired with the actual proxy peer address;
    it is not treated as authentication for any internet-facing deployment.
    """
    if settings.is_cloud_runtime:
        return  # Cloud routes require the staff dependency, never a local operator token.
    if not settings.is_local_runtime:
        raise HTTPException(status_code=503, detail={
            "code": "monitoring_directory_disabled",
            "message": "The registered-device directory is available only in the local monitoring installation.",
        })
    allowed_hosts = {"localhost", "127.0.0.1", "::1", "testserver"}
    if settings.monitoring_lan_enabled and settings.monitoring_lan_address:
        allowed_hosts.add(settings.monitoring_lan_address)
    if settings.monitoring_lan_enabled and settings.monitoring_lan_server_hostname:
        allowed_hosts.add(settings.monitoring_lan_server_hostname.lower().rstrip("."))
    if request.url.hostname not in allowed_hosts:
        raise HTTPException(status_code=403, detail={
            "code": "monitoring_directory_local_only",
            "message": "The registered-device directory is available only through the local LabNexus application.",
        })

    peer = request.client.host if request.client else ""
    try:
        peer_address = ip_address(peer)
    except (AddressValueError, ValueError):
        peer_address = None
    if peer_address and peer_address.is_loopback:
        return
    try:
        selected_interface = ip_address(settings.monitoring_lan_address) if settings.monitoring_lan_enabled and settings.monitoring_lan_address else None
    except (AddressValueError, ValueError):
        selected_interface = None
    if peer_address and selected_interface and peer_address == selected_interface:
        return

    # In Compose the request peer is the private frontend proxy container. Nginx
    # overwrites X-Real-IP with its socket peer; accepting only a private forwarded
    # client here complements the host-loopback port binding and keeps arbitrary
    # public proxy clients out. Production/staging environments are disabled above.
    forwarded = request.headers.get("x-real-ip", "")
    try:
        forwarded_address = ip_address(forwarded)
    except (AddressValueError, ValueError):
        forwarded_address = None
    # Only the existing local reverse proxy path may assert loopback when the
    # backend is not exposed on a selected LAN interface. In LAN mode an
    # arbitrary peer can supply X-Real-IP, so only socket-level loopback or the
    # configured central interface is trusted above.
    trusted_forwarded_client = bool(
        not settings.monitoring_lan_enabled and peer_address and peer_address.is_private
        and forwarded_address and (forwarded_address.is_private or forwarded_address.is_loopback)
    )
    if not trusted_forwarded_client:
        raise HTTPException(status_code=403, detail={
            "code": "monitoring_directory_local_only",
            "message": "The registered-device directory is available only through the local LabNexus application.",
        })


def require_agent_transport(request, settings: Settings) -> None:
    """Permit loopback agent calls or verified HTTPS via the configured LAN listener."""
    peer = request.client.host if request.client else ""
    try:
        peer_address = ip_address(peer)
    except (AddressValueError, ValueError):
        peer_address = None
    if settings.is_cloud_runtime:
        if (not settings.cloud_agent_enabled or not getattr(request.state, "cloud_transport_verified", False)
                or request.scope["scheme"] != "https" or request.headers.get("host", "").lower() != urlsplit(settings.app_public_base_url).netloc.lower()):
            raise HTTPException(403, "Cloud agent transport is not trusted.")
        return
    if peer_address and peer_address.is_loopback:
        return
    try:
        selected_interface = ip_address(settings.monitoring_lan_address) if settings.monitoring_lan_enabled and settings.monitoring_lan_address else None
    except (AddressValueError, ValueError):
        selected_interface = None
    if peer_address and selected_interface and peer_address == selected_interface:
        return
    if not settings.monitoring_lan_enabled or request.url.scheme != "https":
        raise HTTPException(status_code=403, detail={"code": "agent_transport_denied", "message": "Remote monitoring agents require explicitly enabled LAN monitoring and verified HTTPS."})


def registered_monitoring_computers(db: Session, computer_id=None) -> list[Computer]:
    """Return provisioned non-demo devices, including pending enrollment and revoked credentials."""
    has_credential = select(AgentCredential.id).where(AgentCredential.computer_id == Computer.id).exists()
    has_enrollment = select(AgentEnrollment.id).where(AgentEnrollment.computer_id == Computer.id).exists()
    query = (select(Computer)
        .join(Laboratory, Laboratory.id == Computer.lab_id)
        .where(Computer.is_demo.is_(False), Computer.deleted_at.is_(None), Laboratory.is_demo.is_(False), or_(has_credential, has_enrollment))
        .options(joinedload(Computer.lab))
        .order_by(Computer.pc_code, Laboratory.name, Computer.id))
    if computer_id is not None:
        query = query.where(Computer.id == computer_id)
    return list(db.scalars(query).unique().all())


def device_credential_status(db: Session, computer: Computer, now=None) -> str:
    now = now or utc_now()
    if computer.deleted_at is not None:
        return "deleted"
    if not computer.monitoring_enabled:
        return "deactivated"
    credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    if credential is not None and (credential.is_active or not get_settings().is_cloud_runtime):
        return "active" if credential.is_active else "revoked"
    enrollment = db.scalar(
        select(AgentEnrollment).where(
            AgentEnrollment.computer_id == computer.id,
        ).order_by(AgentEnrollment.created_at.desc())
    )
    if enrollment is None or enrollment.consumed_at is not None or enrollment.revoked_at is not None:
        return "revoked"
    return "awaiting_enrollment" if enrollment.expires_at > now else "enrollment_expired"


def latest_cloud_diagnostics(db, computer_ids, *, max_age_seconds=None):
    """Read one current-state row per check without scanning diagnostic history."""
    if not computer_ids:
        return {}
    query = select(DiagnosticState).where(DiagnosticState.computer_id.in_(computer_ids),
        DiagnosticState.is_demo.is_(False), DiagnosticState.data_source == "agent")
    if max_age_seconds is not None:
        query = query.where(DiagnosticState.last_observed_at >= utc_now() - timedelta(seconds=max_age_seconds))
    query = query.order_by(DiagnosticState.computer_id, DiagnosticState.check_name)
    grouped = defaultdict(list)
    for row in db.scalars(query):
        grouped[row.computer_id].append(row)
    return grouped


def cloud_directory_credentials(db, computers, now):
    """Bulk credential state for a list already scoped by the staff session."""
    ids = [computer.id for computer in computers]
    if not ids:
        return {}
    credentials = {row.computer_id: row for row in db.scalars(
        select(AgentCredential).where(AgentCredential.computer_id.in_(ids)))}
    grants = {row.computer_id: row for row in db.scalars(select(AgentEnrollment)
        .where(AgentEnrollment.computer_id.in_(ids)).distinct(AgentEnrollment.computer_id)
        .order_by(AgentEnrollment.computer_id, AgentEnrollment.created_at.desc(), AgentEnrollment.id.desc()))}
    states = {}
    for computer in computers:
        credential, grant = credentials.get(computer.id), grants.get(computer.id)
        states[computer.id] = (
            "deactivated" if not computer.monitoring_enabled else
            "active" if credential and credential.is_active else
            "revoked" if not grant or grant.consumed_at is not None or grant.revoked_at is not None else
            "awaiting_enrollment" if grant.expires_at > now else "enrollment_expired")
    return states


def latest_diagnostics(db: Session, computer_id: int, *, max_age_seconds: int | None) -> list[Diagnostic]:
    if get_settings().is_cloud_runtime and db.get_bind().dialect.name == "postgresql":
        rows = latest_cloud_diagnostics(db, [computer_id], max_age_seconds=max_age_seconds).get(computer_id, [])
        return sorted(rows, key=lambda row: (row.checked_at, row.id), reverse=True)
    query = select(Diagnostic).where(
        Diagnostic.computer_id == computer_id, Diagnostic.is_demo.is_(False), Diagnostic.data_source == "agent"
    )
    if max_age_seconds is not None:
        cutoff = utc_now() - timedelta(seconds=max_age_seconds)
        query = query.where(Diagnostic.checked_at >= cutoff)
    rows = db.scalars(
        query
        .order_by(Diagnostic.checked_at.desc(), Diagnostic.id.desc())
    ).all()
    latest: dict[str, Diagnostic] = {}
    for row in rows:
        latest.setdefault(row.check_name, row)
    return list(latest.values())


def resource_metric_data(check_name: str, measured_value: float | None, details: str | None, stored: dict | None) -> dict | None:
    """Return structured resource fields, including a compatibility parse for pre-metadata agent records."""
    if stored:
        return stored
    if check_name not in {"cpu_usage", "ram_usage", "disk_space"}:
        return None
    data: dict = {}
    if measured_value is not None:
        data["utilization_percent"] = measured_value
    text = details or ""
    if check_name == "ram_usage":
        total = re.search(r"\bTotal\s+(\d+)\s+bytes\b", text, re.IGNORECASE)
        available = re.search(r"\bavailable\s+(\d+)\s+bytes\b", text, re.IGNORECASE)
        if total:
            data["total_bytes"] = int(total.group(1))
        if available:
            data["available_bytes"] = int(available.group(1))
    elif check_name == "disk_space":
        legacy = re.search(r"Root volume:\s*(\d+)\s+bytes\s+available\s+of\s+(\d+)\s+bytes", text, re.IGNORECASE)
        if legacy:
            free_bytes, total_bytes = map(int, legacy.groups())
            data.update({
                "scope": "root_volume",
                "total_bytes": total_bytes,
                "free_bytes": free_bytes,
                "used_bytes": max(0, total_bytes - free_bytes),
            })
    return data or None


def _diagnostic_value(item, key):
    return item.get(key) if isinstance(item, dict) else getattr(item, key)


def classify_computer(computer: Computer, diagnostics: list[Diagnostic], settings: Settings, *, now=None) -> str:
    now = now or utc_now()
    if computer.last_seen_at is None:
        return "unchecked"
    if now - computer.last_seen_at > timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds):
        return "offline"
    latest = {_diagnostic_value(item, "check_name"): item for item in diagnostics}
    required = {"cpu_usage", "ram_usage", "disk_space", "network_connected"}
    if not required.issubset(latest):
        return "unchecked"
    if any(_diagnostic_value(latest[name], "result") in {"unknown", "unsupported"} for name in required):
        return "unchecked"
    if _diagnostic_value(latest["network_connected"], "result") == "failed":
        return "critical"
    if any(_diagnostic_value(item, "result") in {"failed", "warning"} for item in diagnostics):
        return "attention"
    return "healthy" if all(_diagnostic_value(latest[name], "result") == "passed" for name in required) else "attention"
