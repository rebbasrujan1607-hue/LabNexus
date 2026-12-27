"""Phase 5: real disposable PostgreSQL and a separately running HTTPS API.

The explicit test profile and test CA are required; never point at a live URL.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import Barrier
from uuid import uuid4
from zipfile import ZipFile
import base64
import json
import os
import ssl
import sys

import httpx
import pytest
from sqlalchemy import delete, func, select, update

from app.config import get_settings
from app.database import SessionLocal, initialize_database
from app.models import (AgentCredential, AgentEnrollment, CloudAgentReport, CloudRateBucket,
                        Computer, Diagnostic, Laboratory, StaffLab)
from app.models.base import utc_now
from app.services.cloud_access import create_cloud_staff, provision_initial_admin

settings = get_settings()
CA = os.environ.get("LABNEXUS_PHASE5_TLS_CA")
ORIGIN = settings.app_public_base_url
pytestmark = pytest.mark.skipif(not (settings.is_cloud_runtime and settings.cloud_agent_enabled and CA),
                                reason="Requires disposable PostgreSQL and isolated HTTPS test API")
PASSWORD = "synthetic agent test passphrase"
AGENT = Path(__file__).resolve().parents[2] / "lab-agent"


@pytest.fixture(autouse=True)
def isolate_external_providers(monkeypatch):
    # Override the shared no-network fixture solely for this verified HTTPS origin.
    original = httpx.HTTPTransport.handle_request
    def restricted(self, request):
        assert str(request.url).startswith(ORIGIN.rstrip("/") + "/")
        return original(self, request)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", restricted)


def client():
    return httpx.Client(base_url=ORIGIN, verify=ssl.create_default_context(cafile=CA),
                        trust_env=False, follow_redirects=False, timeout=30)


@pytest.fixture(scope="module")
def labs():
    initialize_database(demo_mode=False)
    initialize_database(demo_mode=False)
    with SessionLocal.begin() as db:
        a, b, demo = [Laboratory(lab_code="P5-" + code, name="Synthetic " + code, location="Test", is_demo=is_demo)
                      for code, is_demo in [("A", False), ("B", False), ("D", True)]]
        db.add_all([a,b,demo])
        db.flush()
        provision_initial_admin(db, "p5-admin", PASSWORD)
        for name, role, lab in [("assistant", "lab_assistant", a), ("faculty", "faculty", a), ("other", "lab_assistant", b)]:
            staff = create_cloud_staff(db, "p5-" + name, PASSWORD, role)
            db.add(StaffLab(staff_id=staff.id, lab_id=lab.id))
        db.add(Computer(lab_id=demo.id, pc_code="DEMO-P5", is_demo=True))
        return a.id, b.id, demo.id


@pytest.fixture(autouse=True)
def reset_limits(labs):
    with SessionLocal.begin() as db:
        db.execute(delete(CloudRateBucket))


@contextmanager
def signed(role="assistant"):
    with client() as c:
        r = c.post("/api/staff/session", headers={"Origin":ORIGIN},
                   json={"username":"p5-"+role, "password":PASSWORD})
        assert r.status_code == 200
        c.headers.update({"Origin":ORIGIN,"X-CSRF-Token":r.json()["csrf_token"]})
        yield c


def package(response):
    assert response.status_code in (200,201), response.status_code
    assert "no-store" in response.headers["cache-control"]
    with ZipFile(BytesIO(response.content)) as z:
        names = z.namelist()
        assert not any(name.endswith("labnexus-ca.pem") for name in names)
        config_path = next(name for name in names if name.endswith("config.json"))
        values = json.loads(z.read(config_path))
        assert values["runtime_mode"] == "cloud"
        assert values["expected_computer_id"] == int(response.headers["X-LabNexus-Computer-Id"])
        assert not values.get("agent_token")
        assert values["server_url"] == ORIGIN
        return values


def provision(labs, role="assistant", lab_idx=0):
    with signed(role) as c:
        r = c.post("/api/monitoring/devices", json={"lab_id":labs[lab_idx],
            "pc_code":"P5-" + uuid4().hex[:12], "display_name":"Synthetic PC", "operating_system":"Linux"})
        return package(r)


def enroll(values):
    with client() as c:
        r = c.post("/api/agent/enroll", json={"enrollment_token":values["enrollment_token"]})
        assert r.status_code == 200, r.status_code
        assert r.json()["computer_id"] == values["expected_computer_id"]
        assert r.json()["pc_code"] == values["computer_code"]
        return r.json()["agent_token"]


def post(path, token, payload, **kwargs):
    with client() as c:
        return c.post("/api/agent/" + path, json=payload, headers={"Authorization":"Bearer "+token, **kwargs})


def heartbeat(token, extended=False, icons=False, hostname=False):
    return post("heartbeat", token, {"operating_system":"Synthetic Linux", "hostname":"synthetic-host" if hostname else None,
        "extended_monitoring_enabled":extended, "application_icons_enabled":icons, "hostname_reporting_enabled":hostname})


def report(extended=False, telemetry=None):
    data = {"report_id":str(uuid4()), "extended_monitoring_enabled":extended, "diagnostics":[
        {"check_name":"cpu_usage", "check_category":"hardware", "result":"warning", "measured_value":90,
         "metric_data":{"utilization_percent":90, "warning_threshold":85}, "checked_at":utc_now().isoformat()},
        {"check_name":"ram_usage", "check_category":"hardware", "result":"passed", "measured_value":20,
         "checked_at":utc_now().isoformat()}]}
    if telemetry is not None:
        data["telemetry"] = telemetry
    return data


def test_real_agent_enrollment_and_dashboard(labs,tmp_path,monkeypatch):
    values = provision(labs)
    grant = values["enrollment_token"]
    monkeypatch.syspath_prepend(str(AGENT))
    from config import load_config
    from client import LabNexusClient
    values["cloud_test_ca_bundle"] = CA
    tmp_path.chmod(0o700)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(values)); path.chmod(0o600)
    agent = LabNexusClient(load_config(path))
    config = agent.ensure_enrolled(path)
    saved = json.loads(path.read_text())
    assert "enrollment_token" not in saved and saved["credential_origin"] == ORIGIN
    assert path.stat().st_mode & 0o077 == 0
    assert agent.send_heartbeat({"name":"Linux","version":"test","architecture":"test"})
    data = report()
    assert agent.send_diagnostics(data["diagnostics"], extended_monitoring_enabled=False)["accepted"] == 2
    with SessionLocal() as db:
        credential = db.scalar(select(AgentCredential).where(AgentCredential.computer_id==config.expected_computer_id))
        assert credential.runtime_mode == "cloud" and credential.token_hash == sha256(config.agent_token.encode()).hexdigest()
        created = db.scalar(select(AgentEnrollment).where(AgentEnrollment.computer_id==config.expected_computer_id))
        assert created.consumed_at and created.token_hash == sha256(grant.encode()).hexdigest()
        assert created.expires_at-created.created_at == timedelta(minutes=15)
    with signed("faculty") as c:
        r = c.get("/api/monitoring/status")
        assert r.status_code == 200
        device = next(row for row in r.json()["items"] if row["computer_id"]==config.expected_computer_id)
        assert device["connection_status"] == "connected" and len(device["diagnostics"]) == 2
        assert device["advanced"] is None
    with signed("other") as c:
        assert config.expected_computer_id not in {row["computer_id"] for row in c.get("/api/monitoring/status").json()["items"]}
    with client() as c:
        assert c.get("/api/monitoring/status").status_code == 401
        assert c.post("/api/agent/enroll",json={"enrollment_token":grant}).status_code == 401


def test_token_expiry_and_wrong_profile(labs):
    values = provision(labs)
    with SessionLocal.begin() as db:
        db.execute(update(AgentEnrollment).where(AgentEnrollment.computer_id==values["expected_computer_id"]).values(expires_at=utc_now()-timedelta(seconds=1)))
    with client() as c:
        assert c.post("/api/agent/enroll",json={"enrollment_token":values["enrollment_token"]}).status_code==401
        assert c.post("/api/agent/enroll",json={"enrollment_token":"A"*43}).status_code==401
    values=provision(labs)
    with SessionLocal.begin() as db:
        db.execute(update(AgentEnrollment).where(AgentEnrollment.computer_id==values["expected_computer_id"]).values(runtime_mode="local"))
    with client() as c:
        assert c.post("/api/agent/enroll",json={"enrollment_token":values["enrollment_token"]}).status_code==401


def test_concurrent_enrollment_and_idempotent_report(labs):
    values=provision(labs)
    barrier=Barrier(5)
    def attempt(_):
        with client() as c:
            barrier.wait(timeout=10)
            r=c.post("/api/agent/enroll",json={"enrollment_token":values["enrollment_token"]})
            return r.status_code, r.json().get("agent_token")
    with ThreadPoolExecutor(max_workers=5) as pool:
        results=list(pool.map(attempt,range(5)))
    assert sorted(status for status,_ in results)==[200,401,401,401,401]
    token=next(token for status,token in results if status==200)
    assert heartbeat(token).status_code==200
    data=report()
    with ThreadPoolExecutor(max_workers=5) as pool:
        results=list(pool.map(lambda _:post("diagnostics",token,data),range(5)))
    assert all(r.status_code==200 for r in results), [r.status_code for r in results]
    assert len({r.json()["received_at"] for r in results})==1
    data["diagnostics"][0]["result"]="passed"
    assert post("diagnostics",token,data).status_code==409
    with SessionLocal() as db:
        pc=values["expected_computer_id"]
        assert db.scalar(select(func.count()).select_from(Diagnostic).where(Diagnostic.computer_id==pc))==2
        assert db.scalar(select(func.count()).select_from(CloudAgentReport).where(CloudAgentReport.computer_id==pc))==1


def test_permissions_rotation_revocation_and_history(labs):
    values=provision(labs); token=enroll(values); pc=values["expected_computer_id"]
    assert heartbeat(token).status_code==200
    assert post("diagnostics",token,report()).status_code==200
    for role in ("faculty","other"):
        with signed(role) as c:
            assert c.post(f"/api/monitoring/devices/{pc}/rotate",json={"confirm":True}).status_code in (403,404)
            assert c.post(f"/api/monitoring/devices/{pc}/revoke",json={"confirm":True}).status_code in (403,404)
    with signed() as c:
        assert c.post("/api/monitoring/devices",json={"lab_id":labs[1],"pc_code":"NO","display_name":"No","operating_system":"Linux"}).status_code==404
        assert c.post(f"/api/monitoring/devices/{pc}/rotate",json={"confirm":True},headers={"X-CSRF-Token":"wrong"}).status_code==403
        rotated=package(c.post(f"/api/monitoring/devices/{pc}/rotate",json={"confirm":True}))
        assert rotated["expected_computer_id"]==pc
        assert heartbeat(token).status_code==401
        new=enroll(rotated)
        assert new!=token and heartbeat(new).status_code==200
        assert c.post(f"/api/monitoring/devices/{pc}/revoke",json={"confirm":True}).status_code==200
        assert heartbeat(new).status_code==401
        assert post("diagnostics",new,report()).status_code==401
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Diagnostic).where(Diagnostic.computer_id==pc))==2


def test_privacy_icons_and_staleness(labs):
    from PIL import Image
    values=provision(labs); token=enroll(values); pc=values["expected_computer_id"]
    png=BytesIO(); Image.new("RGBA",(64,64),(20,40,80,255)).save(png,format="PNG")
    digest=sha256(png.getvalue()).hexdigest()
    icon={"icons":[{"sha256":digest,"png_base64":base64.b64encode(png.getvalue()).decode()}]}
    assert heartbeat(token).status_code==200
    assert post("icons/check",token,{"hashes":[digest]}).status_code==403
    assert post("icons",token,icon).status_code==403
    telemetry={"software":[{"name":"Synthetic App","category":"desktop","source":"installed","icon_sha256":digest}],
       "desktop_state":"available","package_state":"unsupported","activity":[{"name":"Synthetic App","state":"window","count":1,"icon_sha256":digest}],
       "activity_state":"available","battery":{"state":"not_applicable"}}
    assert post("diagnostics",token,report(True,telemetry)).status_code==403
    assert heartbeat(token,True,True,True).status_code==200
    assert post("icons/check",token,{"hashes":[digest]}).status_code==200
    assert post("icons",token,icon).status_code==200
    r=post("diagnostics",token,report(True,telemetry))
    assert r.status_code==200, r.status_code
    with signed("faculty") as c:
        r=c.get(f"/api/monitoring/status?computer_id={pc}")
        device=next(row for row in r.json()["items"] if row["computer_id"]==pc)
        assert device["advanced"]["data"]["software"][0]["name"]=="Synthetic App"
        assert c.get(f"/api/monitoring/icons/{pc}/{digest}").status_code==200
    with signed("other") as c:
        assert c.get(f"/api/monitoring/icons/{pc}/{digest}").status_code==404
    assert heartbeat(token).status_code==200
    with signed("faculty") as c:
        device=next(row for row in c.get(f"/api/monitoring/status?computer_id={pc}").json()["items"] if row["computer_id"]==pc)
        assert device["advanced"] is None
        assert c.get(f"/api/monitoring/icons/{pc}/{digest}").status_code==404
    with SessionLocal.begin() as db:
        db.execute(update(Computer).where(Computer.id==pc).values(last_seen_at=utc_now()-timedelta(days=1)))
        # Diagnostics are append-only; add a separate older supported observation.
        db.add(Diagnostic(computer_id=pc, check_name="disk_space", check_category="hardware", result="unsupported",
                          data_source="agent", is_demo=False, checked_at=utc_now()-timedelta(hours=2)))
    with signed("faculty") as c:
        device=next(row for row in c.get(f"/api/monitoring/status?computer_id={pc}").json()["items"] if row["computer_id"]==pc)
        assert device["connection_status"]=="offline"
        assert any(row["is_stale"] and row["result"]=="unsupported" for row in device["diagnostics"])


@pytest.mark.parametrize("headers", [{"Origin":ORIGIN},{"Cookie":"test=1"},{"X-Forwarded-Proto":"https"},{"Sec-Fetch-Site":"same-origin"}])
def test_agent_transport_headers(labs,headers):
    token=enroll(provision(labs))
    assert post("heartbeat",token,{},**headers).status_code==403


def test_tls_payload_and_credential_failures(labs):
    token=enroll(provision(labs))
    with httpx.Client(base_url=ORIGIN,verify=ssl.create_default_context(),trust_env=False,timeout=5) as c:
        with pytest.raises(httpx.ConnectError):
            c.get("/api/health")
    assert heartbeat("A"*43).status_code==401
    assert heartbeat(token).status_code==200
    malformed=report(); malformed["diagnostics"][0]["result"]="bad"
    assert post("diagnostics",token,malformed).status_code==422
    duplicate=report(); duplicate["diagnostics"].append(duplicate["diagnostics"][0])
    assert post("diagnostics",token,duplicate).status_code==422
    with client() as c:
        assert c.post("/api/agent/diagnostics",content=b"x"*1050000,headers={"Content-Type":"application/json","Authorization":"Bearer "+token}).status_code==413
        assert c.post("/api/agent/heartbeat?token=not-a-token",json={},headers={"Authorization":"Bearer "+token}).status_code==403


def test_retirement_and_local_credentials_rejected(labs):
    values=provision(labs); token=enroll(values); pc=values["expected_computer_id"]
    assert heartbeat(token).status_code==200
    with SessionLocal.begin() as db:
        db.execute(update(AgentCredential).where(AgentCredential.computer_id==pc).values(runtime_mode="local"))
    assert heartbeat(token).status_code==401
    with SessionLocal.begin() as db:
        db.execute(update(AgentCredential).where(AgentCredential.computer_id==pc).values(runtime_mode="cloud"))
    with signed() as c:
        assert c.request("DELETE",f"/api/monitoring/devices/{pc}",json={"confirm":True}).status_code==200
        assert c.get(f"/api/monitoring/status?computer_id={pc}").status_code==404
    assert heartbeat(token).status_code==401


def test_certificate_hostname_mismatch():
    import socket
    from urllib.parse import urlsplit
    origin=urlsplit(ORIGIN)
    ctx=ssl.create_default_context(cafile=CA)
    with socket.create_connection((origin.hostname,origin.port),timeout=5) as transport:
        with pytest.raises(ssl.SSLCertVerificationError):
            with ctx.wrap_socket(transport,server_hostname="not-the-test-host.invalid"):
                pass


def test_concurrent_device_rate_limit(labs):
    import hmac
    from sqlalchemy import text
    values=provision(labs); token=enroll(values); pc=values["expected_computer_id"]
    key=hmac.new(settings.cloud_rate_limit_secret.get_secret_value().encode(),
                 f"cloud-agent-device:{pc}".encode(),sha256).hexdigest()
    with SessionLocal.begin() as db:
        window=int(db.scalar(text("SELECT floor(extract(epoch FROM clock_timestamp()) / 60)")))
        # If this short test crosses a minute boundary it still observes a
        # single remaining slot in each of the two possible windows.
        db.add_all([CloudRateBucket(key=key,window_start=w,hits=119) for w in (window,window+1)])
    with ThreadPoolExecutor(max_workers=5) as pool:
        statuses=list(pool.map(lambda _:heartbeat(token).status_code,range(5)))
    assert statuses.count(200) in (1,2) and statuses.count(429)>=3
