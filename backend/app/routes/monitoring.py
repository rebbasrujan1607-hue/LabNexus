"""Authenticated ingestion and separately protected live monitoring pilot APIs."""

from datetime import timedelta
from typing import Annotated
from hashlib import sha256
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, joinedload
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import get_db
from app.models import AgentCredential, AgentEnrollment, AgentMonitoringCapability, Computer, Diagnostic, Laboratory
from app.models.constants import DIAGNOSTIC_CHECK_NAMES
from app.models.base import utc_now
from app.models import ComputerIcon, MonitoringIcon
from app.schemas.monitoring import IconCheckRequest, IconUploadRequest
from app.services.monitoring_icons import owned_hashes, save_icons
from pydantic import ValidationError
from app.schemas.monitoring import AgentEnrollmentRequest, DiagnosticBatchRequest, DeviceDeletionRequest, DeviceRevocationRequest, EligibleMonitoringComputerPage, HeartbeatRequest, MonitoringDeviceProvisionRequest, MonitoringDeviceUpdateRequest, MonitoringOperatorLabPage, MonitoringSessionCreate, MonitoringSessionStatus, MonitoringStatusResponse, RegisteredMonitoringDirectory
from app.services.agent_setup import build_agent_setup_package
from app.services.monitoring_telemetry import store_telemetry, telemetry_view
from app.services.monitoring import MONITORING_SESSION_COOKIE, authenticate_agent, authorize_monitoring_request, check_same_origin_request, classify_computer, create_monitoring_operator_session, device_credential_status, latest_diagnostics, registered_monitoring_computers, require_agent_transport, require_local_device_directory, require_monitoring_session_access, resource_metric_data, validate_monitoring_operator_session

router = APIRouter(tags=["monitoring pilot"])


def _agent_server_url(settings) -> str:
    # Existing manually configured installations may not yet have a DNS SAN;
    # newly approved profiles always configure the stable local hostname.
    host = settings.monitoring_lan_server_hostname or settings.monitoring_lan_address
    return f"https://{host}:8000"


def _private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie"


def _require_operator(request: Request, db: Session, settings, *, mutation: bool = False) -> None:
    require_local_device_directory(request, settings)
    if settings.is_cloud_runtime:
        from app.services.cloud_access import cloud_staff
        staff = cloud_staff(request, db, settings)
        if mutation and staff.role not in {"admin", "lab_assistant"}:
            raise HTTPException(403, "Device management is not permitted.")
        return
    require_monitoring_session_access(db, request, settings)
    if mutation:
        check_same_origin_request(request, settings)


def _new_setup_archive(db: Session, computer: Computer, check_interval_seconds: int, settings) -> bytes:
    if not settings.monitoring_lan_enabled or not settings.monitoring_lan_address:
        raise HTTPException(status_code=409, detail={
            "code": "secure_lan_not_configured",
            "message": "Enable secure LAN monitoring with ./configure-labnexus-lan.sh before downloading an agent setup package.",
        })
    if computer.is_demo or computer.lab.is_demo:
        raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "A real registered monitoring device was not found."})
    credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    if credential is not None and credential.is_active:
        raise HTTPException(status_code=409, detail={
            "code": "agent_credential_active",
            "message": "This device already has an active agent credential. Revoke it explicitly before reprovisioning.",
        })
    now = utc_now()
    db.execute(update(AgentEnrollment).where(
        AgentEnrollment.computer_id == computer.id,
        AgentEnrollment.consumed_at.is_(None), AgentEnrollment.revoked_at.is_(None),
    ).values(revoked_at=now))
    raw_token = secrets.token_urlsafe(32)
    enrollment = AgentEnrollment(
        computer_id=computer.id,
        token_hash=sha256(raw_token.encode("utf-8")).hexdigest(),
        check_interval_seconds=check_interval_seconds,
        created_at=now,
        expires_at=now + timedelta(minutes=30),
    )
    db.add(enrollment)
    db.flush()
    display_name = computer.display_name or computer.pc_code
    return build_agent_setup_package(
        pc_code=computer.pc_code,
        display_name=display_name,
        operating_system=computer.operating_system or "Unknown",
        enrollment_token=raw_token,
        server_url=_agent_server_url(settings),
        ca_certificate_path=settings.monitoring_lan_ca_certificate_path,
        check_interval_seconds=check_interval_seconds,
    )


