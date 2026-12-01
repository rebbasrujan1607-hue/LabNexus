"""Authenticated ingestion and separately protected live monitoring pilot APIs."""

from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models import AgentCredential, Computer, Diagnostic
from app.models.constants import DIAGNOSTIC_CHECK_NAMES
from app.models.base import utc_now
from app.schemas.monitoring import DiagnosticBatchRequest, HeartbeatRequest, MonitoringSessionCreate, MonitoringSessionStatus, MonitoringStatusResponse, RegisteredMonitoringDirectory
from app.services.monitoring import MONITORING_SESSION_COOKIE, authenticate_agent, authorize_monitoring_request, check_same_origin_request, classify_computer, create_monitoring_operator_session, latest_diagnostics, registered_monitoring_computers, require_local_device_directory, require_monitoring_session_access, resource_metric_data, validate_monitoring_operator_session

router = APIRouter(tags=["monitoring pilot"])


def _private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie"


@router.post("/api/monitoring/session", response_model=MonitoringSessionStatus, summary="Authenticate a local monitoring operator")
def create_monitoring_session(payload: MonitoringSessionCreate, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    require_local_device_directory(request, settings)
    check_same_origin_request(request, settings)
    raw_session_id, session = create_monitoring_operator_session(db, request, settings, payload.operator_token.get_secret_value())
    response.set_cookie(
        key=MONITORING_SESSION_COOKIE,
        value=raw_session_id,
        max_age=settings.monitoring_session_ttl_seconds,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/api/monitoring",
    )
    _private_response(response)
    return {"authenticated": True, "expires_at": session.expires_at}


@router.get("/api/monitoring/session", response_model=MonitoringSessionStatus, summary="Check the local monitoring session")
def get_monitoring_session(request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    require_local_device_directory(request, settings)
    if not settings.monitoring_operator_token:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Configure MONITORING_OPERATOR_TOKEN to enable monitoring access."})
    raw_session_id = request.cookies.get(MONITORING_SESSION_COOKIE)
    session = validate_monitoring_operator_session(db, raw_session_id, settings)
    if raw_session_id and session is None:
        response.delete_cookie(key=MONITORING_SESSION_COOKIE, path="/api/monitoring", httponly=True, secure=request.url.scheme == "https", samesite="strict")
    _private_response(response)
    return {"authenticated": session is not None, "expires_at": session.expires_at if session else None}


@router.delete("/api/monitoring/session", response_model=MonitoringSessionStatus, summary="Revoke the current local monitoring session")
def delete_monitoring_session(request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    require_local_device_directory(request, settings)
    check_same_origin_request(request, settings)
    raw_session_id = request.cookies.get(MONITORING_SESSION_COOKIE)
    if raw_session_id:
        session = validate_monitoring_operator_session(db, raw_session_id, settings)
        if session is not None:
            session.revoked_at = utc_now()
    response.delete_cookie(key=MONITORING_SESSION_COOKIE, path="/api/monitoring", httponly=True, secure=request.url.scheme == "https", samesite="strict")
    _private_response(response)
    return {"authenticated": False, "expires_at": None}


@router.get("/api/monitoring/devices", response_model=RegisteredMonitoringDirectory, summary="List locally registered monitoring devices")
def registered_devices(request: Request, db: Session = Depends(get_db)):
    """Expose a minimal real-device directory on the local installation, without diagnostic data."""
    settings = get_settings()
    require_local_device_directory(request, settings)
    now = utc_now()
    timeout = timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds)
    items = []
    for computer in registered_monitoring_computers(db):
        connected = computer.last_seen_at is not None and now - computer.last_seen_at <= timeout
        items.append({
            "computer_id": computer.id,
            "pc_code": computer.pc_code,
            "lab_name": computer.lab.name,
            "operating_system": computer.operating_system,
            "connection_status": "online" if connected else "offline",
            "awaiting_first_connection": computer.last_seen_at is None,
        })
    return {"items": items, "total": len(items), "generated_at": now}


@router.post("/api/agent/heartbeat", summary="Record an authenticated computer heartbeat")
def heartbeat(
    payload: HeartbeatRequest,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
):
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    credential = authenticate_agent(db, token)
    now = utc_now()
    computer = credential.computer
    computer.last_seen_at = now
    if payload.operating_system:
        computer.operating_system = payload.operating_system
    if payload.hostname:
        computer.hostname = payload.hostname
    credential.last_used_at = now
    computer.status = classify_computer(computer, latest_diagnostics(db, computer.id, max_age_seconds=get_settings().monitoring_diagnostic_stale_seconds), get_settings(), now=now)
    return {"computer_id": computer.id, "pc_code": computer.pc_code, "received_at": now}


@router.post("/api/agent/diagnostics", summary="Ingest an authenticated batch of append-only diagnostic observations")
def ingest_diagnostics(
    payload: DiagnosticBatchRequest,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
):
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    credential = authenticate_agent(db, token)
    now = utc_now()
    cutoff = now - timedelta(days=1)
    for item in payload.diagnostics:
        if item.check_name not in DIAGNOSTIC_CHECK_NAMES:
            raise HTTPException(status_code=422, detail={"code": "unsupported_check", "message": "The diagnostic batch contains an unsupported check name."})
        checked = item.checked_at
        if checked.tzinfo is None or checked > now + timedelta(minutes=5) or checked < cutoff:
            raise HTTPException(status_code=422, detail={"code": "invalid_check_time", "message": "Diagnostic timestamps must be timezone-aware and within the previous 24 hours."})
        db.add(Diagnostic(
            computer_id=credential.computer_id,
            check_name=item.check_name,
            check_category=item.check_category,
            result=item.result,
            measured_value=item.measured_value,
            metric_data=item.metric_data.model_dump(exclude_none=True) if item.metric_data else None,
            details=item.details,
            data_source="agent",
            is_demo=False,
            checked_at=checked,
            received_at=now,
        ))
    credential.last_used_at = now
    credential.computer.last_seen_at = now
    db.flush()
    current = latest_diagnostics(db, credential.computer_id, max_age_seconds=get_settings().monitoring_diagnostic_stale_seconds)
    credential.computer.status = classify_computer(credential.computer, current, get_settings(), now=now)
    return {"accepted": len(payload.diagnostics), "computer_id": credential.computer_id, "received_at": now, "status": credential.computer.status}


@router.get("/api/monitoring/status", response_model=MonitoringStatusResponse, summary="Get live agent data for the local monitoring pilot")
def monitoring_status(
    request: Request,
    response: Response,
    authorization: Annotated[str | None, Header()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    computer_id: Annotated[int | None, Query(gt=0)] = None,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    authorize_monitoring_request(db, request, settings, token)
    _private_response(response)
    if request.url.hostname not in {"localhost", "127.0.0.1", "::1", "testserver"}:
        raise HTTPException(status_code=403, detail={"code": "monitoring_pilot_local_only", "message": "The monitoring pilot view is available only from a local browser."})
    scope = select(Computer).join(AgentCredential).where(
        Computer.is_demo.is_(False), AgentCredential.is_active.is_(True)
    )
    if computer_id is not None:
        scope = scope.where(Computer.id == computer_id)
    total = db.scalar(select(func.count()).select_from(scope.subquery())) or 0
    if computer_id is not None and total == 0:
        raise HTTPException(status_code=404, detail={
            "code": "monitoring_device_not_found",
            "message": "The selected computer is not a registered active monitoring device.",
        })
    computers = db.scalars(
        scope.options(joinedload(Computer.lab)).order_by(Computer.pc_code, Computer.id).limit(limit)
    ).unique().all()
    output = []
    for computer in computers:
        historical = latest_diagnostics(db, computer.id, max_age_seconds=None)
        current = latest_diagnostics(db, computer.id, max_age_seconds=settings.monitoring_diagnostic_stale_seconds)
        status = classify_computer(computer, current, settings)
        now = utc_now()
        heartbeat_age = now - computer.last_seen_at if computer.last_seen_at else None
        connection_status = (
            "offline" if heartbeat_age is None else
            "offline" if heartbeat_age > timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds) else
            "connected"
        )
        output.append({
            "computer_id": computer.id,
            "pc_code": computer.pc_code,
            "lab_name": computer.lab.name,
            "operating_system": computer.operating_system,
            "status": status,
            "connection_status": connection_status,
            "last_seen_at": computer.last_seen_at,
            "latest_diagnostic_at": max((d.received_at for d in historical), default=None),
            "diagnostics": [{
                "id": row.id, "check_name": row.check_name, "check_category": row.check_category,
                "result": row.result, "measured_value": row.measured_value, "details": row.details,
                "metric_data": resource_metric_data(row.check_name, row.measured_value, row.details, row.metric_data),
                "checked_at": row.checked_at, "received_at": row.received_at, "data_source": row.data_source,
                "is_stale": utc_now() - row.checked_at > timedelta(seconds=settings.monitoring_diagnostic_stale_seconds),
            } for row in historical],
        })
    return {"items": output, "total": total, "generated_at": utc_now()}
