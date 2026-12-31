"""Provider-independent voice interpretation endpoints (no mutation)."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.config import get_settings
from app.routes import dependencies as access_dependencies
from app.database import get_db
from app.schemas.voice import VoiceInterpretRequest, VoiceInterpretation, VoiceStatus
from app.services.voice_ai import provider_is_configured
from app.services.voice_interpretation import interpret_utterance
from app.services.gemini_troubleshooting import configured as gemini_configured
from app.services.groq_troubleshooting import configured as groq_configured
from app.services.staff_access import COOKIE, current_staff, validate_groq_consent_session
from app.models import StaffLab
from sqlalchemy import select
from app.services.monitoring import MONITORING_SESSION_COOKIE, validate_monitoring_operator_session
from app.services.developer_demo import developer_configured, DeveloperOpenGroqTroubleshooter
from app.services.local_development_groq import local_development_configured, LocalDevelopmentGroq

from app.services.groq_open_troubleshooting import (
    cloud_groq_configured, OpenGroqTroubleshooter,
)

router = APIRouter(prefix="/api/voice", tags=["voice assistant"])


@router.get("/status", response_model=VoiceStatus, summary="Get voice and AI configuration status")
def voice_status(request: Request):
    settings = get_settings()
    full_demo = bool(getattr(request.app.state, "isolated_full_demo", False) and developer_configured(settings))
    groq = groq_configured(settings) or local_development_configured(settings) or full_demo or cloud_groq_configured(settings)
    configured = groq or provider_is_configured(settings)
    provider = "groq" if groq else settings.ai_provider.lower() if configured else ("local_rules" if settings.ai_fallback_enabled else "unavailable")
    if groq:
        message = "With consent, reviewed questions can be sent to Groq for an assistant response."
    elif settings.groq_local_development_enabled:
        message = ("Local Groq is not ready. Check the local authorization, eligibility, free-tier, model and "
                   "backend key settings, then restart LabNexus.")
    elif configured:
        message = "AI provider is configured. Transcription text will be sent to that provider for interpretation."
    elif settings.ai_fallback_enabled:
        message = "Optional AI provider is not configured; local rules are available and are not live AI."
    else:
        message = "AI provider is not configured and local fallback is disabled; interpretation is unavailable."
    return VoiceStatus(
        provider=provider,
        configured=configured,
        fallback_enabled=settings.ai_fallback_enabled,
        wispr_flow="external_dictation_only",
        message=message,
        isolated_full_demo=full_demo,
    )


def require_voice_access(request: Request, db: Session = Depends(get_db)):
    settings = access_dependencies.get_settings()
    if settings.is_cloud_runtime:
        current_staff(request, db)
        return
    if local_development_configured(settings):
        current_staff(request, db)
        return
    if not settings.demo_mode:
        session = validate_monitoring_operator_session(db, request.cookies.get(MONITORING_SESSION_COOKIE), settings)
        if session is None:
            access_dependencies.require_demo_mode()


@router.post("/interpret", response_model=VoiceInterpretation, summary="Interpret text and retrieve demo context without changing records")
async def interpret_voice(
    payload: VoiceInterpretRequest,
    request: Request,
    db: Session = Depends(get_db),
    _access: None = Depends(require_voice_access),
):
    settings = get_settings()
    if settings.is_cloud_runtime:
        staff = current_staff(request, db)
        hosted_groq = cloud_groq_configured(settings) and staff.role == "admin"
        if payload.external_ai_consent and not hosted_groq:
            from fastapi import HTTPException
            raise HTTPException(403, "External AI is disabled in Cloud Mode.")
        # Structured resource references must be authorized before interpreting
        # free text. No fallback to a differently scoped computer.
        from app.services.resources import get_demo_lab_or_404, get_demo_computer_or_404, get_demo_fault_or_404
        if payload.laboratory_id is not None:
            get_demo_lab_or_404(db, payload.laboratory_id)
        if payload.computer_id is not None:
            computer = get_demo_computer_or_404(db, payload.computer_id)
            if payload.laboratory_id is not None and computer.lab_id != payload.laboratory_id:
                from fastapi import HTTPException
                raise HTTPException(404, "Computer not found in the selected laboratory.")
        if payload.fault_id is not None:
            fault = get_demo_fault_or_404(db, payload.fault_id)
            if payload.computer_id is not None and fault.computer_id != payload.computer_id:
                from fastapi import HTTPException
                raise HTTPException(404, "Fault not found for the selected computer.")
        if payload.external_ai_consent:
            from app.services.cloud_access import CLOUD_COOKIE
            validate_groq_consent_session(
                db, request.cookies.get(CLOUD_COOKIE, ""), payload.consent_session_id
            )
        return await interpret_utterance(
            db, payload, settings, allow_real=True,
            groq_authorized=hosted_groq,
            developer_groq_provider=(
                OpenGroqTroubleshooter(settings)
                if hosted_groq and payload.external_ai_consent else None
            ),
        )
    full_demo = bool(getattr(request.app.state, "isolated_full_demo", False) and developer_configured(settings))
    # Real records require both staff access and a separate monitoring session.
    allow_real = bool(not full_demo and settings.app_env.lower() not in {"production", "prod"} and
                      validate_monitoring_operator_session(db, request.cookies.get(MONITORING_SESSION_COOKIE), settings))
    local_groq = local_development_configured(settings)
    staff_authorized = False
    if full_demo or local_groq or groq_configured(settings) or (not settings.groq_troubleshooting_enabled and gemini_configured(settings)):
        staff = current_staff(request, db)
        staff_authorized = staff.role in {"admin", "faculty", "lab_assistant"}
        if (full_demo or local_groq or groq_configured(settings)) and payload.external_ai_consent:
            validate_groq_consent_session(db, request.cookies.get(COOKIE, ""), payload.consent_session_id)
        if staff.role != "admin":
            db.info["staff_lab_ids"] = tuple(db.scalars(
                select(StaffLab.lab_id).where(StaffLab.staff_id == staff.id)))
    return await interpret_utterance(db, payload, settings, allow_real=allow_real,
                                     gemini_authorized=staff_authorized, groq_authorized=staff_authorized,
                                     groq_provider=LocalDevelopmentGroq(settings) if local_groq else None,
                                     developer_groq_provider=DeveloperOpenGroqTroubleshooter(
                                         settings, getattr(request.app.state, "full_demo_groq_transport", None)
                                     ) if full_demo and staff_authorized else None)
