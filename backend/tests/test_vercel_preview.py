"""Vercel entrypoint, build configuration, and instance-local database checks."""

import asyncio
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tomllib
import pytest

from fastapi import FastAPI
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database import initialize_database
from app.main import make_lifespan
from app.services.seed_data import demo_record_counts

ROOT = Path(__file__).resolve().parents[2]


def test_vercel_entrypoint_exports_the_existing_fastapi_application():
    import main as vercel_entrypoint
    from app.main import app

    assert vercel_entrypoint.app is app


def test_vercel_config_keeps_frontend_routing_inside_fastapi():
    config = json.loads((ROOT / "vercel.json").read_text())
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())

    assert config["framework"] == "fastapi"
    assert "installCommand" not in config
    assert config["functions"]["main.py"]["includeFiles"] == "{frontend/dist/**,backend/app/db_migrations/**}"
    excluded = config["functions"]["main.py"]["excludeFiles"]
    assert "lab-agent/**" in excluded and "LabNexus_Video/**" in excluded
    assert "backend/tests/**" in excluded and "frontend/src/**" in excluded
    assert config["buildCommand"] == "npm ci --prefix frontend && VITE_PROTECTED_PREVIEW=true VITE_PUBLIC_DEMO=\"${PUBLIC_DEMO_ENABLED:-false}\" npm run build --prefix frontend"
    assert pyproject["tool"]["vercel"]["entrypoint"] == "main:app"
    assert pyproject["tool"]["vercel"]["fastapi"]["static"]["cdn"] is False
    assert (ROOT / ".python-version").read_text().strip() == "3.12"
    ignored = (ROOT / ".vercelignore").read_text()
    assert ".env.*" in ignored and "backend/data/" in ignored
    assert "lab-agent/config.json" in ignored and "**/config.local.json" in ignored
    assert "LabNexus_Video/" in ignored and "VIDEO_CONTEXT.md" in ignored


def test_vercel_python_runtime_dependencies_match_supported_manifests():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text())

    def read_requirements(path):
        return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.lstrip().startswith("#")]

    vercel_dependencies = pyproject["project"]["dependencies"]
    root_dependencies = read_requirements(ROOT / "requirements.txt")
    backend_dependencies = read_requirements(ROOT / "backend" / "requirements.txt")

    assert vercel_dependencies == root_dependencies
    assert set(vercel_dependencies).issubset(backend_dependencies)
    assert "fastapi>=0.115,<1.0" in vercel_dependencies
    assert "qrcode[pil]>=7.4,<9" in vercel_dependencies


def test_vercel_deployment_url_is_used_for_qr_base_and_explicit_override_wins(monkeypatch):
    monkeypatch.setenv("VERCEL_URL", "labnexus-preview.vercel.app")
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    vercel_settings = {
        "_env_file": None, "app_env": "production", "demo_mode": True,
        "database_url": "sqlite:////tmp/labnexus-vercel-preview.db",
        "preview_auth_enabled": True, "preview_auth_username": "preview",
        "preview_auth_password": "test-only-password",
    }
    assert Settings(**vercel_settings).app_public_base_url == "https://labnexus-preview.vercel.app"
    assert Settings(**vercel_settings, app_public_base_url="https://labs.example.edu").app_public_base_url == "https://labs.example.edu"


def test_vercel_lifespan_initializes_and_concurrent_initialization_is_idempotent(db_engine):
    app = FastAPI(lifespan=make_lifespan(db_engine, demo_mode=True))

    async def start_runtime():
        async with app.router.lifespan_context(app):
            return True

    assert asyncio.run(start_runtime()) is True

    # Model simultaneous first starts against a shared instance-local SQLite
    # file; startup locking and the demo marker must prevent partial/duplicate rows.
    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(lambda _: initialize_database(db_engine, demo_mode=True), range(8)))

    factory = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        counts = demo_record_counts(session)
    assert counts["users"] == 4
    assert counts["laboratories"] == 3
    assert counts["computers"] == 60
    assert counts["faults"] == 18


def test_vercel_preview_database_setting_is_under_tmp(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "sqlite:////tmp/labnexus-vercel-preview.db")
    settings = Settings(_env_file=None, app_env="production", demo_mode=True,
                        preview_auth_enabled=True, preview_auth_username="preview",
                        preview_auth_password="test-only-password")
    assert settings.database_url == "sqlite:////tmp/labnexus-vercel-preview.db"


def test_vercel_runtime_fails_closed_for_missing_or_unsafe_settings(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    with pytest.raises(ValueError, match="APP_ENV=production"):
        Settings(_env_file=None)
    with pytest.raises(ValueError, match="under /tmp"):
        Settings(_env_file=None, app_env="production", preview_auth_enabled=True,
                 preview_auth_username="preview", preview_auth_password="test-only-password")


def test_vercel_preview_auth_gates_monitoring_directory_and_session_endpoints(api, monkeypatch):
    from app import main as main_module
    from app.routes import monitoring as monitoring_routes
    from app.services import monitoring as monitoring_service

    production = Settings(
        _env_file=None, app_env="production", demo_mode=True,
        database_url="sqlite:////tmp/labnexus-vercel-preview.db",
        preview_auth_enabled=True, preview_auth_username="preview",
        preview_auth_password="test-only-password",
    )
    monkeypatch.setattr(main_module, "settings", production)
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: production)
    monkeypatch.setattr(monitoring_service, "get_settings", lambda: production)
    basic = "Basic " + base64.b64encode(b"preview:test-only-password").decode("ascii")
    protected_paths = [
        ("GET", "/api/monitoring/devices", None),
        ("GET", "/api/monitoring/session", None),
        ("POST", "/api/monitoring/session", {"operator_token": "not-a-real-credential"}),
        ("GET", "/api/monitoring/status", None),
        ("POST", "/api/agent/heartbeat", {}),
    ]

    for method, path, payload in protected_paths:
        public = api(method, path, json=payload) if payload is not None else api(method, path)
        assert public.status_code == 401, (method, path, public.status_code)

        preview = api(method, path, headers={"Authorization": basic}, json=payload) if payload is not None else api(method, path, headers={"Authorization": basic})
        assert preview.status_code == 503, (method, path, preview.status_code, preview.text)
