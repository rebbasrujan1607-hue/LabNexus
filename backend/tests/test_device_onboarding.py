"""Registration and one-use setup package tests use isolated SQLite fixtures."""

from hashlib import sha256
from io import BytesIO
from datetime import timedelta
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
import zipfile
import pytest

from sqlalchemy import select
from httpx import ASGITransport, AsyncClient

from app.config import Settings
from app.models import AgentCredential, AgentEnrollment, Computer, Diagnostic, Fault, Laboratory, Repair, User
from app.models.base import utc_now
from app.routes import monitoring as monitoring_routes
from app.services.agent_setup import build_agent_setup_package


def _local_settings(monkeypatch, tmp_path, *, operator="test-operator", lan=True, app_env="test"):
    certs = tmp_path / "tls"
    certs.mkdir(exist_ok=True)
    server_cert = certs / "server.crt"
    server_key = certs / "server.key"
    ca_cert = certs / "ca.crt"
    for path in (server_cert, server_key, ca_cert):
        path.write_text("isolated test certificate data", encoding="utf-8")
    settings = Settings(
        _env_file=None,
        app_env=app_env,
        demo_mode=True,
        preview_auth_enabled=app_env == "production",
        preview_auth_username="preview" if app_env == "production" else None,
        preview_auth_password="test-only-password" if app_env == "production" else None,
        monitoring_operator_token=operator,
        monitoring_lan_enabled=lan,
        monitoring_lan_address="192.168.56.10" if lan else None,
        monitoring_lan_server_hostname="lab-mac.local" if lan else None,
        monitoring_lan_certificate_path=str(server_cert) if lan else None,
        monitoring_lan_private_key_path=str(server_key) if lan else None,
        monitoring_lan_ca_certificate_path=str(ca_cert) if lan else None,
    )
    monkeypatch.setattr(monitoring_routes, "get_settings", lambda: settings)
    return settings


def _operator_cookie(api, token="test-operator"):
    authenticated = api(
        "POST", "/api/monitoring/session",
        headers={"Origin": "http://localhost"},
        json={"operator_token": token},
    )
    assert authenticated.status_code == 200, authenticated.text
    return authenticated.headers["set-cookie"].split(";", 1)[0]


def _real_lab(db_session):
    lab = Laboratory(lab_code="ONBOARD-LAB", name="Onboarding Pilot Laboratory", location="Isolated test", is_demo=False)
    db_session.add(lab)
    db_session.commit()
    return lab


def test_device_registration_requires_authenticated_operator_and_same_origin(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    lab = _real_lab(db_session)
    payload = {
        "lab_id": lab.id, "pc_code": "ONBOARD-02", "display_name": "Pilot workstation",
        "operating_system": "macOS", "description": "Room 2 station",
    }
    unauthorized = api("POST", "/api/monitoring/devices", headers={"Origin": "http://localhost"}, json=payload)
    assert unauthorized.status_code == 401
    cookie = _operator_cookie(api)
    cross_origin = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "https://attacker.invalid"}, json=payload)
    assert cross_origin.status_code == 403
    assert db_session.scalar(select(Computer).where(Computer.pc_code == "ONBOARD-02")) is None