def _setup_download(computer: Computer, content: bytes, response_code: int = 200, server_url: str | None = None) -> Response:
    response = Response(content=content, status_code=response_code, media_type="application/zip")
    code = "".join(character for character in computer.pc_code if character.isalnum() or character in "._-")
    response.headers["Content-Disposition"] = f'attachment; filename="labnexus-agent-{code}.zip"'
    response.headers["X-LabNexus-Computer-Id"] = str(computer.id)
    if server_url:
        response.headers["X-LabNexus-Server-URL"] = server_url
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie"
    return response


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
    if settings.is_cloud_runtime:
        from app.services.cloud_access import cloud_staff, session_metadata
        cloud_staff(request, db, settings)
        return {"authenticated": True, "expires_at": session_metadata(request, db)["session_expires_at"]}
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
def registered_devices(request: Request, response: Response, db: Session = Depends(get_db)):
    """Expose a minimal real-device directory on the local installation, without diagnostic data."""
    settings = get_settings()
    require_local_device_directory(request, settings)
    authorization = request.headers.get("authorization", "")
    bearer = authorization[7:] if authorization.startswith("Bearer ") else None
    if bearer:
        authorize_monitoring_request(db, request, settings, bearer)
    # Browser requests have already passed the staff access dependency.
    _private_response(response)
    now = utc_now()
    timeout = timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds)
    items = []
    for computer in registered_monitoring_computers(db):
        connected = computer.monitoring_enabled and computer.last_seen_at is not None and now - computer.last_seen_at <= timeout
        history = latest_diagnostics(db, computer.id, max_age_seconds=None)
        diagnostic_data_state = (
            "unavailable" if not history else
            "stale" if any(now - row.checked_at > timedelta(seconds=settings.monitoring_diagnostic_stale_seconds) for row in history) else
            "current"
        )
        items.append({
            "computer_id": computer.id,
            "pc_code": computer.pc_code,
            "display_name": computer.display_name,
            "created_at": computer.created_at,
            "lab_name": computer.lab.name,
            "operating_system": computer.operating_system,
            "connection_status": "online" if connected else "offline",
            "awaiting_first_connection": computer.monitoring_enabled and computer.last_seen_at is None,
            "diagnostic_status": computer.status,
            "diagnostic_data_state": diagnostic_data_state,
            "last_seen_at": computer.last_seen_at,
            "credential_status": device_credential_status(db, computer, now),
            "monitoring_enabled": computer.monitoring_enabled,
        })
    return {"items": items, "total": len(items), "generated_at": now}


@router.get("/api/monitoring/labs", response_model=MonitoringOperatorLabPage, summary="List real laboratories for local device registration")
def monitoring_labs(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings)
    labs = db.scalars(select(Laboratory).where(Laboratory.is_demo.is_(False)).order_by(Laboratory.name, Laboratory.id)).all()
    return {"items": [{"id": lab.id, "lab_code": lab.lab_code, "name": lab.name, "location": lab.location} for lab in labs]}


@router.get("/api/monitoring/eligible-computers", response_model=EligibleMonitoringComputerPage, summary="List existing real computers eligible for agent provisioning")
def eligible_monitoring_computers(request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings)
    computers = db.scalars(select(Computer).join(Laboratory).where(
        Computer.is_demo.is_(False), Laboratory.is_demo.is_(False)
    ).options(joinedload(Computer.lab)).order_by(Computer.pc_code, Computer.id)).unique().all()
    items = []
    for computer in computers:
        credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
        if credential is not None and credential.is_active:
            continue
        items.append({
            "computer_id": computer.id, "pc_code": computer.pc_code,
            "display_name": computer.display_name, "lab_id": computer.lab_id,
            "lab_name": computer.lab.name, "operating_system": computer.operating_system,
            "credential_status": "deleted" if computer.deleted_at is not None else "deactivated" if not computer.monitoring_enabled else "revoked" if credential is not None else "available",
        })
    return {"items": items}


