"""Phase 8B: Render topology simulations and read-only disposable PG checks."""
import os
from secrets import token_hex
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from starlette.requests import Request

from app.db_engine import build_engine
from app.services.cloud_connectivity import probe_cloud_connectivity
from app.services.cloud_deployment import trusted_cloud_transport
from postgres_test_support import disposable_postgres
from test_cloud_deployment import hosted

HOST = "synthetic-pilot.onrender.com"
ORIGIN = f"https://{HOST}"


@pytest.fixture
def render_environment(monkeypatch):
    values = {
        "RENDER": "true", "RENDER_SERVICE_TYPE": "web", "RENDER_CPU_COUNT": "0.1",
        "IS_PULL_REQUEST": "false", "RENDER_EXTERNAL_HOSTNAME": HOST,
        "RENDER_EXTERNAL_URL": ORIGIN,
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return values


def render_settings(**overrides):
    values = dict(app_public_base_url=ORIGIN, cors_origins=ORIGIN,
                  cloud_render_free_ingress=True)
    return hosted(**(values | overrides))


@pytest.mark.parametrize("key,value", [
    ("RENDER", "false"), ("RENDER_SERVICE_TYPE", "pserv"),
    ("RENDER_CPU_COUNT", "0.5"), ("RENDER_CPU_COUNT", "unknown"),
    ("IS_PULL_REQUEST", "true"), ("RENDER_EXTERNAL_HOSTNAME", "other.onrender.com"),
    ("RENDER_EXTERNAL_URL", "https://other.onrender.com"),
])
def test_render_profile_rejects_environment_mismatch(render_environment, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        render_settings()


def test_render_env_markers_alone_never_enable_ingress(render_environment):
    with pytest.raises(ValueError, match="verified trusted ingress"):
        render_settings(cloud_render_free_ingress=False, cloud_hosted_enabled=True)


@pytest.mark.parametrize("overrides", [
    {"cloud_trusted_proxy_cidrs": "192.0.2.10/32"},
    {"cloud_hosted_enabled": True, "cloud_connectivity_diagnostic": True},
    {"cloud_student_enabled": True}, {"cloud_agent_enabled": True},
    {"cloud_connectivity_diagnostic": True, "cloud_render_free_ingress": False},
    {"app_public_base_url": "https://custom.example.invalid", "cors_origins": "https://custom.example.invalid"},
])
def test_render_profile_rejects_conflicting_flags(render_environment, overrides):
    with pytest.raises(ValueError):
        render_settings(**overrides)


def make_request(headers=(), *, host=HOST, scheme="http", peer="192.0.2.10"):
    return Request({"type": "http", "scheme": scheme, "method": "GET",
                    "path": "/api/health", "query_string": b"", "server": ("backend", 10000),
                    "client": (peer, 1234),
                    "headers": [(b"host", host.encode())] + [(k.encode(), v.encode()) for k,v in headers]})


@pytest.mark.parametrize("headers", [
    [],
    [("x-forwarded-proto", "http"), ("x-forwarded-for", "127.0.0.1")],
    [("x-forwarded-host", "evil.invalid"), ("forwarded", "for=127.0.0.1;proto=http")],
    [("x-forwarded-proto", "https"), ("x-forwarded-proto", "http"), ("x-rewrite-url", "/api/admin")],
    [("x-real-ip", "127.0.0.1"), ("x-original-url", "/api/admin")],
])
def test_render_inference_ignores_and_strips_forwarded_assertions(render_environment, headers):
    settings = render_settings(cloud_hosted_enabled=True)
    req = make_request(headers)
    assert trusted_cloud_transport(req, settings)
    assert req.url.scheme == "https"
    assert req.url.hostname == HOST
    assert req.url.path == "/api/health"
    assert req.client.host == "192.0.2.10"
    assert req.scope["headers"] == [(b"host", HOST.encode())]


def test_render_ingress_fails_closed_on_plan_change_or_wrong_host(render_environment, monkeypatch):
    settings = render_settings(cloud_hosted_enabled=True)
    assert not trusted_cloud_transport(make_request(host="evil.invalid"), settings)
    assert not trusted_cloud_transport(make_request([("host", HOST)]), settings)
    assert not trusted_cloud_transport(make_request(scheme="https"), settings)
    assert not trusted_cloud_transport(make_request(peer="not-an-ip"), settings)
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.5")
    assert not trusted_cloud_transport(make_request([("x-forwarded-proto", "https")]), settings)


def test_render_middleware_preserves_origin_and_auth_boundaries(render_environment, monkeypatch):
    # Simulated edge only: never activate a hosted service or connect to a live DB.
    from app import main
    from app.routes import dependencies, health
    settings = render_settings(cloud_hosted_enabled=True)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(dependencies, "get_settings", lambda: settings)
    monkeypatch.setattr(health, "get_settings", lambda: settings)
    monkeypatch.setattr(health, "check_database_connection", lambda: True)
    monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True, raising=False)
    client = TestClient(main.app, base_url=f"http://{HOST}", client=("192.0.2.10", 123))
    spoof = {"X-Forwarded-Proto": "http", "X-Forwarded-For": "127.0.0.1",
             "X-Forwarded-Host": "evil.invalid", "Forwarded": "proto=https"}
    response = client.get("/api/health", headers=spoof)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert client.get("/api/dashboard", headers=spoof).status_code == 401
    assert client.get("/api/health", headers=spoof | {"Origin": "https://evil.invalid"}).status_code == 403
    assert client.get("/api/health", headers=spoof | {"Host": "evil.invalid"}).status_code == 403
    assert client.get("/api/health", headers=spoof | {"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.post("/api/staff/session", headers=spoof, json={}).status_code == 403
    assert client.post("/api/agent/report", headers=spoof, json={}).status_code == 403


def test_startup_diagnostic_is_opt_in_private_and_inactive(render_environment, monkeypatch, caplog):
    from app import main
    settings = render_settings(cloud_connectivity_diagnostic=True)
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "initialize_database", lambda *_a, **_kw: pytest.fail("unexpected migration"))
    monkeypatch.setattr(main, "verify_cloud_database", lambda *_a, **_kw: pytest.fail("unexpected activation"))
    calls = []
    def probe(engine, **target):
        calls.append(target)
        return {"connected": True, "checks_completed": True}
    monkeypatch.setattr(main, "probe_cloud_connectivity", probe)
    with caplog.at_level("INFO", logger="uvicorn.error"):
        with TestClient(main.app, base_url=f"http://{HOST}") as client:
            for path in ("/api/health", "/api/dashboard", "/api/cloud-connectivity", "/"):
                response = client.get(path)
                assert response.status_code == 503
                assert response.json()["error"]["code"] == "cloud_boundary"
                assert "connected" not in response.text
    assert calls == [{"expected_database": "labnexus", "expected_role": "labnexus_runtime"}]
    assert "LabNexus Phase 8B connectivity: connected=true checks_completed=true" in caplog.text
    assert "synthetic:unused" not in caplog.text


def test_connectivity_probe_refuses_sqlite_without_touching_disk(tmp_path):
    path = tmp_path / "uncreated.sqlite3"
    engine = build_engine(f"sqlite:///{path}")
    result = probe_cloud_connectivity(engine, expected_database="labnexus", expected_role="labnexus_runtime")
    assert not any(result.values())
    assert not path.exists()


def test_connectivity_probe_real_pg_roles_empty_schema_and_tls(tmp_path):
    """Actual catalog queries through the disposable loopback TLS test server."""
    role = "labnexus_test_runtime_" + uuid4().hex
    role_password = token_hex(24)
    created = False
    try:
        with disposable_postgres() as owner:
            dbname = owner.url.database
            with owner.begin() as connection:
                connection.exec_driver_sql(f'CREATE ROLE "{role}" LOGIN PASSWORD \'{role_password}\'')
                created = True
                connection.exec_driver_sql(f'REVOKE CREATE, TEMP ON DATABASE "{dbname}" FROM PUBLIC')
                connection.exec_driver_sql(f'GRANT CONNECT ON DATABASE "{dbname}" TO "{role}"')
                connection.exec_driver_sql('REVOKE CREATE ON SCHEMA public FROM PUBLIC')
                connection.exec_driver_sql(f'GRANT USAGE ON SCHEMA public TO "{role}"')
                version = int(connection.scalar(text("SHOW server_version_num")))
            runtime = build_engine(owner.url.set(username=role, password=role_password).render_as_string(hide_password=False))
            try:
                wrong_target = probe_cloud_connectivity(runtime, expected_database="wrong_database", expected_role=role)
                assert wrong_target["configured_verify_full"] and not wrong_target["target_matches"] and not wrong_target["connected"]
                report = probe_cloud_connectivity(runtime, expected_database=dbname, expected_role=role)
                assert report["checks_completed"], report
                assert all(report[key] for key in (
                    "configured_verify_full", "target_matches", "connected", "verified_tls", "read_only",
                    "database_matches", "role_matches", "runtime_restricted", "schema_ready", "no_temp",
                    "database_empty", "no_migration_revision"))
                assert report["postgresql_18"] == (180000 <= version < 190000)
                assert report["postgresql_18_7"] == (version == 180007)
                # Probe neither creates tables nor alters the role.
                with owner.connect() as connection:
                    assert connection.scalar(text("SELECT to_regclass('public.alembic_version') IS NULL"))
                # A nonempty target and excessive runtime privilege are detected.
                with owner.begin() as connection:
                    connection.exec_driver_sql("CREATE TABLE public.synthetic_unrelated (id integer)")
                    connection.exec_driver_sql(f'GRANT CREATE ON SCHEMA public TO "{role}"')
                report = probe_cloud_connectivity(runtime, expected_database=dbname, expected_role=role)
                assert report["checks_completed"]
                assert not report["database_empty"]
                assert not report["runtime_restricted"]
                assert not report["schema_ready"]
                owner_report = probe_cloud_connectivity(owner, expected_database=dbname, expected_role=owner.url.username)
                assert owner_report["checks_completed"] and not owner_report["runtime_restricted"]
                # Bad CA path must fail before catalog queries.
                wrong_ca = build_engine(runtime.url.update_query_dict(
                    {"sslrootcert": str(tmp_path / "missing-test-root.pem")}).render_as_string(hide_password=False))
                bad = probe_cloud_connectivity(wrong_ca, expected_database=dbname, expected_role=role)
                assert bad["configured_verify_full"] and not bad["connected"] and not bad["checks_completed"]
                # Our disposable TLS certificate has 127.0.0.1 as its SAN.
                # A different hostname cannot be accepted.
                if os.environ.get("LABNEXUS_TEST_HOSTNAME_MISMATCH") == "true":
                    wrong_host = build_engine(runtime.url.set(host="localhost").render_as_string(hide_password=False))
                    bad = probe_cloud_connectivity(wrong_host, expected_database=dbname, expected_role=role)
                    assert bad["configured_verify_full"] and not bad["connected"] and not bad["checks_completed"]
            finally:
                runtime.dispose()
    finally:
        if created:
            admin = build_engine(os.environ["LABNEXUS_TEST_POSTGRES_URL"])
            try:
                with admin.begin() as connection:
                    connection.exec_driver_sql(f'DROP ROLE "{role}"')
            finally:
                admin.dispose()
