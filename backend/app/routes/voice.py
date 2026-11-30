"""Provider-independent voice interpretation endpoints (no mutation)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.routes.dependencies import require_demo_mode
from app.schemas.voice import VoiceInterpretRequest, VoiceInterpretation, VoiceStatus
from app.services.voice_ai import provider_is_configured
from app.services.voice_interpretation import interpret_utterance

router = APIRouter(prefix="/api/voice", tags=["voice assistant"])


@router.get("/status", response_model=VoiceStatus, summary="Get voice and AI configuration status")
def voice_status():
    settings = get_settings()
    configured = provider_is_configured(settings)
    provider = settings.ai_provider.lower() if configured else ("local_rules" if settings.ai_fallback_enabled else "unavailable")
    if configured:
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
    )


@router.post("/interpret", response_model=VoiceInterpretation, summary="Interpret text and retrieve demo context without changing records")
async def interpret_voice(
    payload: VoiceInterpretRequest,
    _demo: None = Depends(require_demo_mode),
    db: Session = Depends(get_db),
):
    return await interpret_utterance(db, payload, get_settings())