def test_registration_download_exchanges_single_use_code_and_stores_only_hash(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    lab = _real_lab(db_session)
    cookie = _operator_cookie(api)
    response = api(
        "POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"},
        json={
            "lab_id": lab.id, "pc_code": "ONBOARD-02", "display_name": "Pilot workstation",
            "operating_system": "macOS", "description": "Room 2 station", "check_interval_seconds": 45,
        },
    )
    assert response.status_code == 201, response.text
    assert response.headers["content-type"].startswith("application/zip")
    assert response.headers["cache-control"] == "no-store, private"
    computer = db_session.scalar(select(Computer).where(Computer.pc_code == "ONBOARD-02"))
    assert computer and computer.status == "unchecked" and not computer.is_demo
    assert computer.display_name == "Pilot workstation" and computer.description == "Room 2 station"
    enrollment = db_session.scalar(select(AgentEnrollment).where(AgentEnrollment.computer_id == computer.id))
    assert enrollment and enrollment.check_interval_seconds == 45

    with zipfile.ZipFile(BytesIO(response.content)) as package:
        names = set(package.namelist())
        config = json.loads(package.read("config.json"))
    assert {"agent.py", "checks.py", "client.py", "config.py", "requirements.txt", "labnexus-ca.pem", "Install-LabNexus.ps1", "install-macos.command", "install-linux.sh"} <= names
    assert config["computer_code"] == "ONBOARD-02"
    assert config["server_url"] == "https://lab-mac.local:8000"
    assert config["check_interval_seconds"] == 45
    assert "agent_token" not in config
    assert ".labnexus.secret" not in names and "config.json" in names

    enrollment_token = config["enrollment_token"]
    exchanged = api("POST", "/api/agent/enroll", json={"enrollment_token": enrollment_token})
    assert exchanged.status_code == 200, exchanged.text
    raw_agent_token = exchanged.json()["agent_token"]
    credential = db_session.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    assert credential and credential.token_hash == sha256(raw_agent_token.encode()).hexdigest()
    assert enrollment.consumed_at is not None
    assert raw_agent_token not in credential.token_hash
    assert api("POST", "/api/agent/enroll", json={"enrollment_token": enrollment_token}).status_code == 401
    heartbeat = api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {raw_agent_token}"}, json={"operating_system": "macOS"})
    assert heartbeat.status_code == 200

    directory = api("GET", "/api/monitoring/devices")
    record = next(item for item in directory.json()["items"] if item["pc_code"] == "ONBOARD-02")
    assert record["connection_status"] == "online"
    assert record["credential_status"] == "active"
    assert not any(item["pc_code"] == "PC-23" for item in directory.json()["items"])


def test_duplicate_code_conflict_and_demo_lab_rejection(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    lab = _real_lab(db_session)
    cookie = _operator_cookie(api)
    payload = {"lab_id": lab.id, "pc_code": "DUP-01", "display_name": "One", "operating_system": "Windows"}
    first = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json=payload)
    assert first.status_code == 201
    duplicate = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json=payload)
    assert duplicate.status_code == 409
    assert db_session.scalar(select(Computer).where(Computer.lab_id == lab.id, Computer.pc_code == "DUP-01"))
    demo_lab = db_session.scalar(select(Laboratory).where(Laboratory.is_demo.is_(True)))
    rejected = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={**payload, "pc_code": "NO-DEMO", "lab_id": demo_lab.id})
    assert rejected.status_code == 404


def test_setup_cannot_be_issued_without_lan_opt_in_or_for_active_credentials(api, db_session, monkeypatch, tmp_path):
    lab = _real_lab(db_session)
    _local_settings(monkeypatch, tmp_path, lan=False)
    cookie = _operator_cookie(api)
    blocked = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"lab_id": lab.id, "pc_code": "LAN-OFF", "display_name": "No LAN", "operating_system": "Linux"})
    assert blocked.status_code == 409
    assert db_session.scalar(select(Computer).where(Computer.pc_code == "LAN-OFF")) is None

    _local_settings(monkeypatch, tmp_path, lan=True)
    enrolled = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"lab_id": lab.id, "pc_code": "ACTIVE-01", "display_name": "Active", "operating_system": "Linux"})
    assert enrolled.status_code == 201
    computer = db_session.scalar(select(Computer).where(Computer.pc_code == "ACTIVE-01"))
    token = json.loads(zipfile.ZipFile(BytesIO(enrolled.content)).read("config.json"))["enrollment_token"]
    exchanged = api("POST", "/api/agent/enroll", json={"enrollment_token": token})
    assert exchanged.status_code == 200
    denied = api("POST", f"/api/monitoring/devices/{computer.id}/setup", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"confirm": True})
    assert denied.status_code == 409


