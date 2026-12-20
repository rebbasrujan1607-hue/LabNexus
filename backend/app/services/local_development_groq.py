"""Explicit local development authorization, independent of institutional use."""
import os

from app.services.groq_open_troubleshooting import OpenGroqTroubleshooter
from app.services.groq_troubleshooting import GroqUnavailable, MODEL


def local_development_configured(settings) -> bool:
    hosted = (any(os.environ.get(name, "").lower() not in {"", "0", "false"}
                  for name in ("VERCEL", "RENDER"))
              or bool(os.environ.get("VERCEL_URL") or os.environ.get("RENDER_EXTERNAL_URL")))
    key = settings.groq_api_key
    return bool(
        settings.app_env.lower() in {"development", "dev", "test"} and not hosted
        and not settings.public_demo_enabled and not settings.preview_auth_enabled
        and not settings.local_trusted_proxy
        and not settings.groq_troubleshooting_enabled
        and not settings.groq_institutional_approval_confirmed
        and not settings.ai_troubleshooting_enabled and settings.ai_provider.lower() == "disabled"
        and settings.groq_local_development_enabled and settings.groq_local_development_authorized
        and settings.groq_developer_eligibility_confirmed and settings.groq_free_tier_confirmed
        and settings.groq_model == MODEL and key and key.get_secret_value().strip()
    )


class LocalDevelopmentGroq(OpenGroqTroubleshooter):
    async def generate(self, question: str) -> str:
        if not local_development_configured(self.settings):
            raise GroqUnavailable("Local development use is not authorized.")
        return await self._generate_text(question)
