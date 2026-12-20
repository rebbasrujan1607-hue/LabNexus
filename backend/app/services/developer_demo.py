"""Separate authorization for the isolated developer app. Shared routes never use it."""
import os

from app.services.groq_troubleshooting import MODEL, GroqTroubleshooter, GroqUnavailable
from app.services.groq_open_troubleshooting import OpenGroqTroubleshooter


def developer_configured(settings) -> bool:
    hosted = any(os.environ.get(k, "").lower() not in {"", "0", "false"} for k in
                 ("VERCEL", "VERCEL_URL", "RENDER", "RENDER_EXTERNAL_URL"))
    key = settings.groq_api_key
    return bool(
        settings.app_env.lower() in {"development", "dev", "test"}
        and settings.demo_mode and not hosted
        and not settings.public_demo_enabled and not settings.preview_auth_enabled
        and not settings.monitoring_lan_enabled and not settings.local_trusted_proxy
        and not settings.groq_troubleshooting_enabled
        and not settings.groq_institutional_approval_confirmed
        and not settings.ai_troubleshooting_enabled and settings.ai_provider.lower() == "disabled"
        and settings.groq_developer_demo_enabled and settings.groq_developer_eligibility_confirmed
        and settings.groq_free_tier_confirmed and settings.groq_model == MODEL
        and key and key.get_secret_value().strip()
    )


class DeveloperGroqTroubleshooter(GroqTroubleshooter):
    async def generate(self, system, scenario):
        if not developer_configured(self.settings):
            raise GroqUnavailable("Developer demonstration is not authorized.")
        return await self._generate_selection(system, scenario)


class DeveloperOpenGroqTroubleshooter(OpenGroqTroubleshooter):
    async def generate(self, question):
        if not developer_configured(self.settings):
            raise GroqUnavailable("Developer demonstration is not authorized.")
        return await self._generate_text(question)
