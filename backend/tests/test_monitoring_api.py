from datetime import datetime, timedelta, timezone
from hashlib import sha256
import asyncio

import pytest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from app.config import Settings
from app.models import AgentCredential, Computer, Diagnostic, Laboratory, MonitoringOperatorSession
from app.models.base import utc_now
from app.routes import monitoring as monitoring_routes
from app.database import create_database_engine, initialize_database
from app.models.base import Base
from app.services.monitoring import require_local_device_directory, resource_metric_data
from app.services import monitoring as monitoring_service


def create_pilot_computer(db_session, code="DEV-MAC-TEST"):
    lab = Laboratory(lab_code="PILOT-TEST", name="Isolated Monitoring Pilot", location="Temporary test", is_demo=False)
    db_session.add(lab)
    db_session.flush()
    computer = Computer(lab_id=lab.id, pc_code=code, status="unchecked", is_demo=False)
    db_session.add(computer)
    db_session.flush()
    raw = "unit-test-agent-token"
    credential = AgentCredential(computer_id=computer.id, token_hash=sha256(raw.encode()).hexdigest(), is_active=True)
    db_session.add(credential)
    db_session.commit()
    return computer, raw


def diagnostic_payload(names=None):
    return {"diagnostics": [{"check_name": name, "check_category": "system", "result": "passed", "measured_value": 10,
                            "details": "isolated test observation", "checked_at": datetime.now(timezone.utc).isoformat()}
                            for name in (names or ["cpu_usage", "ram_usage", "disk_space", "network_connected"])]}


def test_agent_auth_and_identity_bound_to_registered_computer(api, db_session):
    computer, token = create_pilot_computer(db_session)
    denied = api("POST", "/api/agent/heartbeat", json={})
    assert denied.status_code == 401
    accepted = api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={"operating_system": "Test OS"})
    assert accepted.status_code == 200
    assert accepted.json()["computer_id"] == computer.id
    assert db_session.get(Computer, computer.id).last_seen_at is not None


def test_diagnostic_ingestion_is_real_append_only_data(api, db_session):
    computer, token = create_pilot_computer(db_session)
    response = api("POST", "/api/agent/diagnostics", headers={"Authorization": f"Bearer {token}"}, json=diagnostic_payload())
    assert response.status_code == 200, response.text
    assert response.json()["accepted"] == 4
    rows = db_session.query(Diagnostic).filter_by(computer_id=computer.id).all()
    assert len(rows) == 4
    assert all(row.data_source == "agent" and not row.is_demo for row in rows)
    assert db_session.get(Computer, computer.id).status == "healthy"


def test_structured_resource_metadata_round_trips_and_connection_is_separate(api, db_session, monkeypatch):
    computer, token = create_pilot_computer(db_session)
    api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={"operating_system": "macOS"})
    measurements = [
        {"check_name": "cpu_usage", "check_category": "system", "result": "passed", "measured_value": 41,
         "metric_data": {"utilization_percent": 41, "warning_threshold": 82}, "checked_at": datetime.now(timezone.utc).isoformat()},
        {"check_name": "ram_usage", "check_category": "system", "result": "warning", "measured_value": 78,
         "metric_data": {"utilization_percent": 78, "warning_threshold": 83, "total_bytes": 16_000, "used_bytes": 12_480, "available_bytes": 3_520}, "checked_at": datetime.now(timezone.utc).isoformat()},
        {"check_name": "disk_space", "check_category": "system", "result": "passed", "measured_value": 54,
         "details": "Root volume raw measure", "metric_data": {"utilization_percent": 54, "warning_threshold": 91, "total_bytes": 100_000, "used_bytes": 54_000, "free_bytes": 46_000, "scope": "root_volume"}, "checked_at": datetime.now(timezone.utc).isoformat()},
        {"check_name": "network_connected", "check_category": "network", "result": "passed", "measured_value": None,
         "details": "isolated test network measurement", "checked_at": datetime.now(timezone.utc).isoformat()},
    ]
    sent = api("POST", "/api/agent/diagnostics", headers={"Authorization": f"Bearer {token}"}, json={"diagnostics": measurements})
    assert sent.status_code == 200, sent.text
    assert db_session.get(Computer, computer.id).status == "attention"

    settings = Settings(_env_file=None, monitoring_operator_token="operator-test")
    from app.routes import monitoring as monitoring_routes
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    response = api("GET", "/api/monitoring/status", headers={"Authorization": "Bearer operator-test"})
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["connection_status"] == "connected"
    assert item["status"] == "attention"
    by_name = {row["check_name"]: row for row in item["diagnostics"]}
    assert by_name["ram_usage"]["metric_data"]["used_bytes"] == 12_480
    assert by_name["ram_usage"]["metric_data"]["warning_threshold"] == 83
    assert by_name["disk_space"]["metric_data"]["scope"] == "root_volume"