def test_revocation_blocks_agent_but_retains_computer_and_diagnostic_history(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    computer, token = _register_real_computer(db_session)
    diagnostic = Diagnostic(computer_id=computer.id, check_name="cpu_usage", check_category="system", result="passed", measured_value=12, data_source="agent", is_demo=False, checked_at=utc_now(), received_at=utc_now())
    db_session.add(diagnostic); db_session.commit()
    cookie = _operator_cookie(api)
    revoked = api("POST", f"/api/monitoring/devices/{computer.id}/revoke", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"confirm": True})
    assert revoked.status_code == 200
    assert api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={}).status_code == 401
    assert db_session.get(Computer, computer.id) is not None
    assert db_session.scalar(select(Diagnostic).where(Diagnostic.computer_id == computer.id)) is not None
    assert db_session.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id)).is_active is False
    assert computer.monitoring_enabled is False
    directory = api("GET", "/api/monitoring/devices")
    device = next(item for item in directory.json()["items"] if item["computer_id"] == computer.id)
    assert device["connection_status"] == "offline"
    assert device["credential_status"] == "deactivated"
    assert device["awaiting_first_connection"] is False
    assert device["diagnostic_data_state"] == "current"
    assert set(device) == {"computer_id", "pc_code", "lab_name", "operating_system", "display_name", "created_at", "connection_status", "awaiting_first_connection", "diagnostic_status", "diagnostic_data_state", "last_seen_at", "credential_status", "monitoring_enabled"}

    # The operator may review retained historical observations, but the device
    # cannot report again while deactivated.
    status = api("GET", f"/api/monitoring/status?computer_id={computer.id}", headers={"Cookie": cookie})
    assert status.status_code == 200, status.text
    assert status.json()["items"][0]["monitoring_enabled"] is False
    assert status.json()["items"][0]["connection_status"] == "offline"
    assert status.json()["items"][0]["diagnostics"][0]["check_name"] == "cpu_usage"


