"""Fail-closed configuration and route allowlist for the public Vercel demo."""

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.models import Computer, Laboratory
from app.routes import dependencies as access_dependencies
from app.routes import health as health_route
from app.routes import voice as voice_routes
from app.services.public_demo import PublicQueryRateLimiter, public_demo_route_allowed
from app.services.voice_ai import provider_is_configured


def public_settings(tmp_path, **overrides):
    values = {
        "_env_file": None,
        "app_env": "production",
        "demo_mode": True,
        "database_url": "sqlite:////tmp/labnexus-vercel-preview.db",
        "public_demo_enabled": True,
        "preview_auth_enabled": False,
        "ai_provider": "disabled",
        "frontend_dist_dir": str(tmp_path),
    }
    values.update(overrides)
    return Settings(**values)


def test_public_demo_is_disabled_by_default(monkeypatch):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)
    assert Settings(_env_file=None).public_demo_enabled is False


def test_public_demo_requires_explicit_safe_vercel_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("VERCEL", "1")
    config = public_settings(tmp_path)
    assert config.public_demo_enabled is True
    assert config.preview_auth_enabled is False
    assert config.database_url.startswith("sqlite:////tmp/")


@pytest.mark.parametrize("overrides, message", [
    ({"app_env": "development"}, "APP_ENV=production"),
    ({"demo_mode": False}, "DEMO_MODE=true"),
    ({"preview_auth_enabled": True, "preview_auth_username": "preview", "preview_auth_password": "preview-test"}, "PREVIEW_AUTH_ENABLED must be false"),
    ({"ai_provider": "openai"}, "AI_PROVIDER=disabled"),
    ({"database_url": "sqlite:////var/data/labnexus.db"}, "under /tmp"),
])
def test_unsafe_public_demo_configuration_is_rejected(monkeypatch, tmp_path, overrides, message):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(ValueError, match=message):
        public_settings(tmp_path, **overrides)


def test_public_demo_setting_cannot_be_enabled_outside_vercel(monkeypatch, tmp_path):
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.delenv("VERCEL_URL", raising=False)
    with pytest.raises(ValueError, match="only on Vercel"):
        public_settings(tmp_path)


def test_public_demo_route_allowlist_keeps_only_fictional_reads_and_query_posts():
    assert public_demo_route_allowed("GET", "/api/dashboard")
    assert public_demo_route_allowed("GET", "/api/computers/23/history")
    assert public_demo_route_allowed("GET", "/api/computers/23/qr-code")
    assert public_demo_route_allowed("POST", "/api/voice/interpret")
    assert public_demo_route_allowed("POST", "/api/solutions/search")
    assert public_demo_route_allowed("POST", "/api/exam-readiness/check")
    for method, path in (
        ("POST", "/api/faults"),
        ("PATCH", "/api/faults/1/status"),
        ("POST", "/api/repairs"),
        ("POST", "/api/repairs/1/verify"),
        ("GET", "/api/monitoring/devices"),
        ("POST", "/api/monitoring/session"),
        ("POST", "/api/agent/heartbeat"),
        ("POST", "/api/agent/diagnostics"),
        ("POST", "/api/agent/report"),
        ("GET", "/api/debug"),
    ):
        assert not public_demo_route_allowed(method, path)


def test_public_demo_serves_home_assets_and_deep_links_without_auth(api, monkeypatch, tmp_path):
    from app import main as main_module

    monkeypatch.setenv("VERCEL", "1")
    (tmp_path / "index.html").write_text("<main>LabNexus public demo</main>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('demo')")
    settings = public_settings(tmp_path)
    monkeypatch.setattr(main_module, "settings", settings)

    home = api("GET", "/")
    asset = api("GET", "/assets/app.js")
    deep_link = api("GET", "/knowledge/12")
    assert home.status_code == 200 and "public demo" in home.text
    assert asset.status_code == 200 and "demo" in asset.text
    assert deep_link.status_code == 200 and "public demo" in deep_link.text
    assert api("GET", "/docs").status_code == 404
    assert api("GET", "/openapi.json").status_code == 404