@router.post("/api/monitoring/devices", status_code=201, summary="Register a real computer and download its one-use agent setup package")
def provision_monitoring_device(payload: MonitoringDeviceProvisionRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings, mutation=True)
    if not settings.monitoring_lan_enabled:
        raise HTTPException(status_code=409, detail={"code": "secure_lan_not_configured", "message": "Enable secure LAN monitoring with ./configure-labnexus-lan.sh before registering a device for remote setup."})
    if payload.existing_computer_id is not None:
        computer = db.scalar(select(Computer).options(joinedload(Computer.lab)).where(
            Computer.id == payload.existing_computer_id, Computer.is_demo.is_(False)
        ))
        if computer is None or computer.lab.is_demo:
            raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "The selected real computer was not found."})
        existing_credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
        if existing_credential is not None and existing_credential.is_active:
            raise HTTPException(status_code=409, detail={"code": "agent_credential_active", "message": "This computer already has an active agent credential."})
        if existing_credential is not None and not payload.confirm_reprovision:
            raise HTTPException(status_code=409, detail={"code": "reprovision_confirmation_required", "message": "Reprovisioning replaces the revoked device credential. Confirm this action explicitly."})
        if not computer.monitoring_enabled and not payload.confirm_reprovision:
            raise HTTPException(status_code=409, detail={"code": "reactivation_confirmation_required", "message": "This computer was deactivated. Confirm to reactivate monitoring and issue a new setup package."})
        interval = payload.check_interval_seconds
    else:
        lab = db.scalar(select(Laboratory).where(Laboratory.id == payload.lab_id, Laboratory.is_demo.is_(False)))
        if lab is None:
            raise HTTPException(status_code=404, detail={"code": "laboratory_not_found", "message": "Select an existing real laboratory."})
        duplicate = db.scalar(select(Computer).where(
            Computer.lab_id == lab.id, Computer.pc_code == payload.pc_code, Computer.is_demo.is_(False)
        ))
        if duplicate is not None:
            raise HTTPException(status_code=409, detail={"code": "computer_code_conflict", "message": "That computer code is already registered in the selected laboratory."})
        computer = Computer(
            lab_id=lab.id, pc_code=payload.pc_code, display_name=payload.display_name,
            operating_system=payload.operating_system, description=payload.description,
            status="unchecked", is_demo=False,
        )
        db.add(computer)
        try:
            db.flush()
        except IntegrityError as error:
            db.rollback()
            raise HTTPException(status_code=409, detail={"code": "computer_code_conflict", "message": "That computer code could not be registered because it conflicts with an existing computer in this laboratory."}) from error
        interval = payload.check_interval_seconds
    try:
        archive = _new_setup_archive(db, computer, interval, settings)
        computer.deleted_at = None
        computer.monitoring_enabled = True
        db.commit()
    except Exception:
        db.rollback()
        raise
    return _setup_download(computer, archive, response_code=201, server_url=_agent_server_url(settings))


@router.post("/api/monitoring/devices/{computer_id}/setup", summary="Create a fresh one-use setup package for an eligible existing computer")
def download_monitoring_setup(computer_id: int, payload: DeviceRevocationRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings, mutation=True)
    computer = db.scalar(select(Computer).options(joinedload(Computer.lab)).where(
        Computer.id == computer_id, Computer.is_demo.is_(False)
    ))
    if computer is None or computer.lab.is_demo:
        raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "The selected real computer was not found."})
    credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    if credential is not None and credential.is_active:
        raise HTTPException(status_code=409, detail={"code": "agent_credential_active", "message": "Revoke the active agent credential before reprovisioning this device."})
    archive = _new_setup_archive(db, computer, 60, settings)
    computer.deleted_at = None
    computer.monitoring_enabled = True
    db.commit()
    return _setup_download(computer, archive, server_url=_agent_server_url(settings))