def test_device_deletion_removes_active_registry_revokes_access_and_preserves_history(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    online, online_token = _register_real_computer(db_session)
    offline = Computer(lab_id=online.lab_id, pc_code="AGENT-TEST-OFFLINE", status="unchecked", is_demo=False)
    db_session.add(offline); db_session.flush()
    offline_token = "offline-device-agent-token"
    db_session.add(AgentCredential(computer_id=offline.id, token_hash=sha256(offline_token.encode()).hexdigest(), is_active=True))
    pending_code = "pending-enrollment-token-for-delete-test"
    db_session.add(AgentEnrollment(computer_id=online.id, token_hash=sha256(pending_code.encode()).hexdigest(), check_interval_seconds=60, expires_at=utc_now() + timedelta(minutes=30)))
    user = User(name="Local Operator", email="delete-test@example.invalid", role="lab_assistant", is_demo=False)
    db_session.add(user); db_session.flush()
    diagnostic = Diagnostic(computer_id=online.id, check_name="cpu_usage", check_category="system", result="passed", measured_value=12, data_source="agent", is_demo=False, checked_at=utc_now(), received_at=utc_now())
    db_session.add(diagnostic); db_session.flush()
    fault = Fault(computer_id=online.id, reported_by_id=user.id, title="Historic database issue", description="Retained maintenance record", reported_symptoms="Service did not start", is_demo=False)
    db_session.add(fault); db_session.flush()
    repair = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="Restored the service", verification_details="Service started and passed a connection check", verification_status="verified", verified_by_id=user.id, verified_at=utc_now(), is_demo=False)
    db_session.add(repair); db_session.commit()

    cookie = _operator_cookie(api)
    headers = {"Cookie": cookie, "Origin": "http://localhost"}
    assert api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {online_token}"}, json={}).status_code == 200
    assert {row["computer_id"]: row["connection_status"] for row in api("GET", "/api/monitoring/devices").json()["items"]} == {online.id: "online", offline.id: "offline"}

    assert api("DELETE", f"/api/monitoring/devices/{online.id}", json={"confirm": True}).status_code == 401
    missing_confirmation = api("DELETE", f"/api/monitoring/devices/{online.id}", headers=headers)
    assert missing_confirmation.status_code == 422
    wrong_origin = api("DELETE", f"/api/monitoring/devices/{online.id}", headers={**headers, "Origin": "https://attacker.invalid"}, json={"confirm": True})
    assert wrong_origin.status_code == 403
    assert online.deleted_at is None

    for computer, token in ((online, online_token), (offline, offline_token)):
        deleted = api("DELETE", f"/api/monitoring/devices/{computer.id}", headers=headers, json={"confirm": True})
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["deleted"] is True
        assert deleted.headers["cache-control"] == "no-store, private"
        assert computer.deleted_at is not None and computer.monitoring_enabled is False
        credential = db_session.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
        assert credential is not None and credential.is_active is False
        assert api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {token}"}, json={}).status_code == 401
        assert api("GET", f"/api/monitoring/status?computer_id={computer.id}", headers={"Cookie": cookie}).status_code == 404
        assert api("DELETE", f"/api/monitoring/devices/{computer.id}", headers=headers, json={"confirm": True}).status_code == 404

    pending = db_session.scalar(select(AgentEnrollment).where(AgentEnrollment.computer_id == online.id, AgentEnrollment.token_hash == sha256(pending_code.encode()).hexdigest()))
    assert pending is not None and pending.revoked_at is not None
    assert api("POST", "/api/agent/enroll", json={"enrollment_token": pending_code}).status_code == 401
    assert db_session.get(Computer, online.id) is not None
    assert db_session.get(Diagnostic, diagnostic.id) is not None
    assert db_session.get(Fault, fault.id) is not None
    assert db_session.get(Repair, repair.id) is not None
    assert api("GET", "/api/monitoring/devices").json()["total"] == 0


def test_deleted_device_can_be_intentionally_re_registered_with_new_credential(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    computer, old_token = _register_real_computer(db_session)
    cookie = _operator_cookie(api)
    headers = {"Cookie": cookie, "Origin": "http://localhost"}
    assert api("DELETE", f"/api/monitoring/devices/{computer.id}", headers=headers, json={"confirm": True}).status_code == 200
    assert api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {old_token}"}, json={}).status_code == 401
    eligible = api("GET", "/api/monitoring/eligible-computers", headers={"Cookie": cookie}).json()["items"]
    assert next(item for item in eligible if item["computer_id"] == computer.id)["credential_status"] == "deleted"

    without_confirmation = api("POST", f"/api/monitoring/devices/{computer.id}/setup", headers=headers, json={"confirm": False})
    assert without_confirmation.status_code == 422
    setup = api("POST", f"/api/monitoring/devices/{computer.id}/setup", headers=headers, json={"confirm": True})
    assert setup.status_code == 200, setup.text
    config = json.loads(zipfile.ZipFile(BytesIO(setup.content)).read("config.json"))
    assert computer.deleted_at is None and computer.monitoring_enabled is True
    assert api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {old_token}"}, json={}).status_code == 401
    enrolled = api("POST", "/api/agent/enroll", json={"enrollment_token": config["enrollment_token"]})
    assert enrolled.status_code == 200, enrolled.text
    new_token = enrolled.json()["agent_token"]
    assert api("POST", "/api/agent/heartbeat", headers={"Authorization": f"Bearer {new_token}"}, json={}).status_code == 200
    assert any(item["computer_id"] == computer.id for item in api("GET", "/api/monitoring/devices").json()["items"])


def test_metadata_edit_is_operator_authorized_and_rejects_credentials(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    computer, _token = _register_real_computer(db_session)
    denied = api("PATCH", f"/api/monitoring/devices/{computer.id}", json={"display_name": "Renamed"})
    assert denied.status_code == 401
    cookie = _operator_cookie(api)
    wrong_origin = api("PATCH", f"/api/monitoring/devices/{computer.id}", headers={"Cookie": cookie, "Origin": "https://attacker.invalid"}, json={"display_name": "Renamed"})
    assert wrong_origin.status_code == 403
    rejected = api("PATCH", f"/api/monitoring/devices/{computer.id}", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"description": "password=hunter2"})
    assert rejected.status_code == 422
    changed = api("PATCH", f"/api/monitoring/devices/{computer.id}", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"display_name": "Bench workstation", "operating_system": "macOS", "description": "Room 4"})
    assert changed.status_code == 200
    assert changed.json()["display_name"] == "Bench workstation"
    assert computer.pc_code == "AGENT-TEST-01"