def test_older_agent_detail_strings_still_provide_capacity_without_percent_estimates():
    ram = resource_metric_data("ram_usage", 75.2, "Total 16000 bytes; available 4000 bytes.", None)
    disk = resource_metric_data("disk_space", 54.0, "Root volume: 46000 bytes available of 100000 bytes.", None)
    assert ram == {"utilization_percent": 75.2, "total_bytes": 16000, "available_bytes": 4000}
    assert disk == {"utilization_percent": 54.0, "scope": "root_volume", "total_bytes": 100000, "free_bytes": 46000, "used_bytes": 54000}


def test_invalid_batch_is_rejected_without_partial_write(api, db_session):
    computer, token = create_pilot_computer(db_session)
    payload = diagnostic_payload(["cpu_usage", "not_a_check"])
    response = api("POST", "/api/agent/diagnostics", headers={"Authorization": f"Bearer {token}"}, json=payload)
    assert response.status_code == 422
    assert db_session.query(Diagnostic).filter_by(computer_id=computer.id).count() == 0


def test_diagnostic_details_reject_inline_credentials(api, db_session):
    _computer, token = create_pilot_computer(db_session)
    payload = diagnostic_payload(["cpu_usage"])
    payload["diagnostics"][0]["details"] = "password=do-not-store"
    response = api("POST", "/api/agent/diagnostics", headers={"Authorization": f"Bearer {token}"}, json=payload)
    assert response.status_code == 422


def test_invalid_agent_token_and_inactive_credential_are_rejected(api, db_session):
    _computer, token = create_pilot_computer(db_session)
    invalid = api("POST", "/api/agent/heartbeat", headers={"Authorization": "Bearer invalid-token"}, json={})
    assert invalid.status_code == 401
    credential = db_session.query(AgentCredential).one()
    credential.is_active = False
    db_session.commit()
    inactive = api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={})
    assert inactive.status_code == 401


def test_operator_status_scope_and_missing_token(api, db_session, monkeypatch):
    computer, token = create_pilot_computer(db_session)
    api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={})
    settings = Settings(_env_file=None, demo_mode=True, app_env="test", monitoring_operator_token="operator-test")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    denied = api("GET", "/api/monitoring/status")
    assert denied.status_code == 401
    response = api("GET", "/api/monitoring/status", headers={"Authorization": "Bearer operator-test"})
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["computer_id"] == computer.id
    assert data["items"][0]["data_scope"] == "agent_data"
    assert all(item["pc_code"] != "PC-23" for item in data["items"])


def test_registered_directory_is_local_minimal_and_does_not_need_operator_token(api, db_session, monkeypatch):
    computer, _token = create_pilot_computer(db_session)
    settings = Settings(_env_file=None, app_env="test", monitoring_heartbeat_timeout_seconds=180)
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)

    response = api("GET", "/api/monitoring/devices")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["total"] == 1
    assert result["items"][0] == {
        "computer_id": computer.id,
        "pc_code": computer.pc_code,
        "lab_name": computer.lab.name,
        "operating_system": None,
        "display_name": None,
        "created_at": computer.created_at.isoformat().replace("+00:00", "Z"),
        "connection_status": "offline",
        "awaiting_first_connection": True,
        "diagnostic_status": "unchecked",
        "diagnostic_data_state": "unavailable",
        "last_seen_at": None,
        "credential_status": "active",
        "monitoring_enabled": True,
    }
    assert set(result["items"][0]) == {
        "computer_id", "pc_code", "lab_name", "operating_system", "display_name",
        "created_at",
        "connection_status", "awaiting_first_connection", "diagnostic_status",
        "diagnostic_data_state", "last_seen_at", "credential_status", "monitoring_enabled",
    }
    assert "diagnostics" not in result["items"][0]
    assert "hostname" not in result["items"][0]
    assert "token_hash" not in result["items"][0]


