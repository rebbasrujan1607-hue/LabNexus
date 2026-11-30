from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest
from sqlalchemy.exc import IntegrityError
from app.config import Settings
from app.models import AgentCredential, Computer, Diagnostic, Laboratory
from app.models.base import utc_now
from app.routes import monitoring as monitoring_routes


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
    computer.last_seen_at = utc_now() - timedelta(seconds=20)
    db_session.commit()
    response = api("GET", "/api/monitoring/status", headers={"Authorization": "Bearer operator-test"})
    assert response.json()["items"][0]["status"] == "offline"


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