def test_deactivated_device_requires_confirmation_to_reprovision(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    computer, _token = _register_real_computer(db_session)
    cookie = _operator_cookie(api)
    headers = {"Cookie": cookie, "Origin": "http://localhost"}
    assert api("POST", f"/api/monitoring/devices/{computer.id}/revoke", headers=headers, json={"confirm": True}).status_code == 200
    denied = api("POST", f"/api/monitoring/devices/{computer.id}/setup", headers=headers, json={"confirm": False})
    assert denied.status_code == 422
    reactivated = api("POST", f"/api/monitoring/devices/{computer.id}/setup", headers=headers, json={"confirm": True})
    assert reactivated.status_code == 200
    assert computer.monitoring_enabled is True
    assert db_session.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id)).is_active is False
    assert db_session.scalar(select(AgentEnrollment).where(AgentEnrollment.computer_id == computer.id, AgentEnrollment.consumed_at.is_(None), AgentEnrollment.revoked_at.is_(None))) is not None


def test_lan_monitoring_is_opt_in_and_not_allowed_in_production(tmp_path):
    assert Settings(_env_file=None, app_env="development").monitoring_lan_enabled is False
    cert = tmp_path / "cert.pem"; key = tmp_path / "key.pem"; ca = tmp_path / "ca.pem"
    for path in (cert, key, ca): path.write_text("test", encoding="utf-8")
    with pytest.raises(ValueError, match="only in local development"):
        Settings(_env_file=None, app_env="production", monitoring_lan_enabled=True, monitoring_lan_address="192.168.1.10", monitoring_lan_certificate_path=str(cert), monitoring_lan_private_key_path=str(key), monitoring_lan_ca_certificate_path=str(ca))


def test_verified_lan_agent_endpoint_accepts_stable_dns_or_private_ip_only(tmp_path):
    certs = tmp_path / "tls"; certs.mkdir()
    cert, key, ca = certs / "cert.pem", certs / "key.pem", certs / "ca.pem"
    for path in (cert, key, ca): path.write_text("isolated certificate test fixture", encoding="utf-8")
    args = dict(_env_file=None, app_env="development", monitoring_lan_enabled=True,
                monitoring_lan_address="192.168.1.10", monitoring_lan_certificate_path=str(cert),
                monitoring_lan_private_key_path=str(key), monitoring_lan_ca_certificate_path=str(ca))
    assert Settings(**args, monitoring_lan_server_hostname="lab-mac.local").monitoring_lan_server_hostname == "lab-mac.local"
    assert Settings(**args, monitoring_lan_server_hostname="192.168.1.10").monitoring_lan_server_hostname == "192.168.1.10"
    with pytest.raises(ValueError, match="valid DNS name"):
        Settings(**args, monitoring_lan_server_hostname="https://bad.local")


