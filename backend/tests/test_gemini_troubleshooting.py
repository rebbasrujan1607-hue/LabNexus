import asyncio
import json

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.schemas.gemini_troubleshooting import TroubleshootingResponse
from app.services.gemini_troubleshooting import (
    GeminiTroubleshooter, GeminiUnavailable, configured, technical_summary, validate_safety,
)


def settings():
    return Settings(_env_file=None, app_env="test", gemini_api_key=SecretStr("test-placeholder"),
                    ai_troubleshooting_enabled=True, gemini_free_tier_confirmed=True,
                    gemini_staff_eligibility_confirmed=True)


def output(command="python --version"):
    return {"steps": [{"step_number": 1, "title": "Check Python version",
        "instruction": "Open Command Prompt and enter the command.", "command": command,
        "command_environment": "Windows Command Prompt", "expected_result": "A version appears.",
        "requires_admin": False, "conditional_action": None}]}


def test_gates_and_privacy():
    assert configured(settings())
    assert not configured(Settings(_env_file=None))
    summary = technical_summary("Alice PC-23 Python not opening at 192.168.0.8 token=private", "Windows 11")
    assert summary["operating_system"] == "Windows"
    assert "Alice" not in str(summary) and "192.168" not in str(summary) and "private" not in str(summary)


@pytest.mark.parametrize("command", ["python --version & del file", "rm -rf /", "python -c 'x'"])
def test_command_rejection(command):
    with pytest.raises(ValueError):
        validate_safety(TroubleshootingResponse.model_validate(output(command)))


def test_mock_provider_and_quota():
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"supportedGenerationMethods": ["generateContent"]})
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps(output())}]}}]})
    result = asyncio.run(GeminiTroubleshooter(settings(), httpx.MockTransport(handler)).generate({"technical_terms": ["python"]}))
    assert result.steps[0].command == "python --version"

    def quota(request):
        return httpx.Response(200, json={"supportedGenerationMethods": ["generateContent"]}) if request.method == "GET" else httpx.Response(429)
    with pytest.raises(GeminiUnavailable):
        asyncio.run(GeminiTroubleshooter(settings(), httpx.MockTransport(quota)).generate({"technical_terms": ["python"]}))


def test_numbering_and_invalid_output():
    value = output()
    value["steps"][0]["step_number"] = 2
    with pytest.raises(ValueError):
        TroubleshootingResponse.model_validate(value)


def test_intent_routing_and_fallback(api, db_session):
    from app.schemas.voice import VoiceInterpretRequest
    from app.services.voice_interpretation import interpret_utterance

    calls = []

    class Fake:
        async def generate(self, summary):
            calls.append(summary)
            return TroubleshootingResponse.model_validate(output())

    def ask(text, authorized=True, provider=None):
        return asyncio.run(interpret_utterance(db_session, VoiceInterpretRequest(text=text),
            settings(), gemini_authorized=authorized, troubleshooting_provider=provider or Fake()))

    api("GET", "/api/health")
    for text in ("What is the current status of PC-23?", "Is Java installed on PC-12?",
                 "Find previous solutions for MySQL", "Are other computers facing the same MySQL problem?"):
        ask(text)
    assert not calls
    result = ask("Python is not opening on PC-23. How can I fix it?")
    assert result.guidance.troubleshooting_source == "gemini" and len(calls) == 1
    ask("Python is not opening on PC-23", authorized=False)
    assert len(calls) == 1

    class Failing:
        async def generate(self, summary):
            raise GeminiUnavailable("Unavailable")

    fallback = ask("Python is not opening on PC-23", provider=Failing())
    assert fallback.guidance.troubleshooting_source == "local_rules"
    assert fallback.guidance.steps and fallback.guidance.troubleshooting_notice

    without_history = ask("Python is not opening on PC-999. How can I fix it?")
    assert without_history.guidance.troubleshooting_source == "gemini"
    combined = ask("Python is not opening on PC-23. How can I fix it, and what is its current status?")
    assert combined.guidance.status_scope and combined.guidance.troubleshooting_source == "gemini"


def test_student_cannot_invoke_gemini(monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.main import app
    from app.routes import voice
    monkeypatch.setattr(voice, "get_settings", settings)
    async def forbidden(*args, **kwargs):
        raise AssertionError("Unauthenticated request reached Gemini")
    monkeypatch.setattr(GeminiTroubleshooter, "generate", forbidden)

    async def request():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            return await client.post("/api/voice/interpret", json={"text": "Python is not opening"}, headers={"X-Demo-Actor-Id": "1"})

    assert asyncio.run(request()).status_code in (401, 403)
