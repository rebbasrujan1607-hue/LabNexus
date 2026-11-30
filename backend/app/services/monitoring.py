"""Authentication and deterministic live pilot status rules."""

from datetime import timedelta
import hashlib
import hmac
import re

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import AgentCredential, Computer, Diagnostic
from app.models.base import utc_now


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def authenticate_agent(db: Session, token: str | None) -> AgentCredential:
    if get_settings().app_env.lower() in {"production", "prod"}:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Real-device monitoring ingestion is disabled in the hosted preview."})
    if not token:
        raise HTTPException(status_code=401, detail={"code": "agent_unauthorized", "message": "A valid monitoring agent credential is required."})
    credential = db.scalar(select(AgentCredential).where(AgentCredential.token_hash == token_digest(token)))
    if credential is None or not credential.is_active or credential.computer.is_demo:
        raise HTTPException(status_code=401, detail={"code": "agent_unauthorized", "message": "A valid monitoring agent credential is required."})
    return credential


def require_operator(settings: Settings, token: str | None) -> None:
    if settings.app_env.lower() in {"production", "prod"}:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "The real-device monitoring pilot is disabled in this hosted environment."})
    configured = settings.monitoring_operator_token
    if not configured:
        raise HTTPException(status_code=503, detail={"code": "monitoring_pilot_disabled", "message": "Configure MONITORING_OPERATOR_TOKEN to enable the local monitoring pilot view."})
    if not token or not hmac.compare_digest(token, configured):
        raise HTTPException(status_code=401, detail={"code": "monitoring_unauthorized", "message": "A valid monitoring operator credential is required."})


def latest_diagnostics(db: Session, computer_id: int, *, max_age_seconds: int | None) -> list[Diagnostic]:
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


def classify_computer(computer: Computer, diagnostics: list[Diagnostic], settings: Settings, *, now=None) -> str:
    now = now or utc_now()
    if computer.last_seen_at is None:
        return "unchecked"
    if now - computer.last_seen_at > timedelta(seconds=settings.monitoring_heartbeat_timeout_seconds):
        return "offline"
    latest = {item.check_name: item for item in diagnostics}
    required = {"cpu_usage", "ram_usage", "disk_space", "network_connected"}
    if not required.issubset(latest):
        return "unchecked"
    if any(latest[name].result in {"unknown", "unsupported"} for name in required):
        return "unchecked"
    if latest["network_connected"].result == "failed":
        return "critical"
    if any(item.result in {"failed", "warning"} for item in diagnostics):
        return "attention"
    return "healthy" if all(latest[name].result == "passed" for name in required) else "attention"
