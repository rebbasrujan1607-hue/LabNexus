"""Local Groq authorization and real monitoring coexist using isolated data."""
import asyncio
import json
from datetime import datetime, timezone
from hashlib import sha256

import httpx
import pytest
from pydantic import SecretStr

from app.config import Settings
from app.models import AgentCredential, Computer, Diagnostic, Laboratory
from app.routes import dependencies, monitoring, voice
from app.services import local_development_groq, staff_access
from app.services.groq_open_troubleshooting import MODEL


@pytest.fixture
def local_settings(monkeypatch):
    monkeypatch.setattr(voice, "local_development_configured", local_development_groq.local_development_configured)
    for name in ("VERCEL", "VERCEL_URL", "RENDER", "RENDER_EXTERNAL_URL"):
        monkeypatch.delenv(name, raising=False)
    return Settings(_env_file=None, app_env="test", demo_mode=True,
                    groq_api_key=SecretStr("test-only"), groq_model=MODEL,
                    groq_local_development_enabled=True, groq_local_development_authorized=True,
                    groq_developer_eligibility_confirmed=True, groq_free_tier_confirmed=True,
                    groq_troubleshooting_enabled=False, groq_institutional_approval_confirmed=False,
                    ai_troubleshooting_enabled=False, ai_provider="disabled")


@pytest.mark.parametrize("override", [
    {"groq_local_development_enabled": False}, {"groq_local_development_authorized": False},
    {"groq_developer_eligibility_confirmed": False}, {"groq_free_tier_confirmed": False},
    {"groq_api_key": None}, {"groq_model": "other"}, {"app_env": "production"},
    {"public_demo_enabled": True}, {"preview_auth_enabled": True}, {"local_trusted_proxy": "proxy"},
    {"groq_troubleshooting_enabled": True}, {"groq_institutional_approval_confirmed": True},
    {"ai_troubleshooting_enabled": True}, {"ai_provider": "openai"},
])
def test_local_gate_fails_closed(local_settings, override):
    assert local_development_groq.local_development_configured(local_settings)
    assert not local_development_groq.local_development_configured(local_settings.model_copy(update=override))


@pytest.mark.parametrize("name", ["VERCEL", "VERCEL_URL", "RENDER", "RENDER_EXTERNAL_URL"])
def test_hosted_environment_cannot_use_local_gate(local_settings, monkeypatch, name):
    monkeypatch.setenv(name, "hosted")
    assert not local_development_groq.local_development_configured(local_settings)


def test_secure_lan_does_not_disable_local_authorization(local_settings):
    settings = local_settings.model_copy(update={"monitoring_lan_enabled": True})
    assert local_development_groq.local_development_configured(settings)


def test_standard_voice_and_real_agent_ingestion_coexist(api, db_session, local_settings, monkeypatch):
    for module in (voice, dependencies, staff_access, monitoring):
        monkeypatch.setattr(module, "get_settings", lambda: local_settings)
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        return httpx.Response(200, json={"model": MODEL, "choices": [
            {"finish_reason": "stop", "message": {"content": "## Answer\n\nA useful answer."}}]})

    adapter = local_development_groq.LocalDevelopmentGroq(local_settings, httpx.MockTransport(provider))
    monkeypatch.setattr(voice, "LocalDevelopmentGroq", lambda _settings: adapter)
    lab = Laboratory(lab_code="REAL-TEST", name="Test lab", location="Test", is_demo=False)
    db_session.add(lab)
    db_session.flush()
    computer = Computer(lab_id=lab.id, pc_code="TEST-LAP", is_demo=False, status="unchecked")
    db_session.add(computer)
    db_session.flush()
    token = "isolated-agent-test"
    db_session.add(AgentCredential(computer_id=computer.id, token_hash=sha256(token.encode()).hexdigest(), is_active=True))
    db_session.commit()
    headers = {"Authorization": "Bearer " + token}
    assert api("POST", "/api/agent/heartbeat", headers=headers, json={"operating_system": "Windows"}).status_code == 200
    now = datetime.now(timezone.utc).isoformat()
    diagnostics = [{"check_name": name, "check_category": "system", "result": "passed", "measured_value": 20,
                    "checked_at": now} for name in ("cpu_usage", "ram_usage", "python_installed")]
    assert api("POST", "/api/agent/diagnostics", headers=headers, json={"diagnostics": diagnostics}).status_code == 200
    assert db_session.query(Diagnostic).filter_by(computer_id=computer.id, is_demo=False).count() == 3
    directory = api("GET", "/api/monitoring/devices")
    assert directory.status_code == 200
    assert directory.json()["items"][0]["connection_status"] == "online"
    response = api("POST", "/api/voice/interpret", json={"text": "Explain cloud computing.", "external_ai_consent": True})
    assert response.status_code == 200, response.text
    assert response.json()["guidance"]["answer_source"] == "groq"
    assert calls[0]["messages"][-1]["content"] == "Explain cloud computing."
    assert "TEST-LAP" not in json.dumps(calls)
    assert api("POST", "/api/voice/interpret", json={"text": "Hello", "external_ai_consent": True,
               "consent_session_id": "0" * 64}).status_code == 401
    assert len(calls) == 1

    failed = local_development_groq.LocalDevelopmentGroq(local_settings, httpx.MockTransport(lambda _: httpx.Response(503)))
    monkeypatch.setattr(voice, "LocalDevelopmentGroq", lambda _settings: failed)
    fallback = api("POST", "/api/voice/interpret", json={"text": "Python is not opening", "external_ai_consent": True})
    assert fallback.status_code == 200, fallback.text
    assert fallback.json()["source"] == "local_rules"
    assert fallback.json().get("guidance", {}).get("answer_source") != "groq"


def test_local_fallback_without_demo_mode(api, local_settings, monkeypatch):
    settings = local_settings.model_copy(update={"demo_mode": False})
    for module in (voice, dependencies, staff_access):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    failed = local_development_groq.LocalDevelopmentGroq(settings, httpx.MockTransport(lambda _: httpx.Response(503)))
    monkeypatch.setattr(voice, "LocalDevelopmentGroq", lambda _settings: failed)
    response = api("POST", "/api/voice/interpret", json={"text": "Hello, how are you?", "external_ai_consent": True})
    assert response.status_code == 200, response.text
    assert response.json()["source"] == "local_rules"


def test_local_ai_requires_staff_origin_and_loopback(api, local_settings, monkeypatch):
    from app.main import app
    for module in (voice, dependencies, staff_access):
        monkeypatch.setattr(module, "get_settings", lambda: local_settings)

    async def run():
        payload = {"text": "Explain cloud computing.", "external_ai_consent": True}
        for peer, headers, expected in (
            (("127.0.0.1", 1), {"Origin": "http://localhost"}, 401),
            (("192.0.2.1", 1), {"Origin": "http://localhost", "Cookie": "labnexus_staff=test-session-admin"}, 403),
            (("127.0.0.1", 1), {"Origin": "https://example.test", "Cookie": "labnexus_staff=test-session-admin"}, 403),
        ):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=peer),
                                         base_url="http://localhost") as client:
                response = await client.post("/api/voice/interpret", json=payload, headers=headers)
                assert response.status_code == expected
    asyncio.run(run())
