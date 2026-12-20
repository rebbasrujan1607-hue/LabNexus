import base64
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys

import pytest

from PIL import Image, PngImagePlugin

from app.config import Settings
from app.models import AgentCredential, Computer, ComputerIcon, MonitoringIcon, MonitoringSnapshot
from app.routes import monitoring as routes
from app.services.monitoring import MONITORING_SESSION_COOKIE
from test_advanced_monitoring import telemetry
from test_monitoring_api import create_pilot_computer, diagnostic_payload


def icon(size=(64, 64), metadata=False):
    out = BytesIO()
    info = PngImagePlugin.PngInfo()
    if metadata:
        info.add_text("private", "not for storage")
    Image.new("RGBA", size, (38, 130, 220, 180)).save(out, "PNG", pnginfo=info)
    raw = out.getvalue()
    digest = sha256(raw).hexdigest()
    return digest, {"sha256": digest, "png_base64": base64.b64encode(raw).decode()}


def test_icons_are_authenticated_scoped_persistent_and_deduplicated(api, db_session, monkeypatch):
    first, token = create_pilot_computer(db_session)
    second = Computer(lab_id=first.lab_id, pc_code="OTHER-ICON", status="unchecked", is_demo=False)
    db_session.add(second)
    db_session.flush()
    other = "other-test-agent"
    db_session.add(AgentCredential(computer_id=second.id, token_hash=sha256(other.encode()).hexdigest(), is_active=True))
    db_session.commit()
    digest, item = icon()
    headers = {"Authorization": f"Bearer {token}"}
    other_headers = {"Authorization": f"Bearer {other}"}
    assert api("POST", "/api/agent/icons", json={"icons": [item]}).status_code == 401
    assert api("POST", "/api/agent/icons/check", headers=headers, json={"hashes": [digest]}).json()["missing"] == [digest]
    assert api("POST", "/api/agent/icons", headers=headers, json={"icons": [item]}).status_code == 200
    assert api("POST", "/api/agent/icons", headers=headers, json={"icons": [item]}).status_code == 200
    assert api("POST", "/api/agent/icons/check", headers=other_headers, json={"hashes": [digest]}).json()["missing"] == [digest]
    assert api("POST", "/api/agent/icons", headers=other_headers, json={"icons": [item]}).status_code == 200
    assert db_session.query(MonitoringIcon).count() == 1
    assert db_session.query(ComputerIcon).count() == 2
    settings = Settings(_env_file=None, monitoring_operator_token="operator-test")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    url = f"/api/monitoring/icons/{first.id}/{digest}"
    assert api("GET", url).status_code in (401, 403)
    operator = {"Authorization": "Bearer operator-test"}
    response = api("GET", url, headers=operator)
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"].startswith("private")
    assert api("GET", url, headers={**operator, "If-None-Match": response.headers["etag"]}).status_code == 304
    assert api("GET", f"/api/monitoring/icons/999999/{digest}", headers=operator).status_code == 404
    assert api("GET", url, headers=headers).status_code in (401, 403)
    session = api("POST", "/api/monitoring/session", json={"operator_token": "operator-test"})
    assert session.status_code == 200
    cookie = session.cookies.get(MONITORING_SESSION_COOKIE)
    assert cookie
    assert api("GET", url, staff_role="admin",
               headers={"Cookie": f"{MONITORING_SESSION_COOKIE}={cookie}"}).status_code == 200
    # The test computer's lab was created after faculty lab assignments.
    assert api("GET", url, staff_role="faculty",
               headers={"Cookie": f"{MONITORING_SESSION_COOKIE}={cookie}"}).status_code == 404


def test_invalid_images_rejected_and_unowned_references_removed(api, db_session):
    computer, token = create_pilot_computer(db_session)
    headers = {"Authorization": f"Bearer {token}"}
    digest, good = icon()
    _, small = icon((32, 32))
    _, metadata = icon(metadata=True)
    for item in (small, metadata, {**good, "sha256": "0" * 64}, {**good, "png_base64": "%%%"}):
        assert api("POST", "/api/agent/icons", headers=headers, json={"icons": [item]}).status_code == 422
    assert db_session.query(MonitoringIcon).count() == 0
    data = telemetry()
    data["software"][0]["icon_sha256"] = digest
    payload = {**diagnostic_payload(["cpu_usage"]), "telemetry": data}
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    assert "icon_sha256" not in db_session.get(MonitoringSnapshot, computer.id).payload["software"][0]
    assert api("POST", "/api/agent/icons", headers=headers, json={"icons": [good]}).status_code == 200
    assert api("POST", "/api/agent/diagnostics", headers=headers, json=payload).status_code == 200
    db_session.expire_all()
    assert db_session.get(MonitoringSnapshot, computer.id).payload["software"][0]["icon_sha256"] == digest
    without_refs = telemetry()
    assert api("POST", "/api/agent/diagnostics", headers=headers, json={
        **diagnostic_payload(["cpu_usage"]), "telemetry": without_refs,
        "icon_references_unchanged": True}).status_code == 200
    db_session.expire_all()
    assert db_session.get(MonitoringSnapshot, computer.id).payload["software"][0]["icon_sha256"] == digest
    without_refs["software"][0]["name"] = "Different app"
    assert api("POST", "/api/agent/diagnostics", headers=headers, json={
        **diagnostic_payload(["cpu_usage"]), "telemetry": without_refs,
        "icon_references_unchanged": True}).status_code == 200
    db_session.expire_all()
    assert "icon_sha256" not in db_session.get(MonitoringSnapshot, computer.id).payload["software"][0]
    assert api("POST", "/api/agent/diagnostics", headers=headers, json={
        **payload, "icon_references_unchanged": True}).status_code == 422


@pytest.mark.skipif(sys.platform != "darwin" or not Path("/System/Applications/Notes.app").exists(),
                    reason="requires a macOS system bundle")
def test_native_macos_icon_round_trip_to_isolated_database(api, db_session, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "lab-agent"))
    from application_icons import _mac_extract
    path = "/System/Applications/Notes.app"
    raw = _mac_extract([path])[path]
    digest = sha256(raw).hexdigest()
    computer, token = create_pilot_computer(db_session)
    agent = {"Authorization": f"Bearer {token}"}
    assert api("POST", "/api/agent/icons", headers=agent, json={"icons": [
        {"sha256": digest, "png_base64": base64.b64encode(raw).decode()}]}).status_code == 200
    data = telemetry()
    data["software"][0].update(name="Notes", icon_sha256=digest)
    assert api("POST", "/api/agent/diagnostics", headers=agent, json={
        **diagnostic_payload(["cpu_usage"]), "telemetry": data}).status_code == 200
    settings = Settings(_env_file=None, monitoring_operator_token="operator-test")
    monkeypatch.setattr(routes, "get_settings", lambda: settings)
    response = api("GET", f"/api/monitoring/icons/{computer.id}/{digest}",
                   headers={"Authorization": "Bearer operator-test"})
    assert response.status_code == 200 and response.content == raw