def test_bonjour_host_is_allowed_only_for_local_monitoring_proxy_context(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.services.monitoring import require_local_device_directory

    settings = _local_settings(monkeypatch, tmp_path)
    local_request = SimpleNamespace(url=SimpleNamespace(hostname="lab-mac.local"), client=SimpleNamespace(host="127.0.0.1"), headers={})
    require_local_device_directory(local_request, settings)
    remote_request = SimpleNamespace(url=SimpleNamespace(hostname="lab-mac.local"), client=SimpleNamespace(host="192.168.56.21"), headers={"x-real-ip": "127.0.0.1"})
    with pytest.raises(HTTPException) as failure:
        require_local_device_directory(remote_request, settings)
    assert getattr(failure.value, "status_code", None) == 403


def test_setup_archive_shell_scripts_parse_and_never_include_operator_secrets(tmp_path):
    ca = tmp_path / "ca.pem"
    ca.write_text("PUBLIC-CA-CERTIFICATE", encoding="utf-8")
    package_bytes = build_agent_setup_package(
        pc_code="PACKAGE-02", display_name="Package test", operating_system="macOS",
        enrollment_token="one-use-test-grant-value", server_url="https://192.168.1.20:8000",
        ca_certificate_path=str(ca), check_interval_seconds=60,
    )
    assert b"central-operator-token-never-in-package" not in package_bytes
    assert b"server-database-password-never-in-package" not in package_bytes
    with zipfile.ZipFile(BytesIO(package_bytes)) as archive:
        names = set(archive.namelist())
        assert {"Start-LabNexus.ps1", "Stop-LabNexus.ps1", "Status-LabNexus.ps1", "Uninstall-LabNexus.ps1", "Update-LabNexus-Server.ps1"} <= names
        assert {"windows_activity.py", "Find-LabNexusProcess.ps1"} <= names
        installer = archive.read("Install-LabNexus.ps1").decode()
        assert "Enable extended monitoring" in installer
        assert "Separately authorize native application icon collection" in installer
        assert "$Config.application_icons_enabled = $true" in installer
        migration = archive.read("Update-LabNexus-Server.ps1").decode()
        assert "agent_token" in migration and "ca_bundle" in migration
        assert "$Config.server_url =" in migration
        assert "$Config.agent_token =" not in migration
        assert "$Config.ca_bundle =" not in migration
        assert "Set-ExecutionPolicy" not in migration
        assert "Set-ExecutionPolicy" not in archive.read("Install-LabNexus.ps1").decode()
        for script in ("install-macos.command", "install-linux.sh", "start-agent.sh", "stop-agent.sh", "status-agent.sh", "uninstall-agent.sh"):
            source = archive.read(script)
            assert b"I am authorized to configure monitoring" in source or script in {"start-agent.sh", "stop-agent.sh", "status-agent.sh", "uninstall-agent.sh"}
            if shutil.which("bash"):
                result = subprocess.run(["bash", "-n"], input=source, capture_output=True, check=False)
                assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")


def test_device_management_is_unavailable_in_hosted_production(api, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path, lan=False, app_env="production")
    assert api("GET", "/api/monitoring/devices").status_code == 503
    assert api("GET", "/api/monitoring/labs").status_code == 503
    assert api("POST", "/api/monitoring/devices", json={"lab_id": 1, "pc_code": "NO-REMOTE", "display_name": "Blocked", "operating_system": "Windows"}).status_code == 503


def test_existing_computer_reprovision_requires_explicit_confirmation(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    computer, _token = _register_real_computer(db_session)
    credential = db_session.scalar(select(AgentCredential).where(AgentCredential.computer_id == computer.id))
    credential.is_active = False; db_session.commit()
    cookie = _operator_cookie(api)
    labs = api("GET", "/api/monitoring/eligible-computers", headers={"Cookie": cookie})
    assert any(row["computer_id"] == computer.id for row in labs.json()["items"])
    denied = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"existing_computer_id": computer.id})
    assert denied.status_code == 409
    accepted = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"existing_computer_id": computer.id, "confirm_reprovision": True})
    assert accepted.status_code == 201
    assert db_session.scalar(select(Computer).where(Computer.id == computer.id)) is not None