@router.post("/api/monitoring/devices/{computer_id}/revoke", summary="Revoke an agent credential while preserving device history")
def revoke_monitoring_device(computer_id: int, payload: DeviceRevocationRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings, mutation=True)
    computer = db.scalar(select(Computer).where(Computer.id == computer_id, Computer.is_demo.is_(False), Computer.deleted_at.is_(None)))
    if computer is None:
        raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "A real registered monitoring device was not found."})
    now = utc_now()
    credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    if credential is not None:
        credential.is_active = False
    db.execute(update(AgentEnrollment).where(
        AgentEnrollment.computer_id == computer.id,
        AgentEnrollment.consumed_at.is_(None), AgentEnrollment.revoked_at.is_(None),
    ).values(revoked_at=now))
    computer.status = "offline"
    computer.monitoring_enabled = False
    db.commit()
    return {"computer_id": computer.id, "credential_status": "deactivated", "revoked_at": now}


@router.delete("/api/monitoring/devices/{computer_id}", summary="Remove a real device from the active registry while preserving history")
def delete_monitoring_device(computer_id: int, payload: DeviceDeletionRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings, mutation=True)
    computer = db.scalar(select(Computer).join(Laboratory).where(
        Computer.id == computer_id,
        Computer.is_demo.is_(False),
        Computer.deleted_at.is_(None),
        Laboratory.is_demo.is_(False),
    ))
    if computer is None:
        raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "An active registered monitoring device was not found."})
    has_credential = db.scalar(select(AgentCredential.id).where(AgentCredential.computer_id == computer.id).limit(1))
    has_enrollment = db.scalar(select(AgentEnrollment.id).where(AgentEnrollment.computer_id == computer.id).limit(1))
    if has_credential is None and has_enrollment is None:
        raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "An active registered monitoring device was not found."})
    now = utc_now()
    db.execute(update(AgentCredential).where(AgentCredential.computer_id == computer.id).values(is_active=False))
    db.execute(update(AgentEnrollment).where(
        AgentEnrollment.computer_id == computer.id,
        AgentEnrollment.consumed_at.is_(None),
        AgentEnrollment.revoked_at.is_(None),
    ).values(revoked_at=now))
    computer.deleted_at = now
    computer.monitoring_enabled = False
    computer.status = "offline"
    db.commit()
    _private_response(response)
    return {"computer_id": computer.id, "deleted": True, "deleted_at": now}


@router.patch("/api/monitoring/devices/{computer_id}", summary="Update permitted metadata for a registered monitoring device")
def update_monitoring_device(computer_id: int, payload: MonitoringDeviceUpdateRequest, request: Request, db: Session = Depends(get_db)):
    settings = get_settings()
    _require_operator(request, db, settings, mutation=True)
    computer = db.scalar(select(Computer).where(Computer.id == computer_id, Computer.is_demo.is_(False), Computer.deleted_at.is_(None)))
    if computer is None or computer.lab.is_demo:
        raise HTTPException(status_code=404, detail={"code": "monitoring_device_not_found", "message": "A real registered monitoring device was not found."})
    if not payload.model_fields_set:
        raise HTTPException(status_code=422, detail={"code": "empty_device_update", "message": "Provide at least one permitted device field to update."})
    for field in ("display_name", "operating_system", "description"):
        if field in payload.model_fields_set:
            setattr(computer, field, getattr(payload, field))
    db.flush()
    return {"computer_id": computer.id, "pc_code": computer.pc_code, "display_name": computer.display_name, "operating_system": computer.operating_system, "description": computer.description}