def test_public_demo_allows_fictional_read_apis_and_read_only_queries(api, db_session, monkeypatch, tmp_path):
    from app import main as main_module
    from app.routes import computers as computer_routes
    from app.routes import health as health_routes

    monkeypatch.setenv("VERCEL", "1")
    settings = public_settings(tmp_path)
    monkeypatch.setattr(main_module, "settings", settings)
    monkeypatch.setattr(access_dependencies, "get_settings", lambda: settings)
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(computer_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(health_routes, "check_database_connection", lambda: True)

    real_lab = Laboratory(lab_code="PRIVATE-REAL-LAB", name="Private real lab", location="Private", is_demo=False)
    db_session.add(real_lab)
    db_session.flush()
    real_pc = Computer(lab_id=real_lab.id, pc_code="PRIVATE-PC", status="unchecked", is_demo=False)
    db_session.add(real_pc)
    db_session.flush()
    real_pc_id = real_pc.id

    for path in (
        "/api/health", "/api/users", "/api/dashboard", "/api/labs", "/api/computers",
        "/api/faults", "/api/repairs", "/api/knowledge-base", "/api/diagnostics",
        "/api/exam-profiles", "/api/voice/status", "/api/analytics",
    ):
        response = api("GET", path)
        assert response.status_code == 200, (path, response.status_code, response.text)

    for path in ("/api/users", "/api/labs", "/api/computers", "/api/faults", "/api/repairs", "/api/knowledge-base", "/api/diagnostics", "/api/exam-profiles"):
        items = api("GET", path).json()["items"]
        assert all(item.get("is_demo") is True for item in items), path

    computers = api("GET", "/api/computers?limit=100").json()
    assert real_pc_id not in {item["id"] for item in computers["items"]}
    assert all(item["is_demo"] is True for item in computers["items"])
    assert all(item["is_demo"] is True for item in api("GET", "/api/labs").json()["items"])

    voice = api("POST", "/api/voice/interpret", json={"text": "PC-23 lo MySQL open avvatledu. Previous solution emaina undha?", "input_method": "manual"})
    search = api("POST", "/api/solutions/search", json={"query": "MySQL service not running", "application": "MySQL"})
    profiles = api("GET", "/api/exam-profiles?limit=100").json()["items"]
    labs = api("GET", "/api/labs?limit=100").json()["items"]
    readiness = api("POST", "/api/exam-readiness/check", json={"profile_id": profiles[0]["id"], "lab_id": labs[0]["id"]})
    assert voice.status_code == 200 and voice.json()["source"] == "local_rules"
    assert search.status_code == 200 and search.json()["demo_data"] is True
    assert readiness.status_code == 200 and readiness.json()["is_demo"] is True
    assert api("GET", "/api/voice/status").json()["provider"] == "local_rules"
    assert not provider_is_configured(Settings(_env_file=None, app_env="production", database_url="sqlite:////tmp/public-demo-ai-test.db", ai_provider="openai", ai_api_key="configured-test-only", ai_model="test-model", preview_auth_enabled=True, preview_auth_username="test", preview_auth_password="not-a-real-password"))


def test_public_demo_rejects_mutations_monitoring_and_agent_ingestion_without_writes(api, db_session, monkeypatch, tmp_path):
    from app import main as main_module
    from app.routes import dependencies as access_routes
    from sqlalchemy import func, select
    from app.models import Fault

    monkeypatch.setenv("VERCEL", "1")
    settings = public_settings(tmp_path)
    monkeypatch.setattr(main_module, "settings", settings)
    monkeypatch.setattr(access_routes, "get_settings", lambda: settings)
    before = db_session.scalar(select(func.count()).select_from(Fault))
    fault_payload = {"computer_id": 1, "application": "MySQL", "title": "test", "description": "test", "reported_symptoms": "test", "severity": "unknown", "input_method": "manual"}
    actor_headers = {"X-Demo-Actor-Id": "1"}
    attempts = [
        api("POST", "/api/faults", json=fault_payload, headers=actor_headers),
        api("PATCH", "/api/faults/1/status", json={"status": "in_progress"}, headers=actor_headers),
        api("POST", "/api/repairs", json={"fault_id": 1, "repair_description": "test"}, headers=actor_headers),
        api("POST", "/api/repairs/1/verify", json={"outcome": "verified", "verification_details": "test", "confirmed": True}, headers=actor_headers),
        api("GET", "/api/monitoring/devices"),
        api("GET", "/api/monitoring/session"),
        api("POST", "/api/monitoring/session", json={"operator_token": "not-a-real-token"}),
        api("GET", "/api/monitoring/status"),
        api("POST", "/api/agent/heartbeat", json={}),
        api("POST", "/api/agent/diagnostics", json={"diagnostics": []}),
        api("POST", "/api/agent/report", json={}),
    ]
    assert all(response.status_code in {403, 404} for response in attempts)
    after = db_session.scalar(select(func.count()).select_from(Fault))
    assert before == after


def test_public_demo_rejects_oversized_query_payload(api, monkeypatch, tmp_path):
    from app import main as main_module

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(main_module, "settings", public_settings(tmp_path))
    response = api("POST", "/api/solutions/search", content=b"{}", headers={"Content-Type": "application/json", "Content-Length": "17000"})
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "public_query_too_large"


def test_public_query_payload_limit_and_rate_limiter():
    limiter = PublicQueryRateLimiter()
    for index in range(30):
        assert limiter.check("test-client", "/api/voice/interpret", now=float(index))[0]
    allowed, retry = limiter.check("test-client", "/api/voice/interpret", now=30.0)
    assert allowed is False and retry > 0
    assert limiter.check("test-client", "/api/solutions/search", now=30.0)[0]
