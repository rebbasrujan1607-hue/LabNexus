"""Phase 7 preflight and ingress tests; no provider or institutional data."""
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.config import Settings
from app.db_migrations.runner import initialize_engine
from app.services.cloud_access import provision_initial_admin
from app.services.cloud_deployment import trusted_cloud_transport, verify_cloud_database
from postgres_test_support import disposable_postgres


def hosted(**overrides):
    values = dict(app_mode="cloud", app_env="production", demo_mode=False,
                  database_url="postgresql://synthetic:unused@example.invalid/pilot?sslmode=verify-full&sslrootcert=system",
                  app_public_base_url="https://pilot.example.invalid",
                  cors_origins="https://pilot.example.invalid",
                  cloud_rate_limit_secret="synthetic" * 5)
    return Settings(_env_file=None, **(values | overrides))


def request(peer="192.0.2.10", **headers):
    values = {"host": "pilot.example.invalid", "x-forwarded-proto": "https",
              "x-forwarded-for": "198.51.100.1"} | headers
    return Request({"type": "http", "scheme": "http", "method": "GET",
                    "path": "/api/health", "query_string": b"", "server": ("backend", 10000),
                    "client": (peer, 1234),
                    "headers": [(key.encode(), value.encode()) for key, value in values.items()]})


def test_preparation_is_inactive_and_no_database_startup(monkeypatch):
    from app import main
    settings = hosted()
    assert settings.is_hosted_cloud and not settings.cloud_hosted_enabled
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "initialize_database", lambda *_a, **_k: pytest.fail("unexpected migration"))
    monkeypatch.setattr(main, "verify_cloud_database", lambda *_a, **_k: pytest.fail("unexpected DB connection"))
    with TestClient(main.app, base_url=settings.app_public_base_url) as client:
        for path in ("/", "/api/health", "/api/dashboard", "/api/agent/report"):
            response = client.get(path)
            assert response.status_code == 503
            assert "no-store" in response.headers["cache-control"]


@pytest.mark.parametrize("overrides", [
    {"cloud_hosted_enabled": True},
    {"cloud_trusted_proxy_cidrs": "0.0.0.0/0"},
    {"cloud_agent_enabled": True},
    {"cloud_isolated_test": True},
    {"database_url": "postgresql://u:p@example.invalid/db?sslmode=require&sslrootcert=system"},
    {"database_url": "postgresql://u:p@example.invalid/db?sslmode=verify-full"},
    {"database_url": "postgresql://u:p@127.0.0.1/db?sslmode=verify-full&sslrootcert=system"},
    {"database_url": "postgresql://u:p@ep-pooler.example.invalid/db?sslmode=verify-full&sslrootcert=system"},
    {"app_public_base_url": "http://pilot.example.invalid"},
    {"cors_origins": "*"},
    {"preview_auth_enabled": True},
    {"groq_troubleshooting_enabled": True},
])
def test_invalid_hosted_config(overrides):
    with pytest.raises(ValueError):
        hosted(**overrides)


@pytest.mark.parametrize("peer,headers", [
    ("198.51.100.1", {}), ("192.0.2.10", {"x-forwarded-proto": "http"}),
    ("192.0.2.10", {"x-forwarded-proto": "https,http"}),
    ("192.0.2.10", {"forwarded": "proto=https"}),
    ("192.0.2.10", {"x-forwarded-host": "attacker.invalid"}),
    ("192.0.2.10", {"x-forwarded-for": "not-an-ip"}),
    ("192.0.2.10", {"host": "attacker.invalid"}),
    ("192.0.2.10", {"x-original-url": "/api/dashboard"}),
])
def test_untrusted_ingress(peer, headers):
    settings = hosted(cloud_hosted_enabled=True, cloud_trusted_proxy_cidrs="192.0.2.10/32")
    assert not trusted_cloud_transport(request(peer, **headers), settings)


def test_validated_ingress_changes_only_scheme():
    settings = hosted(cloud_hosted_enabled=True, cloud_trusted_proxy_cidrs="192.0.2.10/32")
    req = request()
    assert trusted_cloud_transport(req, settings)
    assert req.url.scheme == "https"
    assert req.client.host == "192.0.2.10"  # forwarded address never becomes identity


