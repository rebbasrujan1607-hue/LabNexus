"""Synthetic service metadata only. No hosted connection or live credentials."""
import secrets
import time

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.config import PILOT_HOST, PILOT_ORIGIN, Settings
from app.services.cloud_deployment import trusted_cloud_transport
from app.services.signed_gateway import GATEWAY_PATH

META = dict(RENDER="true", RENDER_SERVICE_TYPE="web", IS_PULL_REQUEST="false",
            RENDER_EXTERNAL_HOSTNAME=PILOT_HOST, RENDER_EXTERNAL_URL=PILOT_ORIGIN)


@pytest.fixture
def provider(monkeypatch):
    for name, value in META.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("RENDER_CPU_COUNT", raising=False)


def pilot(active=True, **changes):
    values = dict(app_mode="cloud", app_env="production", demo_mode=False,
                  cloud_render_direct_pilot=True, cloud_hosted_enabled=active, cloud_isolated_test=False,
                  cloud_pilot_until=int(time.time()) + 600 if active else 0,
                  cloud_rate_limit_secret=secrets.token_hex(32), app_public_base_url=PILOT_ORIGIN,
                  cors_origins=PILOT_ORIGIN,
                  database_url=f"postgresql://labnexus_runtime:{secrets.token_hex(16)}@"
                               "ep-falling-hill-brrpx5ui.test.neon.tech/"
                               "labnexus?sslmode=verify-full&sslrootcert=system&channel_binding=require")
    return Settings(_env_file=None, **(values | changes))


def test_disabled_by_default(provider):
    assert not Settings.model_fields["cloud_render_direct_pilot"].default
    assert not pilot(False).pilot_window_open()
    with pytest.raises(ValueError):
        pilot(cloud_render_direct_pilot=False, cloud_pilot_until=0)


@pytest.mark.parametrize("key", META)
@pytest.mark.parametrize("replacement", [None, "unexpected"])
def test_provider_consistency(provider, monkeypatch, key, replacement):
    if replacement is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, replacement)
    with pytest.raises(ValueError):
        pilot()


@pytest.mark.parametrize("changes", [
    dict(cloud_pilot_until=0), dict(cloud_pilot_until=1), dict(cloud_pilot_until=2**40),
    dict(app_mode="local"), dict(app_mode="demo"), dict(cloud_isolated_test=True),
    dict(app_env="development"), dict(cloud_render_free_ingress=True),
    dict(cloud_signed_gateway_enabled=True), dict(cloud_trusted_proxy_cidrs="192.0.2.1/32"),
    dict(cloud_connectivity_diagnostic=True), dict(cloud_render_unverified_plan_diagnostic=True),
    dict(cors_origins=PILOT_ORIGIN + ",https://other.invalid"),
    dict(app_public_base_url="http://" + PILOT_HOST), dict(ai_provider="groq"),
    dict(public_demo_enabled=True), dict(preview_auth_enabled=True),
])
def test_exclusive_profile(provider, changes):
    with pytest.raises(ValueError):
        pilot(**changes)


def test_pilot_window_is_limited_to_seven_days(provider, monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 1000.0)
    assert pilot(cloud_pilot_until=605800).pilot_window_open()
    with pytest.raises(ValueError, match="within the next seven days"):
        pilot(cloud_pilot_until=605801)


@pytest.mark.parametrize("key", ["labnexus_runtime", "/labnexus?", "ep-falling-hill-brrpx5ui",
                                 "verify-full", "system", "require"])
def test_runtime_target(provider, key):
    with pytest.raises(ValueError):
        pilot(database_url=pilot().database_url.replace(key, "other"))


def test_edge_http_hop(provider, monkeypatch):
    monkeypatch.setenv("RENDER_CPU_COUNT", "9")
    settings = pilot()
    req = Request(dict(type="http", scheme="http", path="/api/health", client=("192.0.2.1", 2),
                       headers=[(b"host", PILOT_HOST.encode()), (b"forwarded", b"proto=http"),
                                (b"x-forwarded-host", b"evil.invalid"), (b"x-forwarded-for", b"127.0.0.1"),
                                (b"cf-connecting-ip", b"127.0.0.1"), (b"x-demo-actor-id", b"1")]))
    assert trusted_cloud_transport(req, settings)
    assert req.scope["scheme"] == "https" and req.client.host == "192.0.2.1"
    assert dict(req.headers) == {"host": PILOT_HOST}
    monkeypatch.delenv("RENDER")
    assert not trusted_cloud_transport(req, settings)


@pytest.mark.parametrize("enabled", [False, True])
def test_read_only_preflight_required(provider, monkeypatch, enabled):
    from app import main
    config = pilot(enabled)
    monkeypatch.setattr(main, "get_settings", lambda: config)

    def fail(engine, *, direct_pilot):
        assert direct_pilot
        raise RuntimeError("private canary")

    monkeypatch.setattr(main, "verify_cloud_database", fail)
    with pytest.raises(RuntimeError, match="Pilot database readiness failed") as error:
        with TestClient(main.app):
            pytest.fail("failed preflight opened pilot")
    assert "canary" not in str(error.value)


def test_boundary(provider, monkeypatch):
    from app import main
    from app.routes import health
    config = pilot(False)
    for module in (main, health):
        monkeypatch.setattr(module, "get_settings", lambda: config)
    monkeypatch.setattr(health, "check_database_connection", lambda: True)
    monkeypatch.setattr(main, "verify_cloud_database", lambda engine, **kw: None)
    with TestClient(main.app, base_url=PILOT_ORIGIN) as c:
        assert c.get("/api/health").status_code == 503
    config = pilot()
    with TestClient(main.app, base_url="http://" + PILOT_HOST) as c:
        response = c.get("/api/health", headers={"X-Forwarded-Proto": "http"})
        assert response.status_code == 200
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["strict-transport-security"]
        for headers in ({"Host": "evil.invalid", "X-Forwarded-Host": PILOT_HOST},
                        [("host", PILOT_HOST)] * 2, {"Origin": "https://other.invalid"},
                        {"X-LabNexus-Ingress-Mac": "invalid"}):
            assert c.get("/api/health", headers=headers).status_code == 403
        assert c.post(GATEWAY_PATH, headers={"Origin": PILOT_ORIGIN}).status_code == 403
        assert c.post("/api/staff/session", content=b"x"*65537,
                      headers={"Origin": PILOT_ORIGIN}).status_code == 413
        assert c.post("/api/agent/report").status_code == 403
        monkeypatch.setattr(config, "cloud_pilot_until", 1)
        assert c.get("/api/health").status_code == 503


@pytest.mark.parametrize("name", ["PGSERVICE", "PGOPTIONS", "PGHOSTADDR", "PGPORT", "PGSERVICEFILE"])
def test_libpq_overrides_denied(provider, monkeypatch, name):
    monkeypatch.setenv(name, "unexpected")
    with pytest.raises(ValueError, match="restricted Neon"):
        pilot()


def test_disposable_owner_cannot_pass_direct_preflight():
    from app.services.cloud_deployment import verify_cloud_database
    from postgres_test_support import disposable_postgres
    with disposable_postgres() as engine:
        with pytest.raises(RuntimeError, match="identity or privileges"):
            verify_cloud_database(engine, direct_pilot=True)
