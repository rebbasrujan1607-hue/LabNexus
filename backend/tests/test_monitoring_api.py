from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from sqlalchemy.exc import IntegrityError
from app.config import Settings
from app.models import AgentCredential, Computer, Diagnostic, Laboratory
from app.models.base import utc_now
from app.routes import monitoring as monitoring_routes
from app.services.monitoring import resource_metric_data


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
