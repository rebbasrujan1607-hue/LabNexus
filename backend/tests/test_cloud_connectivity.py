"""Phase 8B: Render topology simulations and read-only disposable PG checks."""
import json
import logging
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


def ingress_record(caplog):
    records = [record for record in caplog.records
               if record.getMessage().startswith("LabNexus Phase 8B.2 ingress: ")]
    assert len(records) == 1
    return json.loads(records[0].getMessage().split(": ", 1)[1])


@pytest.mark.parametrize("key", [
    "RENDER", "RENDER_SERVICE_TYPE", "IS_PULL_REQUEST", "RENDER_CPU_COUNT",
    "RENDER_EXTERNAL_HOSTNAME", "RENDER_EXTERNAL_URL",
])
@pytest.mark.parametrize("value,status", [(None, "missing"), ("", "empty")])
def test_render_metadata_missing_and_empty(render_environment, monkeypatch, caplog, key, value, status):
    if value is None:
        monkeypatch.delenv(key)
    else:
        monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        render_settings()
    report = ingress_record(caplog)
    assert report["matches"] is False
    assert report["metadata"][key] == status
    assert {name for name, passed in report["checks"].items() if not passed} == {key}


@pytest.mark.parametrize("key,value,status", [
    ("RENDER", "false", "unexpected:false"),
    ("RENDER", "TRUE", "malformed_or_undocumented"),
    ("RENDER_SERVICE_TYPE", "pserv", "unexpected:pserv"),
    ("RENDER_SERVICE_TYPE", "docker", "malformed_or_undocumented"),
    ("IS_PULL_REQUEST", "true", "unexpected:true"),
    ("IS_PULL_REQUEST", "0", "malformed_or_undocumented"),
    ("RENDER_CPU_COUNT", "1", "unexpected:1"),
    ("RENDER_CPU_COUNT", "0.5", "unexpected:0.5"),
    ("RENDER_CPU_COUNT", "0.2", "unexpected_numeric"),
    ("RENDER_CPU_COUNT", "NaN", "malformed"),
    ("RENDER_CPU_COUNT", "sNaN", "malformed"),
    ("RENDER_CPU_COUNT", " 0.1", "malformed"),
    ("RENDER_CPU_COUNT", "0.1e0", "malformed"),
    ("RENDER_CPU_COUNT", "0." + "0" * 40 + "1", "malformed"),
    ("RENDER_EXTERNAL_HOSTNAME", "other.onrender.com", "unexpected"),
    ("RENDER_EXTERNAL_HOSTNAME", "https://synthetic-pilot.onrender.com", "malformed_or_noncanonical"),
    ("RENDER_EXTERNAL_URL", "https://other.onrender.com", "unexpected"),
    ("RENDER_EXTERNAL_URL", "http://synthetic-pilot.onrender.com", "malformed_or_noncanonical"),
    ("RENDER_EXTERNAL_URL", ORIGIN + "/", "malformed_or_noncanonical"),
])
def test_render_metadata_statuses(render_environment, monkeypatch, caplog, key, value, status):
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        render_settings()
    report = ingress_record(caplog)
    assert report["matches"] is False and not report["checks"][key]
    assert report["metadata"][key] == status


@pytest.mark.parametrize("cpu", ["0.1", "0.10"])
def test_render_metadata_valid_startup(render_environment, monkeypatch, caplog, cpu):
    monkeypatch.setenv("RENDER_CPU_COUNT", cpu)
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        settings = render_settings()
        # A request-time check uses precisely the same predicates but does
        # not emit a second report.
        assert settings.render_free_metadata_matches
    report = ingress_record(caplog)
    assert report["matches"] is False
    assert report["metadata_matches"] is True
    assert report["active_ingress_verified"] is False
    assert all(report["checks"].values())
    assert set(report["metadata"]) == set(render_environment)
    assert set(report["metadata"].values()) == {"match"}


def test_render_reports_all_failures_before_other_validation_error(render_environment, monkeypatch, caplog):
    monkeypatch.delenv("RENDER_CPU_COUNT")
    monkeypatch.setenv("IS_PULL_REQUEST", "true")
    with pytest.raises(ValueError, match="cannot be combined with trusted proxy CIDRs"):
        render_settings(cloud_trusted_proxy_cidrs="192.0.2.10/32",
                        cors_origins="https://other.onrender.com")
    report = ingress_record(caplog)
    assert not report["matches"]
    assert {name for name, passed in report["checks"].items() if not passed} == {
        "no_trusted_proxy_cidrs", "matching_cors_origin", "RENDER_CPU_COUNT", "IS_PULL_REQUEST"}
    assert report["metadata"]["RENDER_CPU_COUNT"] == "missing"
    assert report["metadata"]["IS_PULL_REQUEST"] == "unexpected:true"