@router.post("/api/agent/enroll", summary="Exchange a one-use enrollment code for a device-specific agent credential")
def enroll_agent(payload: AgentEnrollmentRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = get_settings()
    require_agent_transport(request, settings)
    if not settings.is_local_runtime:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Real-device enrollment is disabled in hosted environments."})
    now = utc_now()
    grant_hash = sha256(payload.enrollment_token.get_secret_value().encode("utf-8")).hexdigest()
    grant = db.scalar(select(AgentEnrollment).where(AgentEnrollment.token_hash == grant_hash))
    if grant is None or grant.consumed_at is not None or grant.revoked_at is not None or grant.expires_at <= now:
        raise HTTPException(status_code=401, detail={"code": "enrollment_invalid", "message": "The setup code is invalid, expired, or already used. Request a new setup package from the LabNexus operator."})
    computer = db.scalar(select(Computer).where(Computer.id == grant.computer_id, Computer.is_demo.is_(False)))
    if computer is None or computer.lab.is_demo or computer.deleted_at is not None or not computer.monitoring_enabled:
        raise HTTPException(status_code=401, detail={"code": "enrollment_invalid", "message": "The setup code is invalid, expired, or already used."})
    credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    if credential is not None and credential.is_active:
        raise HTTPException(status_code=409, detail={"code": "agent_credential_active", "message": "This computer already has an active monitoring credential."})

    # A conditional update makes concurrent attempts single-use even on SQLite.
    consumed = db.execute(update(AgentEnrollment).where(
        AgentEnrollment.id == grant.id,
        AgentEnrollment.consumed_at.is_(None),
        AgentEnrollment.revoked_at.is_(None),
        AgentEnrollment.expires_at > now,
    ).values(consumed_at=now))
    if consumed.rowcount != 1:
        raise HTTPException(status_code=401, detail={"code": "enrollment_invalid", "message": "The setup code is invalid, expired, or already used. Request a new setup package from the LabNexus operator."})
    raw_agent_token = secrets.token_urlsafe(32)
    token_hash = sha256(raw_agent_token.encode("utf-8")).hexdigest()
    if credential is None:
        db.add(AgentCredential(computer_id=computer.id, token_hash=token_hash, is_active=True))
    else:
        credential.token_hash = token_hash
        credential.is_active = True
        credential.last_used_at = None
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    return {"computer_id": computer.id, "pc_code": computer.pc_code, "agent_token": raw_agent_token}


@router.post("/api/agent/heartbeat", summary="Record an authenticated computer heartbeat")
def heartbeat(
    payload: HeartbeatRequest,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
):
    require_agent_transport(request, get_settings())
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


def _icon_agent(request, authorization, db):
    require_agent_transport(request, get_settings())
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    return authenticate_agent(db, token)


@router.post("/api/agent/icons/check", summary="Check the authenticated device's cached icon hashes")
def check_icons(payload: IconCheckRequest, request: Request,
                authorization: Annotated[str | None, Header()] = None, db: Session = Depends(get_db)):
    credential = _icon_agent(request, authorization, db)
    return {"missing": sorted(set(payload.hashes) - owned_hashes(db, credential.computer_id, payload.hashes))}


@router.post("/api/agent/icons", summary="Upload validated application icons for the authenticated device")
async def upload_icons(request: Request, authorization: Annotated[str | None, Header()] = None,
                       db: Session = Depends(get_db)):
    credential = _icon_agent(request, authorization, db)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > 720000:
            raise HTTPException(413, "Icon upload is too large.")
    try:
        payload = IconUploadRequest.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, {"code": "invalid_icon_upload", "message": "Invalid icon upload."}) from None
    save_icons(db, credential.computer_id, payload.icons)
    return {"accepted": len(payload.icons)}