def test_registered_directory_tracks_heartbeat_timeout_and_keeps_multiple_devices(api, db_session, monkeypatch):
    first, first_token = create_pilot_computer(db_session)
    second = Computer(lab_id=first.lab_id, pc_code="DEV-LAP-SECOND", status="unchecked", is_demo=False)
    db_session.add(second)
    db_session.flush()
    second_token = "second-device-agent-token"
    db_session.add(AgentCredential(computer_id=second.id, token_hash=sha256(second_token.encode()).hexdigest(), is_active=True))
    db_session.commit()
    first.last_seen_at = utc_now() - timedelta(seconds=25)
    second.last_seen_at = utc_now() - timedelta(seconds=10)
    db_session.commit()
    settings = Settings(_env_file=None, app_env="test", monitoring_heartbeat_timeout_seconds=20)
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)

    initial = api("GET", "/api/monitoring/devices").json()
    assert {item["computer_id"]: item["connection_status"] for item in initial["items"]} == {
        first.id: "offline", second.id: "online"
    }
    heartbeat = api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {first_token}"}, json={"operating_system": "macOS"})
    assert heartbeat.status_code == 200
    updated = api("GET", "/api/monitoring/devices").json()
    by_id = {item["computer_id"]: item for item in updated["items"]}
    assert by_id[first.id]["connection_status"] == "online"
    assert by_id[second.id]["connection_status"] == "online"
    assert by_id[first.id]["awaiting_first_connection"] is False


def test_registered_directory_uses_client_address_as_well_as_local_host():
    from starlette.requests import Request

    settings = Settings(_env_file=None, app_env="development")
    scope = {
        "type": "http", "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": "/api/monitoring/devices", "raw_path": b"/api/monitoring/devices", "query_string": b"",
        "headers": [(b"host", b"localhost"), (b"x-real-ip", b"8.8.8.8")],
        "client": ("8.8.8.8", 43210), "server": ("localhost", 80),
    }
    with pytest.raises(HTTPException) as error:
        require_local_device_directory(Request(scope), settings)
    assert error.value.status_code == 403


def test_registered_directory_is_disabled_in_production(api, monkeypatch):
    production = Settings(_env_file=None, app_env="production", preview_auth_enabled=True,
                          preview_auth_username="preview", preview_auth_password="test-only-password")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: production)
    response = api("GET", "/api/monitoring/devices")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "monitoring_directory_disabled"


def test_registered_directory_records_survive_repeated_database_initialization(api, db_engine, db_session, monkeypatch):
    computer, _token = create_pilot_computer(db_session)
    settings = Settings(_env_file=None, app_env="test")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    initialize_database(db_engine, demo_mode=False)
    response = api("GET", "/api/monitoring/devices")
    assert response.status_code == 200
    assert [item["computer_id"] for item in response.json()["items"]] == [computer.id]


def test_device_specific_status_requires_operator_auth_and_filters_to_selected_computer(api, db_session, monkeypatch):
    first, first_token = create_pilot_computer(db_session)
    second = Computer(lab_id=first.lab_id, pc_code="DEV-LAP-SECOND", status="unchecked", is_demo=False)
    db_session.add(second)
    db_session.flush()
    db_session.add(AgentCredential(computer_id=second.id, token_hash=sha256(b"second-agent-token").hexdigest(), is_active=True))
    db_session.commit()
    api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {first_token}"}, json={})
    settings = Settings(_env_file=None, app_env="test", monitoring_operator_token="operator-test")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)

    denied = api("GET", f"/api/monitoring/status?computer_id={first.id}")
    assert denied.status_code == 401
    selected = api("GET", f"/api/monitoring/status?computer_id={first.id}", headers={"Authorization": "Bearer operator-test"})
    assert selected.status_code == 200
    assert selected.json()["total"] == 1
    assert [item["computer_id"] for item in selected.json()["items"]] == [first.id]
    missing = api("GET", "/api/monitoring/status?computer_id=999999", headers={"Authorization": "Bearer operator-test"})
    assert missing.status_code == 404