@pytest.mark.parametrize("origin,failed_check", [
    ("https://custom.example.invalid", "canonical_render_hostname"),
    (ORIGIN + ":443", "canonical_https_origin"),
])
def test_render_report_rejects_noncanonical_configured_origin(render_environment, caplog, origin, failed_check):
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        render_settings(app_public_base_url=origin, cors_origins=origin)
    report = ingress_record(caplog)
    assert not report["matches"] and not report["checks"][failed_check]
    assert report["checks"]["matching_cors_origin"]
    assert origin not in caplog.text


def test_render_sanitized_diagnostic_never_logs_arbitrary_metadata(render_environment, monkeypatch, caplog):
    canary = "credential-canary-" + token_hex(12)
    for key in render_environment:
        monkeypatch.setenv(key, canary)
    monkeypatch.setenv("RENDER", canary + "\nINJECTED_LOG_LINE")
    # These two strings match the provider hostname/URL pattern but still
    # must not be logged: syntax is not evidence that input is non-sensitive.
    monkeypatch.setenv("RENDER_EXTERNAL_HOSTNAME", canary + ".onrender.com")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://" + canary + ".onrender.com")
    monkeypatch.setenv("UNRELATED_PRIVATE_TOKEN", canary)
    with pytest.raises(ValueError, match="Render Free ingress requires") as exc:
        render_settings(
            database_url=f"postgresql://synthetic:{canary}@example.invalid/pilot?sslmode=verify-full&sslrootcert=system",
            cloud_rate_limit_secret=canary,
        )
    report = ingress_record(caplog)
    assert set(report["metadata"]) == set(render_environment)
    assert not report["matches"]
    assert report["metadata"]["RENDER_EXTERNAL_HOSTNAME"] == "unexpected"
    assert report["metadata"]["RENDER_EXTERNAL_URL"] == "unexpected"
    assert canary not in caplog.text and canary not in str(exc.value)
    assert "INJECTED_LOG_LINE" not in caplog.text
    assert "UNRELATED_PRIVATE_TOKEN" not in caplog.text
    assert "postgresql://" not in caplog.text
    assert "example.invalid" not in caplog.text


def test_ingress_report_not_emitted_without_explicit_opt_in(render_environment, caplog):
    with caplog.at_level(logging.INFO, logger="uvicorn.error"):
        hosted()
    assert not any("Phase 8B.2 ingress" in record.getMessage() for record in caplog.records)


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


@pytest.mark.parametrize("cpu", ["0.1", "0.10", "0.2", "0.5", "NaN"])
def test_cpu_metadata_never_authorizes_active_render_startup(render_environment, monkeypatch, cpu):
    monkeypatch.setenv("RENDER_CPU_COUNT", cpu)
    with pytest.raises(ValueError, match="Render Free"):
        render_settings(cloud_hosted_enabled=True)


@pytest.mark.parametrize("headers", [
    [],
    [("x-forwarded-proto", "https"), ("x-forwarded-for", "127.0.0.1")],
    [("x-forwarded-host", "evil.invalid"), ("forwarded", "for=127.0.0.1;proto=https")],
    [("x-forwarded-proto", "https"), ("x-forwarded-proto", "http"), ("x-rewrite-url", "/api/admin")],
    [("x-real-ip", "127.0.0.1"), ("x-original-url", "/api/admin")],
])
def test_render_rejects_even_corrupted_activation_with_matching_cpu(render_environment, headers):
    settings = render_settings().model_copy(update={"cloud_hosted_enabled": True})
    req = make_request(headers)
    original = list(req.scope["headers"])
    assert not trusted_cloud_transport(req, settings)
    assert req.scope["scheme"] == "http"
    assert req.scope["headers"] == original