def test_readiness_migrations_and_admin_real_postgres():
    with disposable_postgres() as engine:
        with pytest.raises(RuntimeError, match="migrations"):
            verify_cloud_database(engine)
        initialize_engine(engine, hosted_cloud=True)
        initialize_engine(engine, hosted_cloud=True)
        verify_cloud_database(engine, require_admin=False)
        with pytest.raises(RuntimeError, match="administrator"):
            verify_cloud_database(engine)
        with Session(engine) as db, db.begin():
            provision_initial_admin(db, "synthetic-phase7", "synthetic only passphrase")
        verify_cloud_database(engine)
        # Simulate an unrecognized database revision in a disposable DB.
        with engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='unknown_revision'"))
        with pytest.raises(RuntimeError, match="migrations"):
            verify_cloud_database(engine)
        with pytest.raises(Exception):
            initialize_engine(engine, hosted_cloud=True)
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "unknown_revision"


def test_migration_rejects_unversioned_populated_database():
    with disposable_postgres() as engine:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE unrelated (id integer PRIMARY KEY)"))
            connection.execute(text("INSERT INTO unrelated VALUES (1)"))
        with pytest.raises(RuntimeError, match="unversioned"):
            initialize_engine(engine, hosted_cloud=True)
        with engine.connect() as connection:
            assert inspect(connection).get_table_names() == ["unrelated"]
            assert connection.scalar(text("SELECT id FROM unrelated")) == 1


def test_startup_activation_requires_successful_preflight(monkeypatch):
    from app import main
    settings = hosted(cloud_hosted_enabled=True, cloud_trusted_proxy_cidrs="192.0.2.10/32")
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "initialize_database", lambda *_a, **_k: pytest.fail("unexpected migration"))
    def fail(_engine):
        raise RuntimeError("synthetic preflight failure")
    monkeypatch.setattr(main, "verify_cloud_database", fail)
    with pytest.raises(RuntimeError, match="readiness check failed"):
        with TestClient(main.app):
            pytest.fail("Hosted startup succeeded without preflight")


def test_hosted_middleware_rejects_spoofed_proxy_and_accepts_validated_scope(monkeypatch):
    from app import main
    from app.routes import health
    settings = hosted(cloud_hosted_enabled=True, cloud_trusted_proxy_cidrs="192.0.2.10/32")
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(health, "get_settings", lambda: settings)
    monkeypatch.setattr(health, "check_database_connection", lambda: True)
    # ASGI-only simulation of the post-startup gate. No real hosted activation.
    monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True, raising=False)
    with_proxy = TestClient(main.app, base_url="http://pilot.example.invalid", client=("192.0.2.10", 123))
    headers = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "198.51.100.1"}
    response = with_proxy.get("/api/health", headers=headers)
    assert response.status_code == 200 and response.json()["runtime_mode"] == "cloud"
    assert "no-store" in response.headers["cache-control"]
    assert with_proxy.get("/api/health").status_code == 403
    untrusted = TestClient(main.app, base_url="http://pilot.example.invalid", client=("198.51.100.1", 123))
    assert untrusted.get("/api/health", headers=headers).status_code == 403



def test_argon2_memory_concurrency_is_bounded(monkeypatch):
    from fastapi import HTTPException
    from app.services import cloud_access
    class NoCapacity:
        def acquire(self, *, timeout):
            assert timeout == 2
            return False
        def release(self):
            pytest.fail("unacquired permit released")
    monkeypatch.setattr(cloud_access, "_password_slots", NoCapacity())
    monkeypatch.setattr(cloud_access, "_hasher", lambda: pytest.fail("hash attempted without permit"))
    for fn in (lambda: cloud_access.cloud_password_hash("synthetic password only"),
               lambda: cloud_access.cloud_password_valid("synthetic password only", "$argon2id$synthetic")):
        with pytest.raises(HTTPException) as rejected:
            fn()
        assert rejected.value.status_code == 503
        assert rejected.value.headers["Retry-After"] == "3"