def test_production_monitoring_ingestion_is_disabled_even_with_valid_agent_credential(api, db_session, monkeypatch):
    _computer, token = create_pilot_computer(db_session)
    production = Settings(_env_file=None, app_env="production", preview_auth_enabled=True,
                          preview_auth_username="preview", preview_auth_password="test-only-password")
    monkeypatch.setattr(monitoring_service, "get_settings", lambda: production)
    response = api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "monitoring_pilot_disabled"


def test_offline_and_unchecked_classification(api, db_session, monkeypatch):
    computer, token = create_pilot_computer(db_session)
    settings = Settings(_env_file=None, monitoring_operator_token="operator-test", monitoring_heartbeat_timeout_seconds=10)
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={})
    assert db_session.get(Computer, computer.id).status == "unchecked"
    initial = api("GET", "/api/monitoring/status", headers={"Authorization": "Bearer operator-test"})
    assert initial.json()["items"][0]["connection_status"] == "connected"
    computer.last_seen_at = utc_now() - timedelta(seconds=20)
    db_session.commit()
    response = api("GET", "/api/monitoring/status", headers={"Authorization": "Bearer operator-test"})
    assert response.json()["items"][0]["status"] == "offline"
    assert response.json()["items"][0]["connection_status"] == "offline"


def test_stale_diagnostics_are_not_current_healthy_evidence(api, db_session, monkeypatch):
    computer, token = create_pilot_computer(db_session)
    settings = Settings(_env_file=None, monitoring_operator_token="operator-test", monitoring_diagnostic_stale_seconds=1)
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={})
    payload = diagnostic_payload()
    old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    for item in payload["diagnostics"]:
        item["checked_at"] = old
    response = api("POST", "/api/agent/diagnostics", headers={"Authorization": f"Bearer {token}"}, json=payload)
    assert response.status_code == 200
    result = api("GET", "/api/monitoring/status", headers={"Authorization": "Bearer operator-test"})
    assert result.json()["items"][0]["status"] == "unchecked"
    assert result.json()["items"][0]["diagnostics"]
    assert all(item["is_stale"] for item in result.json()["items"][0]["diagnostics"])