def test_render_middleware_denies_all_requests_even_with_stale_readiness(render_environment, monkeypatch):
    # Configuration and startup checks are not the only security boundary.
    from app import main
    settings = render_settings().model_copy(update={"cloud_hosted_enabled": True})
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True, raising=False)
    client = TestClient(main.app, base_url=f"http://{HOST}", client=("192.0.2.10", 123))
    spoof = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "127.0.0.1",
             "X-Forwarded-Host": HOST, "Forwarded": "proto=https"}
    for method, path in (("GET", "/api/health"), ("GET", "/api/dashboard"),
                         ("POST", "/api/staff/session"), ("POST", "/api/agent/report")):
        assert client.request(method, path, headers=spoof).status_code == 403
    for headers in (spoof | {"Host": "evil.invalid"}, spoof | {"Origin": "https://evil.invalid"}):
        assert client.get("/api/health", headers=headers).status_code == 403


def test_render_lifespan_rejects_corrupted_activation_before_database(render_environment, monkeypatch):
    from app import main
    settings = render_settings().model_copy(update={"cloud_hosted_enabled": True})
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "verify_cloud_database", lambda *_a, **_kw: pytest.fail("unexpected DB check"))
    with pytest.raises(RuntimeError, match="active ingress is unverified"):
        with TestClient(main.app):
            pytest.fail("unexpected startup")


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


def quarantined_settings(**overrides):
    config = dict(cloud_render_unverified_plan_diagnostic=True, cloud_connectivity_diagnostic=True)
    return render_settings(**(config | overrides))


def test_unverified_cpu_only_allows_explicit_outbound_diagnostic(render_environment, monkeypatch, caplog):
    # Synthetic representative of the actual classification, not a claimed
    # observation of its unknown numeric value.
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.2")
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        render_settings(cloud_connectivity_diagnostic=True)
    caplog.clear()
    settings = quarantined_settings()
    report = ingress_record(caplog)
    assert report["diagnostic_only_candidate"] is True
    assert report["inactive_quarantine_candidate"] is True
    assert report["active_ingress_verified"] is False
    assert report["matches"] is False
    assert report["metadata"]["RENDER_CPU_COUNT"] == "unexpected_numeric"
    assert {name for name, passed in report["checks"].items() if not passed} == {
        "RENDER_CPU_COUNT", "not_unverified_plan_diagnostic"}
    assert not settings.render_free_metadata_matches
    assert not settings.cloud_hosted_enabled and not settings.cloud_agent_enabled and not settings.cloud_student_enabled
    assert not trusted_cloud_transport(make_request([("x-forwarded-proto", "https")]), settings)
    # Even a later metadata correction cannot confer trust on quarantine.
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.1")
    corrupted = settings.model_copy(update={"cloud_hosted_enabled": True})
    assert not corrupted.render_free_metadata_matches
    req = make_request([("x-forwarded-proto", "https")])
    assert not trusted_cloud_transport(req, corrupted)
    assert req.scope["scheme"] == "http"


@pytest.mark.parametrize("value", [None, "", "NaN", "0", "0.5", "0.50", "1", "2", "4", "8", "16", "32"])
def test_quarantine_rejects_other_cpu_classifications(render_environment, monkeypatch, caplog, value):
    if value is None:
        monkeypatch.delenv("RENDER_CPU_COUNT")
    else:
        monkeypatch.setenv("RENDER_CPU_COUNT", value)
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        quarantined_settings()
    report = ingress_record(caplog)
    assert not report["matches"] and not report["diagnostic_only_candidate"]


@pytest.mark.parametrize("key,value", [
    ("RENDER", "false"), ("IS_PULL_REQUEST", "true"),
    ("RENDER_SERVICE_TYPE", "pserv"), ("RENDER_EXTERNAL_HOSTNAME", "other.onrender.com"),
    ("RENDER_EXTERNAL_URL", "https://other.onrender.com"),
])
def test_quarantine_cannot_mask_other_metadata_failure(render_environment, monkeypatch, caplog, key, value):
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.2")
    monkeypatch.setenv(key, value)
    with pytest.raises(ValueError, match="Render Free ingress requires"):
        quarantined_settings()
    report = ingress_record(caplog)
    assert not report["matches"] and not report["diagnostic_only_candidate"]
    assert not report["checks"][key]