def test_setup_code_expiry_is_enforced(api, db_session, monkeypatch, tmp_path):
    _local_settings(monkeypatch, tmp_path)
    lab = _real_lab(db_session)
    cookie = _operator_cookie(api)
    response = api("POST", "/api/monitoring/devices", headers={"Cookie": cookie, "Origin": "http://localhost"}, json={"lab_id": lab.id, "pc_code": "EXP-01", "display_name": "Expiry", "operating_system": "Windows"})
    token = json.loads(zipfile.ZipFile(BytesIO(response.content)).read("config.json"))["enrollment_token"]
    enrollment = db_session.scalar(select(AgentEnrollment).where(AgentEnrollment.token_hash == sha256(token.encode()).hexdigest()))
    from datetime import timedelta
    enrollment.expires_at = utc_now() - timedelta(seconds=1); db_session.commit()
    assert api("POST", "/api/agent/enroll", json={"enrollment_token": token}).status_code == 401


def test_lan_boundary_allows_only_https_agent_paths_from_remote_peer(monkeypatch, tmp_path):
    from app import main as main_module
    settings = _local_settings(monkeypatch, tmp_path, app_env="development")
    monkeypatch.setattr(main_module, "get_settings", lambda: settings)

    async def request(method, path, *, base_url, headers=None):
        async with AsyncClient(
            transport=ASGITransport(app=main_module.app, client=("192.168.56.20", 49152), raise_app_exceptions=False),
            base_url=base_url,
        ) as client:
            return await client.request(method, path, headers=headers, json={} if method == "POST" else None)

    blocked_health = asyncio.run(request("GET", "/api/health", base_url="https://192.168.56.10"))
    assert blocked_health.status_code == 403
    blocked_cleartext = asyncio.run(request("POST", "/api/agent/heartbeat", base_url="http://192.168.56.10"))
    assert blocked_cleartext.status_code == 403
    blocked_dashboard = asyncio.run(request("GET", "/api/monitoring/devices", base_url="https://192.168.56.10"))
    assert blocked_dashboard.status_code == 403
    spoofed_loopback = asyncio.run(request("GET", "/api/monitoring/devices", base_url="https://192.168.56.10", headers={"X-Real-IP": "127.0.0.1"}))
    assert spoofed_loopback.status_code == 403
    allowed_agent_route = asyncio.run(request("POST", "/api/agent/heartbeat", base_url="https://192.168.56.10"))
    assert allowed_agent_route.status_code == 401


def test_lan_directory_accepts_selected_local_interface_but_not_spoofed_forwarded_loopback(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.services.monitoring import require_local_device_directory

    settings = _local_settings(monkeypatch, tmp_path, app_env="development")
    local_proxy = SimpleNamespace(
        url=SimpleNamespace(hostname=settings.monitoring_lan_address),
        client=SimpleNamespace(host=settings.monitoring_lan_address),
        headers={},
    )
    require_local_device_directory(local_proxy, settings)
    spoofed_peer = SimpleNamespace(
        url=SimpleNamespace(hostname=settings.monitoring_lan_address),
        client=SimpleNamespace(host="192.168.56.20"),
        headers={"x-real-ip": "127.0.0.1"},
    )
    with pytest.raises(HTTPException) as failure:
        require_local_device_directory(spoofed_peer, settings)
    assert failure.value.status_code == 403


def _register_real_computer(db_session):
    lab = Laboratory(lab_code="AGENT-TEST", name="Agent Test Lab", location="Isolated test", is_demo=False)
    db_session.add(lab); db_session.flush()
    computer = Computer(lab_id=lab.id, pc_code="AGENT-TEST-01", status="unchecked", is_demo=False)
    db_session.add(computer); db_session.flush()
    raw = "existing-agent-token-for-test"
    db_session.add(AgentCredential(computer_id=computer.id, token_hash=sha256(raw.encode()).hexdigest(), is_active=True))
    db_session.commit()
    return computer, raw