def test_demo_credentials_cannot_ingest(api, db_session):
    demo = db_session.query(Computer).filter_by(is_demo=True).first()
    credential = AgentCredential(computer_id=demo.id, token_hash=sha256(b"invalid-demo-agent").hexdigest(), is_active=True)
    db_session.add(credential)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_operator_session_persists_across_devices_refresh_and_database_initialization(api, db_engine, db_session, monkeypatch):
    first, first_agent_token = create_pilot_computer(db_session, "DEV-SESSION-ONE")
    second = Computer(lab_id=first.lab_id, pc_code="DEV-SESSION-TWO", status="unchecked", is_demo=False)
    db_session.add(second)
    db_session.flush()
    db_session.add(AgentCredential(computer_id=second.id, token_hash=sha256(b"second-session-agent").hexdigest(), is_active=True))
    db_session.commit()
    api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {first_agent_token}"}, json={})

    settings = Settings(_env_file=None, app_env="test", monitoring_operator_token="operator-session-secret", cors_origins="http://localhost")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    monitoring_service._auth_failures.clear()

    from app.main import app
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
            client.cookies.set("labnexus_staff", "test-session-admin")
            login = await client.post("/api/monitoring/session", headers={"Origin": "http://localhost"}, json={"operator_token": "operator-session-secret"})
            assert login.status_code == 200, login.text
            assert login.json()["authenticated"] is True
            assert "operator-session-secret" not in login.text
            cookie_header = login.headers["set-cookie"]
            assert "httponly" in cookie_header.lower()
            assert "samesite=strict" in cookie_header.lower()
            assert "path=/api/monitoring" in cookie_header.lower()
            assert "domain=" not in cookie_header.lower()
            assert "secure" not in cookie_header.lower()
            assert "max-age=604800" in cookie_header.lower()
            cookie_value = client.cookies.get("labnexus_monitoring_session")
            stored = db_session.query(MonitoringOperatorSession).one()
            assert sha256(cookie_value.encode()).hexdigest() == stored.session_id_hash
            assert stored.credential_version == monitoring_service.operator_credential_version("operator-session-secret")

            status = await client.get("/api/monitoring/session")
            assert status.json()["authenticated"] is True
            for computer_id in (first.id, second.id):
                details = await client.get(f"/api/monitoring/status?computer_id={computer_id}")
                assert details.status_code == 200, details.text
                assert [item["computer_id"] for item in details.json()["items"]] == [computer_id]
                assert details.headers["cache-control"] == "no-store, private"
                assert "cookie" in details.headers["vary"].lower()

            initialize_database(db_engine, demo_mode=False)
            assert (await client.get("/api/monitoring/session")).json()["authenticated"] is True
            restarted_engine = create_database_engine(str(db_engine.url))
            initialize_database(restarted_engine, demo_mode=False)
            with sessionmaker(bind=restarted_engine)() as restarted_db:
                assert restarted_db.query(MonitoringOperatorSession).count() == 1
                assert restarted_db.get(Computer, first.id).pc_code == "DEV-SESSION-ONE"
            restarted_engine.dispose()
            agent = await client.post("/api/agent/heartbeat", headers={"Cookie": cookie_header.split(";", 1)[0]}, json={})
            assert agent.status_code == 401

            logout = await client.delete("/api/monitoring/session", headers={"Origin": "http://localhost"})
            assert logout.status_code == 200
            assert logout.json()["authenticated"] is False
            assert db_session.query(MonitoringOperatorSession).one().revoked_at is not None
            assert (await client.get("/api/monitoring/session")).json()["authenticated"] is False
            assert (await client.get(f"/api/monitoring/status?computer_id={first.id}")).status_code == 401

    asyncio.run(run())


def test_operator_session_expiry_and_token_rotation_revoke_existing_sessions(api, db_session, monkeypatch):
    computer, _agent_token = create_pilot_computer(db_session, "DEV-SESSION-ROTATION")
    settings = Settings(_env_file=None, app_env="test", monitoring_operator_token="before-rotation", monitoring_session_ttl_seconds=120)
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    response = api("POST", "/api/monitoring/session", headers={"Origin": "http://localhost"}, json={"operator_token": "before-rotation"})
    assert response.status_code == 200, response.text
    raw_cookie = response.cookies.get("labnexus_monitoring_session")
    assert raw_cookie
    cookie_header = {"Cookie": f"labnexus_monitoring_session={raw_cookie}"}

    settings.monitoring_operator_token = "after-rotation"
    rotated = api("GET", "/api/monitoring/status", params={"computer_id": computer.id}, headers=cookie_header)
    assert rotated.status_code == 401
    status = api("GET", "/api/monitoring/session", headers=cookie_header)
    assert status.status_code == 200 and status.json()["authenticated"] is False
    assert db_session.query(MonitoringOperatorSession).one().revoked_at is not None

    second_login = api("POST", "/api/monitoring/session", headers={"Origin": "http://localhost"}, json={"operator_token": "after-rotation"})
    assert second_login.status_code == 200
    row = db_session.query(MonitoringOperatorSession).filter(MonitoringOperatorSession.revoked_at.is_(None)).one()
    row.expires_at = utc_now() - timedelta(seconds=1)
    db_session.commit()
    expired_cookie_header = {"Cookie": f"labnexus_monitoring_session={second_login.cookies.get('labnexus_monitoring_session')}"}
    expired = api("GET", "/api/monitoring/status", params={"computer_id": computer.id}, headers=expired_cookie_header)
    assert expired.status_code == 401
    status = api("GET", "/api/monitoring/session", headers=expired_cookie_header)
    assert status.status_code == 200 and status.json()["authenticated"] is False
    assert row.revoked_at is not None


