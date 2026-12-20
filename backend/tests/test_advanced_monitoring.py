from datetime import timedelta

from app.config import Settings
from app.models import MonitoringSnapshot, ResourceSample
from app.models.base import utc_now
from app.routes import monitoring as routes
from app.services.monitoring_telemetry import HISTORY_LIMIT, telemetry_view
from test_monitoring_api import create_pilot_computer, diagnostic_payload


def telemetry():
    return {
        "software": [{"name": "Test Editor", "category": "desktop", "source": "installed", "process_key": "editor"}],
        "desktop_state": "available", "package_state": "unsupported",
        "activity": [{"name": "editor", "state": "window", "count": 2, "focused": True}],
        "activity_state": "available", "focus_supported": True, "cpu_model": "Test CPU",
        "physical_cores": 4, "logical_cores": 8, "uptime_seconds": 60,
        "battery": {"state": "available", "percent": 42, "plugged": True, "charging": False},
    }


def test_advanced_round_trip_requires_agent_and_operator(api, db_session, monkeypatch):
    from app.models import AgentMonitoringCapability
    computer, token = create_pilot_computer(db_session)
    payload = {**diagnostic_payload(["cpu_usage", "ram_usage"]), "telemetry": telemetry()}
    assert api("POST", "/api/agent/diagnostics", json=payload).status_code == 401
    headers = {"Authorization": f"Bearer {token}"}
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    assert db_session.get(MonitoringSnapshot, computer.id).payload["battery"]["percent"] == 42
    assert db_session.get(AgentMonitoringCapability, computer.id).extended_enabled is True
    settings = Settings(_env_file=None, monitoring_operator_token="operator-test")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    url = f"/api/monitoring/status?computer_id={computer.id}"
    assert api("GET", url).status_code in (401, 403)
    response = api("GET", url, headers={"Authorization": "Bearer operator-test"})
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert not item["advanced"]["is_stale"]
    assert item["advanced"]["data"]["software"][0]["name"] == "Test Editor"
    assert len(item["resource_history"]) == 1
    # Retrying the same observation does not create another history point.
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    assert db_session.query(ResourceSample).filter_by(computer_id=computer.id).count() == 1


def test_legacy_agent_and_invalid_telemetry_do_not_break_basic_ingestion(api, db_session):
    computer, token = create_pilot_computer(db_session)
    headers = {"Authorization": f"Bearer {token}"}
    payload = diagnostic_payload(["cpu_usage", "ram_usage"])
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    assert db_session.get(MonitoringSnapshot, computer.id) is None

    for change in ({"software": [{"name": "token=secret", "category": "desktop", "source": "installed"}]},
                   {"battery": {"state": "available", "percent": 101}},
                   {"inventory_checked_at": "2000-01-01T00:00:00Z"},
                   {"activity": [{"name": "app", "state": "window", "count": 1, "title": "private"}]}):
        response = api("POST", "/api/agent/diagnostics", headers=headers,
                       json={**payload, "telemetry": {**telemetry(), **change}})
        assert response.status_code == 422
    assert db_session.get(MonitoringSnapshot, computer.id) is None


def test_windows_activity_explanations_are_validated_and_persisted(api, db_session):
    computer, token = create_pilot_computer(db_session)
    headers = {"Authorization": f"Bearer {token}"}
    payload = {**diagnostic_payload(["cpu_usage"]), "telemetry": {
        **telemetry(), "activity_state": "partial",
        "activity_issues": ["activity_limit", "process_identity_unavailable"],
        "software": [{"name": "Test Editor", "category": "desktop", "source": "installed",
                      "process_key": "editor.exe", "running_state": "not_running"}],
    }}
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    snapshot = db_session.get(MonitoringSnapshot, computer.id).payload
    assert snapshot["software"][0]["running_state"] == "not_running"
    assert snapshot["activity_issues"] == ["activity_limit", "process_identity_unavailable"]
    payload["telemetry"]["activity_issues"] = ["unverified_reason"]
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 422


def test_icon_collection_status_is_validated_and_stored(api, db_session):
    computer, token = create_pilot_computer(db_session)
    headers = {"Authorization": f"Bearer {token}"}
    status = {"state": "partial", "desktop_total": 2, "desktop_with_icons": 1, "activity_with_icons": 1}
    payload = {**diagnostic_payload(["cpu_usage"]), "telemetry": {**telemetry(), "icon_collection": status}}
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    assert db_session.get(MonitoringSnapshot, computer.id).payload["icon_collection"] == status
    status["desktop_with_icons"] = 3
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 422


def test_history_view_is_bounded_and_snapshot_is_stale(db_session):
    computer, _ = create_pilot_computer(db_session)
    now = utc_now()
    db_session.add(MonitoringSnapshot(computer_id=computer.id, checked_at=now - timedelta(hours=1), payload=telemetry()))
    db_session.add_all(ResourceSample(computer_id=computer.id, checked_at=now - timedelta(seconds=i * 60),
                                      cpu_percent=25, ram_percent=40) for i in range(HISTORY_LIMIT + 2))
    db_session.commit()
    snapshot, history = telemetry_view(db_session, computer.id, now, 900)
    assert snapshot["is_stale"]
    assert len(history) == 120
    assert history[0]["checked_at"] < history[-1]["checked_at"]
    assert all(row["checked_at"] >= now - timedelta(hours=24) for row in history)


def test_capability_reports_are_authenticated_and_do_not_erase_inventory(api, db_session, monkeypatch):
    from app.models import AgentMonitoringCapability
    computer, token = create_pilot_computer(db_session)
    payload = diagnostic_payload(["cpu_usage"])
    headers = {"Authorization": f"Bearer {token}"}
    assert api("POST", "/api/agent/diagnostics", json={**payload, "extended_monitoring_enabled": True}).status_code == 401
    assert db_session.get(AgentMonitoringCapability, computer.id) is None
    assert api("POST", "/api/agent/diagnostics", headers=headers,
               json={**payload, "extended_monitoring_enabled": False, "telemetry": telemetry()}).status_code == 422
    assert api("POST", "/api/agent/diagnostics", headers=headers,
               json={**payload, "extended_monitoring_enabled": True, "telemetry": telemetry()}).status_code == 200
    assert db_session.get(AgentMonitoringCapability, computer.id).extended_enabled is True
    assert api("POST", "/api/agent/diagnostics", headers=headers,
               json={**payload, "extended_monitoring_enabled": False}).status_code == 200
    assert db_session.get(AgentMonitoringCapability, computer.id).extended_enabled is False
    assert db_session.get(MonitoringSnapshot, computer.id).payload["software"][0]["name"] == "Test Editor"
    # Legacy agents omit capability metadata and still report basic diagnostics.
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    settings = Settings(_env_file=None, monitoring_operator_token="operator-test")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    response = api("GET", f"/api/monitoring/status?computer_id={computer.id}",
                   headers={"Authorization": "Bearer operator-test"})
    assert response.json()["items"][0]["extended_monitoring_state"] == "disabled"