@router.get("/api/monitoring/icons/{computer_id}/{digest}", summary="Read an authorized device's cached application icon")
def read_icon(computer_id: int, digest: str, request: Request,
              authorization: Annotated[str | None, Header()] = None, db: Session = Depends(get_db)):
    settings = get_settings()
    require_local_device_directory(request, settings)
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    authorize_monitoring_request(db, request, settings, token)
    computer = db.get(Computer, computer_id)
    allowed_labs = db.info.get("staff_lab_ids")
    if (computer is None or computer.is_demo or computer.deleted_at is not None or
            (allowed_labs is not None and computer.lab_id not in allowed_labs)):
        raise HTTPException(404, "Icon not found.")
    if len(digest) != 64 or not owned_hashes(db, computer_id, [digest]):
        raise HTTPException(404, "Icon not found.")
    icon = db.get(MonitoringIcon, digest)
    if icon is None:
        raise HTTPException(404, "Icon not found.")
    headers = {"Cache-Control": "private, no-cache, must-revalidate", "Vary": "Cookie, Authorization",
               "X-Content-Type-Options": "nosniff", "ETag": f'"{digest}"'}
    if request.headers.get("if-none-match") == headers["ETag"]:
        return Response(status_code=304, headers=headers)
    return Response(icon.png, media_type="image/png", headers=headers)


@router.post("/api/agent/diagnostics", summary="Ingest an authenticated batch of append-only diagnostic observations")
def ingest_diagnostics(
    payload: DiagnosticBatchRequest,
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
):
    require_agent_transport(request, get_settings())
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    credential = authenticate_agent(db, token)
    now = utc_now()
    cutoff = now - timedelta(days=1)
    inventory_at = payload.telemetry.inventory_checked_at if payload.telemetry else None
    if inventory_at is not None and (inventory_at.tzinfo is None or inventory_at < cutoff or inventory_at > now + timedelta(minutes=5)):
        raise HTTPException(status_code=422, detail={"code": "invalid_inventory_time", "message": "Inventory timestamps must be timezone-aware and within the previous 24 hours."})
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
    store_telemetry(db, credential.computer_id, payload, now)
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
    require_local_device_directory(request, settings)
    token = authorization.removeprefix("Bearer ").strip() if authorization and authorization.startswith("Bearer ") else None
    authorize_monitoring_request(db, request, settings, token)
    _private_response(response)
    has_credential = select(AgentCredential.id).where(AgentCredential.computer_id == Computer.id).exists()
    has_enrollment = select(AgentEnrollment.id).where(AgentEnrollment.computer_id == Computer.id).exists()
    scope = select(Computer).join(Laboratory, Laboratory.id == Computer.lab_id).where(
        Computer.is_demo.is_(False), Computer.deleted_at.is_(None), Laboratory.is_demo.is_(False), (has_credential | has_enrollment)
    )
    if computer_id is not None:
        scope = scope.where(Computer.id == computer_id)
    from app.services.lab_scope import restrict_query
    scope = restrict_query(db, scope, Computer)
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
            "offline" if not computer.monitoring_enabled else
            "offline" if heartbeat_age is None else
            "offline" if heartbeat_age > timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds) else
            "connected"
        )
        advanced, resource_history = telemetry_view(db, computer.id, now, settings.monitoring_diagnostic_stale_seconds) if computer_id is not None else (None, [])
        capability = db.get(AgentMonitoringCapability, computer.id) if computer_id is not None else None
        output.append({
            "computer_id": computer.id,
            "pc_code": computer.pc_code,
            "display_name": computer.display_name,
            "description": computer.description,
            "monitoring_enabled": computer.monitoring_enabled,
            "lab_name": computer.lab.name,
            "operating_system": computer.operating_system,
            "status": status,
            "connection_status": connection_status,
            "last_seen_at": computer.last_seen_at,
            "latest_diagnostic_at": max((d.received_at for d in historical), default=None),
            "advanced": advanced,
            "extended_monitoring_state": ("enabled" if capability.extended_enabled else "disabled") if capability else "unknown",
            "resource_history": resource_history,
            "diagnostics": [{
                "id": row.id, "check_name": row.check_name, "check_category": row.check_category,
                "result": row.result, "measured_value": row.measured_value, "details": row.details,
                "metric_data": resource_metric_data(row.check_name, row.measured_value, row.details, row.metric_data),
                "checked_at": row.checked_at, "received_at": row.received_at, "data_source": row.data_source,
                "is_stale": utc_now() - row.checked_at > timedelta(seconds=settings.monitoring_diagnostic_stale_seconds),
            } for row in historical],
        })
    return {"items": output, "total": total, "generated_at": utc_now()}