def test_monitoring_session_rejects_cross_origin_requests_and_rate_limits_invalid_tokens(api, monkeypatch):
    settings = Settings(_env_file=None, app_env="test", monitoring_operator_token="valid-operator")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    monitoring_service._auth_failures.clear()


def test_monitoring_session_cookie_is_secure_for_https_local_requests(api, monkeypatch):
    settings = Settings(_env_file=None, app_env="test", monitoring_operator_token="https-operator", cors_origins="https://localhost")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    from app.main import app

    async def run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="https://localhost", headers={"Cookie": "labnexus_staff=test-session-admin"}) as client:
            response = await client.post("/api/monitoring/session", headers={"Origin": "https://localhost"}, json={"operator_token": "https-operator"})
            assert response.status_code == 200, response.text
            assert "secure" in response.headers["set-cookie"].lower()

    asyncio.run(run())
    cross_origin = api("POST", "/api/monitoring/session", headers={"Origin": "https://attacker.example"}, json={"operator_token": "valid-operator"})
    assert cross_origin.status_code == 403
    missing_origin = api("DELETE", "/api/monitoring/session", omit_origin=True)
    assert missing_origin.status_code == 403
    for _ in range(5):
        invalid = api("POST", "/api/monitoring/session", headers={"Origin": "http://localhost"}, json={"operator_token": "wrong"})
        assert invalid.status_code == 401
    limited = api("POST", "/api/monitoring/session", headers={"Origin": "http://localhost"}, json={"operator_token": "wrong"})
    assert limited.status_code == 429
    monitoring_service._auth_failures.clear()


def test_monitoring_sessions_are_disabled_without_operator_credential_and_in_production(api, monkeypatch):
    local_without_credential = Settings(_env_file=None, app_env="test")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: local_without_credential)
    unavailable = api("POST", "/api/monitoring/session", headers={"Origin": "http://localhost"}, json={"operator_token": "anything"})
    assert unavailable.status_code == 503

    production = Settings(_env_file=None, app_env="production", monitoring_operator_token="operator-secret",
                          preview_auth_enabled=True, preview_auth_username="preview", preview_auth_password="test-only-password")
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: production)
    disabled = api("GET", "/api/monitoring/session")
    assert disabled.status_code == 503


def test_database_initialization_adds_session_table_to_existing_schema_without_losing_records(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'legacy-monitoring.sqlite'}")
    # Simulate the original unversioned schema, not a partially downgraded
    # current metadata schema with cloud-only tables and columns already added.
    legacy_tables = [table for table in Base.metadata.sorted_tables
                     if table.name not in {MonitoringOperatorSession.__tablename__, "diagnostic_states",
                                           "resource_sample_buckets"}
                     and not table.name.startswith("cloud_")]
    Base.metadata.create_all(bind=engine, tables=legacy_tables)
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE monitoring_snapshots DROP COLUMN software_payload")
        connection.exec_driver_sql("ALTER TABLE monitoring_snapshots DROP COLUMN software_digest")
        connection.exec_driver_sql("ALTER TABLE monitoring_snapshots DROP COLUMN telemetry_digest")
        connection.exec_driver_sql("ALTER TABLE agent_enrollments DROP COLUMN runtime_mode")
        for field in ("runtime_mode", "extended_consent", "icons_consent"):
            connection.exec_driver_sql(f"ALTER TABLE agent_credentials DROP COLUMN {field}")
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        lab = Laboratory(lab_code="PRESERVED-LAB", name="Existing local lab", location="Existing", is_demo=False)
        session.add(lab)
        session.commit()
        existing_id = lab.id

    initialize_database(engine, demo_mode=False)
    from sqlalchemy import inspect
    assert MonitoringOperatorSession.__tablename__ in inspect(engine).get_table_names()
    with factory() as session:
        preserved = session.get(Laboratory, existing_id)
        assert preserved is not None and preserved.lab_code == "PRESERVED-LAB"
    engine.dispose()
