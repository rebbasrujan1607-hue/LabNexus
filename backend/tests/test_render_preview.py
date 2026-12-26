"""Access-control and routing checks for the optional protected preview."""

import base64

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.main import app
from app.routes import dependencies as access_dependencies
from app.routes import health as health_route
from app.services import monitoring as monitoring_service
from app.services.voice_ai import provider_is_configured
from app.services.preview_auth import basic_credentials_match


def auth_header(username="preview", password="correct horse battery staple"):
    value = base64.b64encode(f"{username}:{password}".encode()).decode()
    return {"Authorization": f"Basic {value}"}


def test_preview_credentials_are_required_when_auth_is_enabled():
    with pytest.raises(ValueError, match="PREVIEW_AUTH_USERNAME"):
        Settings(_env_file=None, preview_auth_enabled=True)


def test_basic_auth_rejects_malformed_and_wrong_credentials():
    assert basic_credentials_match(auth_header()["Authorization"], "preview", "correct horse battery staple")
    assert not basic_credentials_match(None, "preview", "correct horse battery staple")
    assert not basic_credentials_match("Basic !!!", "preview", "correct horse battery staple")
    assert not basic_credentials_match(auth_header(password="wrong")["Authorization"], "preview", "correct horse battery staple")


def test_preview_protects_frontend_and_api_but_keeps_health_public(api, monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<main>LabNexus preview</main>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("window.labnexusPreview = true")
    monkeypatch.setattr("app.main.settings", Settings(
        _env_file=None, app_env="production", preview_auth_enabled=True, preview_auth_username="preview",
        preview_auth_password="correct horse battery staple", frontend_dist_dir=str(tmp_path),
    ))
    monkeypatch.setattr(health_route, "check_database_connection", lambda: True)

    assert api("GET", "/").status_code == 401
    assert api("GET", "/api/labs").status_code == 401
    assert api("GET", "/assets/app.js").status_code == 401
    health = api("GET", "/api/health")
    assert health.status_code == 200 and health.json()["database"] == "connected"
    assert health.headers.get("www-authenticate") is None

    root = api("GET", "/", headers=auth_header())
    assert root.status_code == 200 and "LabNexus preview" in root.text
    deep_link = api("GET", "/computers/23", headers=auth_header())
    assert deep_link.status_code == 200 and "LabNexus preview" in deep_link.text
    asset = api("GET", "/assets/app.js", headers=auth_header())
    assert asset.status_code == 200 and "labnexusPreview" in asset.text
    missing_asset = api("GET", "/missing.js", headers=auth_header())
    assert missing_asset.status_code == 404
    missing_api = api("GET", "/api/not-a-route", headers=auth_header())
    assert missing_api.status_code == 404
    labs = api("GET", "/api/labs", headers=auth_header())
    assert labs.status_code == 200


def test_production_preview_rejects_demo_mutation(api, db_session, monkeypatch):
    from app.routes import faults as fault_routes
    from app.models import Computer, User
    from sqlalchemy import func, select

    actor = db_session.scalar(select(User).where(User.role == "faculty", User.is_demo.is_(True)))
    computer = db_session.scalar(select(Computer).where(Computer.pc_code == "PC-23"))
    before = db_session.scalar(select(func.count()).select_from(fault_routes.Fault))
    production = Settings(_env_file=None, demo_mode=True, app_env="production", preview_auth_enabled=True,
                          preview_auth_username="preview", preview_auth_password="test-only-password")
    monkeypatch.setattr(access_dependencies, "get_settings", lambda: production)
    monkeypatch.setattr("app.main.settings", Settings(
        _env_file=None, app_env="production", preview_auth_enabled=True,
        preview_auth_username="preview", preview_auth_password="correct horse battery staple",
    ))
    payload = {
        "computer_id": computer.id, "application": "MySQL", "title": "Preview mutation must fail",
        "description": "Test-only request.", "reported_symptoms": "No real record should be created.",
        "severity": "unknown", "input_method": "manual",
    }
    response = api("POST", "/api/faults", json=payload, headers={**auth_header(), "X-Demo-Actor-Id": str(actor.id)})
    after = db_session.scalar(select(func.count()).select_from(fault_routes.Fault))
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_mutations_disabled"
    assert after == before


def test_production_preview_disables_real_monitoring_even_if_credentials_exist(db_session, monkeypatch):
    production = Settings(_env_file=None, app_env="production", preview_auth_enabled=True,
                          preview_auth_username="preview", preview_auth_password="test-only-password",
                          monitoring_operator_token="configured-but-disabled")
    monkeypatch.setattr(monitoring_service, "get_settings", lambda: production)
    with pytest.raises(HTTPException) as exc_info:
        monitoring_service.require_operator(production, "configured-but-disabled")
    assert exc_info.value.status_code == 503
    assert exc_info.value.detail["code"] == "monitoring_pilot_disabled"
    with pytest.raises(HTTPException) as ingestion_error:
        monitoring_service.authenticate_agent(db_session, "even-a-valid-token-is-disabled")
    assert ingestion_error.value.status_code == 503


def test_production_preview_never_uses_external_ai_even_if_provider_is_configured():
    settings = Settings(
        _env_file=None, app_env="production", preview_auth_enabled=True,
        preview_auth_username="preview", preview_auth_password="test-only-password", ai_provider="openai",
        ai_api_key="test-only-not-a-real-key", ai_model="test-model",
    )
    assert provider_is_configured(settings) is False
