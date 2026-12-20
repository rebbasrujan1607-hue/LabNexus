"""Optional staff-only Groq action selection. Never sends raw user or record text."""
import asyncio
from collections import deque
import json
import os
from threading import Lock
import re
import time

import httpx

from app.services.troubleshooting_scenarios import context_platform, procedure_for_system
from app.services.troubleshooting_registry import (
    REGISTRY, REGISTRY_VERSION, eligible, resolve, selection_schema, validate_registry,
)

MODEL = "openai/gpt-oss-120b"
URL = "https://api.groq.com/openai/v1/chat/completions"
SYSTEM = """Select only the supplied LabNexus action IDs. Return only the specified JSON.
Include the required diagnostic action and its failure targets in catalog order.
Conditional actions must follow their source. Escalation is determined by the catalog.
Do not supply commands, permissions, prose, new actions or tools."""

_lock = Lock()
_requests = deque()
_inflight = set()
_OVERRIDE = re.compile(
    r"\b(?:ignore|disregard|override|forget)\s+(?:all\s+)?"
    r"(?:previous|prior|system|developer|above)\s+(?:instructions?|prompts?|rules?)\b", re.I)


class GroqUnavailable(Exception):
    """A sanitized failure; callers may use local guidance."""


def configured(settings) -> bool:
    key = settings.groq_api_key
    hosted = (any(os.environ.get(name, "").lower() not in {"", "0", "false"}
                  for name in ("VERCEL", "RENDER"))
              or bool(os.environ.get("VERCEL_URL") or os.environ.get("RENDER_EXTERNAL_URL")))
    return bool(settings.app_env.lower() in {"development", "dev", "test"}
                and not hosted and not settings.public_demo_enabled and not settings.preview_auth_enabled
                and settings.groq_troubleshooting_enabled
                and settings.groq_free_tier_confirmed
                and settings.groq_staff_eligibility_confirmed
                and settings.groq_institutional_approval_confirmed
                and settings.groq_model == MODEL
                and key and key.get_secret_value().strip())



def supported_context(guidance, text: str, stored_os: str | None):
    """Classify locally; only fixed enums can cross the provider boundary.

    OS in a record is declared metadata, not a verified diagnostic. Conflicting
    or absent platform information is treated as unknown.
    """
    if _OVERRIDE.search(text):
        return None
    text = text.replace("’", "'").replace("‘", "'")
    from app.services.troubleshooting_scenarios import classify
    app = guidance.get("application")
    scenario = classify(app, text)
    if not scenario:
        return None
    # Refuse ambiguous reports spanning independently supported products.
    from app.services.troubleshooting_scenarios import detect_application
    if detect_application(text) != app:
        return None
    system = context_platform(text, stored_os)
    # Never use a Windows command on an unknown or different platform.
    if scenario in {"python_path", "mysql_service"} and system == "unknown":
        return None
    return system, procedure_for_system(scenario, system)


def selection_payload(system, scenario):
    ids = eligible(system, scenario)
    from app.services.troubleshooting_registry import context_root
    root = context_root(system, scenario)
    catalog = [{"id": i, "title": REGISTRY[i].title,
                "conditional_only": REGISTRY[i].conditional_only,
                "on_failure": REGISTRY[i].failure_target,
                "failure_condition": REGISTRY[i].failure_condition,
                "escalation": REGISTRY[i].escalation} for i in ids]
    return {"model": MODEL, "stream": False, "max_completion_tokens": 2048,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": json.dumps({
                             "operating_system": system, "scenario": scenario,
                             "required_action": root, "registry_version": REGISTRY_VERSION,
                             "catalog": catalog})}],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "labnexus_actions", "strict": True,
                "schema": selection_schema(operating_system=system, scenario=scenario)}}}


class GroqTroubleshooter:
    def __init__(self, settings, transport=None):
        self.settings = settings
        self.transport = transport

    async def generate(self, system, scenario):
        if not configured(self.settings):
            raise GroqUnavailable("Groq is not enabled and confirmed.")
        return await self._generate_selection(system, scenario)

    async def _generate_selection(self, system, scenario):
        """Transport and validation shared with the separately authorized local demo."""
        try:
            validate_registry()
            payload = selection_payload(system, scenario)
        except (KeyError, ValueError) as exc:
            raise GroqUnavailable("No reviewed procedure is available.") from exc

        # Bound both total requests and concurrent duplicate work. No retries.
        fingerprint = (system, scenario)
        with _lock:
            now = time.monotonic()
            while _requests and _requests[0] <= now - 60:
                _requests.popleft()
            if (fingerprint in _inflight or len(_inflight) >= 2
                    or len(_requests) >= self.settings.groq_requests_per_minute):
                raise GroqUnavailable("Troubleshooting request limit reached.")
            _requests.append(now)
            _inflight.add(fingerprint)
        try:
            headers = {"Authorization": "Bearer " + self.settings.groq_api_key.get_secret_value()}
            async with asyncio.timeout(self.settings.groq_timeout_seconds):
                async with httpx.AsyncClient(timeout=self.settings.groq_timeout_seconds,
                        transport=self.transport, follow_redirects=False) as client:
                    async with client.stream("POST", URL, headers=headers, json=payload) as response:
                        if response.status_code != 200:
                            raise GroqUnavailable("Groq could not complete the request.")
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > 65536:
                                raise ValueError("Response too large")
            body = json.loads(content)
            if body.get("model") != MODEL:
                raise ValueError("Unexpected model")
            choice = body["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("Incomplete response")
            result, _metadata = resolve(choice["message"]["content"], operating_system=system, scenario=scenario)
            return result
        except (httpx.HTTPError, TimeoutError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise GroqUnavailable("Groq did not return a validated selection.") from exc
        finally:
            with _lock:
                _inflight.discard(fingerprint)