@pytest.mark.parametrize("overrides", [
    {"cloud_hosted_enabled": True},
    {"cloud_agent_enabled": True},
    {"cloud_student_enabled": True},
    {"cloud_render_free_ingress": False},
    {"cloud_trusted_proxy_cidrs": "192.0.2.10/32"},
    {"cloud_isolated_test": True},
    {"app_mode": "local"},
    {"app_mode": "demo"},
    {"demo_mode": True},
    {"public_demo_enabled": True},
    {"preview_auth_enabled": True},
    {"ai_provider": "groq"},
    {"database_url": "sqlite:///:memory:"},
    {"cors_origins": "https://other.onrender.com"},
])
def test_quarantine_rejects_incompatible_profile(render_environment, monkeypatch, overrides):
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.2")
    with pytest.raises(ValueError):
        quarantined_settings(**overrides)


def test_quarantine_probe_once_and_never_routes_requests(render_environment, monkeypatch, caplog):
    from app import main
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.2")
    settings = quarantined_settings()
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
            assert not main.app.state.hosted_cloud_ready
            # Fail closed even if readiness were incorrectly set by unrelated code.
            monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True)
            for method, path in (("GET", "/api/health"), ("GET", "/api/dashboard"),
                                 ("GET", "/api/staff/session"), ("GET", "/api/complaints"),
                                 ("POST", "/api/staff/session"), ("POST", "/api/agent/report"),
                                 ("POST", "/api/complaints"), ("GET", "/api/cloud-connectivity"),
                                 ("GET", "/")):
                response = client.request(method, path, headers={
                    "X-Forwarded-Proto": "https", "X-Forwarded-For": "127.0.0.1",
                })
                assert response.status_code == 503
                assert response.json()["error"]["code"] == "cloud_boundary"
                assert response.headers["Cache-Control"] == "private, no-store"
                assert "connected" not in response.text
    assert calls == [{"expected_database": "labnexus", "expected_role": "labnexus_runtime"}]
    assert "LabNexus Phase 8B connectivity: connected=true checks_completed=true" in caplog.text


@pytest.mark.parametrize("cpu", ["0.2", "0.1"])
def test_parked_quarantine_never_probes_or_accesses_db(render_environment, monkeypatch, caplog, cpu):
    from app import main
    monkeypatch.setenv("RENDER_CPU_COUNT", cpu)
    settings = quarantined_settings(cloud_connectivity_diagnostic=False)
    report = ingress_record(caplog)
    assert report["inactive_quarantine_candidate"] and not report["diagnostic_only_candidate"]
    assert not report["matches"] and not report["active_ingress_verified"]
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "initialize_database", lambda *_a, **_kw: pytest.fail("unexpected migration"))
    monkeypatch.setattr(main, "verify_cloud_database", lambda *_a, **_kw: pytest.fail("unexpected DB connection"))
    monkeypatch.setattr(main, "probe_cloud_connectivity", lambda *_a, **_kw: pytest.fail("unexpected probe"))
    with TestClient(main.app, base_url=f"http://{HOST}") as client:
        assert not main.app.state.hosted_cloud_ready
        monkeypatch.setattr(main.app.state, "hosted_cloud_ready", True)
        for method, path in (("GET", "/api/health"), ("GET", "/"), ("GET", "/api/dashboard"),
                             ("POST", "/api/staff/session"), ("POST", "/api/agent/report"),
                             ("POST", "/api/complaints")):
            result = client.request(method, path, headers={"X-Forwarded-Proto": "https"})
            assert result.status_code == 503
            assert result.json()["error"]["code"] == "cloud_boundary"
            assert result.headers["Cache-Control"] == "private, no-store"
    assert "Phase 8B connectivity:" not in caplog.text


def test_quarantine_lifespan_rejects_corrupted_activation(render_environment, monkeypatch):
    from app import main
    monkeypatch.setenv("RENDER_CPU_COUNT", "0.2")
    settings = quarantined_settings().model_copy(update={"cloud_hosted_enabled": True})
    monkeypatch.setattr(main, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "initialize_database", lambda *_a, **_kw: pytest.fail("unexpected migration"))
    monkeypatch.setattr(main, "verify_cloud_database", lambda *_a, **_kw: pytest.fail("unexpected activation"))
    monkeypatch.setattr(main, "probe_cloud_connectivity", lambda *_a, **_kw: pytest.fail("unexpected probe"))
    with pytest.raises(RuntimeError, match="cannot activate hosted access"):
        with TestClient(main.app):
            pytest.fail("unexpected startup")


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
