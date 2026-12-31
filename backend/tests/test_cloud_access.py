"""Cloud authorization tests; real disposable PostgreSQL only, no institutional data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.config import get_settings
from app.database import SessionLocal, initialize_database
from app.main import app
from app.models import AgentCredential, CloudRateBucket, CloudStaffIdentity, Computer, Diagnostic, ExaminationProfile, Laboratory, StaffLab, StaffSession
from app.models.base import utc_now
from app.services.cloud_access import CLOUD_COOKIE, create_cloud_staff, hash_token, provision_initial_admin, rate_limit

pytestmark = pytest.mark.skipif(not get_settings().cloud_isolated_test, reason="Requires explicitly isolated cloud PostgreSQL profile")
ORIGIN = "https://labnexus.test"
PASSWORD = "synthetic test passphrase only"


@pytest.fixture(scope="module")
def records():
    initialize_database(demo_mode=False)
    with SessionLocal.begin() as db:
        labs = [Laboratory(lab_code=code, name=code, location="Synthetic", is_demo=demo)
                for code, demo in [("SYN-A", False), ("SYN-B", False), ("SYN-DEMO", True)]]
        db.add_all(labs)
        db.flush()
        pcs = [Computer(lab_id=lab.id, pc_code="PC-1", is_demo=lab.is_demo) for lab in labs]
        db.add_all(pcs)
        admin = provision_initial_admin(db, "test-admin", PASSWORD)
        faculty = create_cloud_staff(db, "test-faculty", PASSWORD, "faculty")
        assistant = create_cloud_staff(db, "test-assistant", PASSWORD, "lab_assistant")
        other = create_cloud_staff(db, "test-other", PASSWORD, "lab_assistant")
        db.add_all([StaffLab(staff_id=faculty.id, lab_id=labs[0].id),
                    StaffLab(staff_id=assistant.id, lab_id=labs[0].id),
                    StaffLab(staff_id=other.id, lab_id=labs[1].id)])
        db.flush()
        diags = [Diagnostic(computer_id=pc.id, check_name="python_installed", check_category="software", result="passed",
                            data_source="sample" if pc.is_demo else "manual", is_demo=pc.is_demo) for pc in pcs]
        profiles = [ExaminationProfile(name="Synthetic real" if not demo else "Synthetic demo", subject="Test",
                    required_checks=[{"check_name":"python_installed","expected_result":"passed"}], is_demo=demo)
                    for demo in (False, True)]
        db.add_all(diags + profiles)
        db.add_all([AgentCredential(computer_id=pc.id, token_hash=hash_token("synthetic-credential-" + str(i)))
                    for i, pc in enumerate(pcs[:2])])
        db.flush()
        return {"diags":[d.id for d in diags], "profiles":[p.id for p in profiles], "labs": [lab.id for lab in labs], "pcs": [pc.id for pc in pcs],
                "staff": {staff.username: staff.id for staff in [admin, faculty, assistant, other]}}


@pytest.fixture(autouse=True)
def reset_limits(records):
    with SessionLocal.begin() as db:
        db.execute(delete(CloudRateBucket))


def client():
    return TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50000), raise_server_exceptions=False)


def signed(role):
    c = client()
    response = c.post("/api/staff/session", json={"username": "test-" + role, "password": PASSWORD}, headers={"Origin": ORIGIN})
    assert response.status_code == 200, response.text
    c.headers.update({"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf_token"]})
    return c, response


def test_auth_cookie_csrf_logout_rotation():
    c, response = signed("admin")
    cookie = response.headers["set-cookie"]
    for attr in ["__Host-labnexus_staff=", "HttpOnly", "Secure", "SameSite=strict", "Path=/"]:
        assert attr in cookie
    assert "Domain=" not in cookie
    assert response.headers["cache-control"] == "private, no-store"
    old = c.cookies.get(CLOUD_COOKIE)
    assert c.get("/api/staff/session").status_code == 200
    assert c.post("/api/staff/session/rotate", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    rotated = c.post("/api/staff/session/rotate")
    assert rotated.status_code == 200, rotated.text
    assert c.cookies.get(CLOUD_COOKIE) != old
    assert client().get("/api/staff/session", headers={"Cookie": f"{CLOUD_COOKIE}={old}"}).status_code == 401
    c.headers["X-CSRF-Token"] = rotated.json()["csrf_token"]
    assert c.delete("/api/staff/session").status_code == 200
    assert c.get("/api/staff/session").status_code == 401


@pytest.mark.parametrize("headers", [{"Origin":"https://evil.test"}, {"X-Forwarded-Proto":"https"},
    {"Forwarded":"for=127.0.0.1"}, {"Host":"evil.test"}, {"Sec-Fetch-Site":"cross-site"}])
def test_untrusted_transport(headers):
    assert client().get("/api/health", headers=headers).status_code == 403


def test_bad_password_and_rate_limit():
    c = client()
    for i in range(9):
        r = c.post("/api/staff/session", json={"username":"nonexistent", "password":"incorrect"}, headers={"Origin":ORIGIN})
        assert r.status_code == (401 if i < 8 else 429)
    with SessionLocal() as db:
        assert max(db.scalars(select(CloudRateBucket.hits))) >= 8


def test_expiry_and_revocation(records):
    c, _ = signed("faculty")
    token = c.cookies.get(CLOUD_COOKIE)
    with SessionLocal.begin() as db:
        db.execute(update(StaffSession).where(StaffSession.token_hash == hash_token(token)).values(expires_at=utc_now()-timedelta(seconds=1)))
    assert c.get("/api/dashboard").status_code == 401
    c, _ = signed("faculty")
    second, _ = signed("faculty")
    assert c.delete("/api/staff/session/all").status_code == 200
    assert second.get("/api/dashboard").status_code == 401


@pytest.mark.parametrize("path", ["/api/dashboard", "/api/labs", "/api/computers", "/api/faults", "/api/repairs",
    "/api/knowledge-base", "/api/diagnostics", "/api/exam-profiles", "/api/analytics", "/api/monitoring/devices",
    "/api/monitoring/session", "/api/voice/status", "/api/complaints", "/api/staff/labs"])
def test_direct_unauthorized(path):
    assert client().get(path).status_code == 401


@pytest.mark.parametrize("role,count", [("admin",2), ("faculty",1), ("assistant",1), ("other",1)])
def test_read_matrix(records, role, count):
    c, _ = signed(role)
    for path in ["/api/labs", "/api/computers", "/api/faults", "/api/repairs", "/api/knowledge-base",
                 "/api/diagnostics", "/api/exam-profiles", "/api/analytics", "/api/monitoring/devices",
                 "/api/monitoring/session", "/api/voice/status", "/api/complaints/staff", "/api/dashboard"]:
        r = c.get(path)
        assert r.status_code == 200, (path, r.text)
    for path in ["/api/labs", "/api/computers"]:
        data = c.get(path).json()
        assert data["total"] == len(data["items"]) == count
        assert all(not row["is_demo"] for row in data["items"])
    assert c.get("/api/dashboard").json()["total_computers"] == count
    assert c.get("/api/staff/accounts").status_code == (200 if role == "admin" else 403)
    assert c.get("/api/users").status_code == (200 if role == "admin" else 403)
    own = 1 if role == "other" else 0
    assert c.get(f"/api/computers/{records['pcs'][own]}").status_code == 200
    assert c.get(f"/api/computers/{records['pcs'][2]}").status_code == 404
    if role != "admin":
        assert c.get(f"/api/computers/{records['pcs'][1-own]}").status_code == 404
        assert c.get(f"/api/dashboard?lab_id={records['labs'][1-own]}").status_code == 404
        assert c.patch(f"/api/staff/computers/{records['pcs'][1-own]}", json={"display_name":"forbidden"}).status_code in (403,404)


def test_student_privacy(records):
    a, _ = signed("admin")
    lab, other, _ = records["labs"]
    pc, other_pc, _ = records["pcs"]
    r = a.post(f"/api/staff/labs/{lab}/student-access", json={"expires_in_minutes":30})
    assert r.status_code == 201, r.text
    anonymous = client()
    assert anonymous.get("/api/complaints/labs").status_code == 401
    anonymous.headers.update({"X-LabNexus-Student-Access":r.json()["access_code"], "Origin":ORIGIN})
    assert [row["id"] for row in anonymous.get("/api/complaints/labs").json()] == [lab]
    assert anonymous.get(f"/api/complaints/labs/{other}/computers").status_code == 404
    assert anonymous.get("/api/complaints").status_code == 401
    payload = {"lab_id":lab, "computer_id":pc, "category":"software", "description":"Synthetic login issue"}
    one = anonymous.post("/api/complaints", json=payload)
    two = anonymous.post("/api/complaints", json=payload)
    assert one.status_code == two.status_code == 201
    assert one.json() == two.json() == {"accepted":True,"status":"pending"}
    assert anonymous.post("/api/complaints", json={**payload,"lab_id":other,"computer_id":other_pc}).status_code == 404
    assert anonymous.post("/api/complaints", json={**payload,"name":"test"}).status_code == 422
    faculty, _ = signed("faculty")
    assistant, _ = signed("assistant")
    other_staff, _ = signed("other")
    rows = faculty.get("/api/complaints/staff").json()
    assert len(rows) == 1
    assert other_staff.get("/api/complaints/staff").json() == []
    assert faculty.post(f"/api/complaints/{rows[0]['id']}/solve").status_code == 403
    assert assistant.post(f"/api/complaints/{rows[0]['id']}/solve").status_code == 200
    assert a.delete(f"/api/staff/labs/{lab}/student-access").status_code == 200
    assert anonymous.get("/api/complaints/labs").status_code == 401


def test_maintenance_provenance(records):
    f, _ = signed("faculty")
    assistant, _ = signed("assistant")
    other, _ = signed("other")
    payload = {"computer_id":records["pcs"][0], "title":"Synthetic printer fault", "description":"Paper jam", "reported_symptoms":"Paper jam"}
    assert f.post("/api/faults",json={**payload,"computer_id":records["pcs"][1]}).status_code == 404
    r = f.post("/api/faults",json=payload,headers={"X-Demo-Actor-Id":"99999"})
    assert r.status_code == 201, r.text
    fault = r.json()
    with SessionLocal() as db:
        assert fault["reported_by_id"] == db.get(CloudStaffIdentity, records["staff"]["test-faculty"]).user_id
    assert other.get(f"/api/faults/{fault['id']}").status_code == 404
    repair_data = {"fault_id":fault["id"],"repair_description":"Removed jam"}
    assert f.post("/api/repairs", json=repair_data).status_code == 403
    r = assistant.post("/api/repairs",json=repair_data)
    assert r.status_code == 201, r.text
    repair = r.json()
    assert other.get(f"/api/repairs/{repair['id']}").status_code == 404
    verification = {"outcome":"verified","verification_details":"Printed test page","confirmed":True}
    assert other.post(f"/api/repairs/{repair['id']}/verify",json=verification).status_code == 404
    r = assistant.post(f"/api/repairs/{repair['id']}/verify",json=verification)
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        actor = db.get(CloudStaffIdentity, records["staff"]["test-assistant"]).user_id
        assert r.json()["performed_by_id"] == r.json()["verified_by_id"] == actor
    own = assistant.get("/api/knowledge-base").json()
    assert own["total"] == 1
    kid = own["items"][0]["id"]
    assert other.get(f"/api/knowledge-base/{kid}").status_code == 404
    assert other.get("/api/knowledge-base").json()["total"] == 0
    assert assistant.get("/api/dashboard").json()["verified_repairs"] == 1
    assert other.get("/api/dashboard").json()["verified_repairs"] == 0
    assert other.get("/api/faults").json()["total"] == 0
    search = assistant.post("/api/solutions/search",json={"query":"printer paper jam"})
    assert search.status_code == 200 and search.json()["demo_data"] is False
    assert other.post("/api/solutions/search",json={"query":"printer paper jam"}).json()["items"] == []


def test_agent_shared_operator_blocked():
    c, _ = signed("admin")
    for path in ["/api/agent/enroll","/api/agent/heartbeat","/api/agent/diagnostics","/api/agent/report","/api/monitoring/session","/api/monitoring/devices"]:
        assert c.post(path,json={}).status_code == 403
    assert c.post("/api/voice/interpret",json={"text":"check PC-1","external_ai_consent":True}).status_code == 403


def test_concurrent_persistent_rate_limit():
    barrier = Barrier(12)
    def attempt(_):
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            try:
                rate_limit(db,get_settings(),("synthetic-concurrency",5))
                return 200
            except HTTPException as exc:
                return exc.status_code
    with ThreadPoolExecutor(12) as pool:
        results = list(pool.map(attempt,range(12)))
    assert sorted(results) == [200]*5+[429]*7
    with SessionLocal() as db:
        assert list(db.scalars(select(CloudRateBucket.hits))) == [5]


def test_scoped_real_monitoring_readiness_diagnostics_voice(records):
    c, _ = signed("faculty")
    a,b,d = records["pcs"]
    lab_a,lab_b,_ = records["labs"]
    diag_a,diag_b,diag_demo = records["diags"]
    profile,demo_profile = records["profiles"]
    assert c.get(f"/api/diagnostics/{diag_a}").status_code == 200
    assert c.get(f"/api/diagnostics/{diag_b}").status_code == 404
    assert c.get(f"/api/diagnostics/{diag_demo}").status_code == 404
    assert c.get("/api/diagnostics").json()["total"] == 1
    assert c.get(f"/api/exam-profiles/{demo_profile}").status_code == 404
    r = c.post("/api/exam-readiness/check",json={"profile_id":profile,"lab_id":lab_a})
    assert r.status_code == 200, r.text
    assert r.json()["is_demo"] is False
    assert [pc["computer_id"] for pc in r.json()["computers"]] == [a]
    assert c.post("/api/exam-readiness/check",json={"profile_id":profile,"lab_id":lab_b}).status_code == 404
    assert c.post("/api/exam-readiness/check",json={"profile_id":profile,"lab_id":lab_a,"computer_ids":[b]}).status_code in (404,422)
    status = c.get("/api/monitoring/status")
    assert status.status_code == 200, status.text
    assert status.json()["total"] == 1
    assert status.json()["items"][0]["computer_id"] == a
    assert c.get(f"/api/monitoring/status?computer_id={b}").status_code == 404
    assert c.get("/api/monitoring/devices").json()["items"][0]["computer_id"] == a
    assert c.patch(f"/api/monitoring/devices/{a}",json={"display_name":"Forbidden"}).status_code == 403
    assert c.get(f"/api/analytics?lab_id={lab_b}").status_code == 404
    r = c.post("/api/voice/interpret",json={"text":"PC-1 status","computer_id":a,"laboratory_id":lab_a})
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "local_rules"
    # Unauthorized resource IDs cannot return its diagnostics, even via voice.
    r = c.post("/api/voice/interpret",json={"text":"PC-1 status","computer_id":b,"laboratory_id":lab_b})
    assert r.status_code == 404
    assert c.post("/api/solutions/search",json={"query":"printer","computer_id":b}).status_code == 404


def test_administrator_provision_and_account_revocation(records):
    with SessionLocal() as db:
        with pytest.raises(HTTPException) as err:
            provision_initial_admin(db,"second-admin",PASSWORD)
        assert err.value.status_code == 409
    a, _ = signed("admin")
    r = a.post("/api/staff/accounts",json={"username":"synthetic-new","password":PASSWORD,"role":"faculty","lab_ids":[records["labs"][0]]})
    assert r.status_code == 201, r.text
    new = client()
    rlogin = new.post("/api/staff/session",json={"username":"SYNTHETIC-NEW","password":PASSWORD},headers={"Origin":ORIGIN})
    assert rlogin.status_code == 200
    assert a.patch(f"/api/staff/accounts/{r.json()['id']}",json={"role":"faculty","active":False,"lab_ids":[records["labs"][0]]}).status_code == 200
    assert new.get("/api/dashboard").status_code == 401


def test_reject_spoofed_peer_and_insecure_scheme():
    assert TestClient(app,base_url=ORIGIN,client=("203.0.113.7",50000)).get("/api/health").status_code == 403
    assert TestClient(app,base_url="http://labnexus.test",client=("127.0.0.1",50000)).get("/api/health").status_code == 403
    c = client()
    assert c.post("/api/staff/session",json={"username":"test-admin","password":PASSWORD}).status_code == 403
    assert c.options("/api/staff/session",headers={"Origin":"https://evil.test","Access-Control-Request-Method":"POST"}).status_code == 403
    r = c.options("/api/staff/session",headers={"Origin":ORIGIN,"Access-Control-Request-Method":"POST","Access-Control-Request-Headers":"X-CSRF-Token"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == ORIGIN


@pytest.mark.parametrize("role", ["admin", "faculty", "assistant"])
def test_write_role_matrix(role):
    c, _ = signed(role)
    missing = 99999999
    account = {"role":"faculty","active":True,"lab_ids":[missing]}
    cases = [
        ("PATCH",f"/api/staff/accounts/{missing}",account,{"admin"}),
        ("POST",f"/api/staff/labs/{missing}/computers",{"pc_code":"SYN"}, {"admin","assistant"}),
        ("PATCH",f"/api/staff/labs/{missing}",{"name":"Synthetic","location":"Synthetic"}, {"admin","assistant"}),
        ("PATCH",f"/api/staff/computers/{missing}",{"display_name":"Synthetic"}, {"admin","assistant"}),
        ("POST",f"/api/staff/labs/{missing}/student-access",{"expires_in_minutes":30}, {"admin"}),
        ("POST","/api/faults",{"computer_id":missing,"title":"Synthetic","description":"Synthetic","reported_symptoms":"Synthetic"}, {"admin","faculty","assistant"}),
        ("PATCH",f"/api/faults/{missing}/status",{"status":"in_progress"}, {"admin","assistant"}),
        ("POST","/api/repairs",{"fault_id":missing,"repair_description":"Synthetic"}, {"admin","assistant"}),
        ("POST",f"/api/repairs/{missing}/verify",{"outcome":"verified","verification_details":"Synthetic","confirmed":True}, {"admin","assistant"}),
        ("POST",f"/api/complaints/{missing}/solve",None, {"assistant"}),
        ("PATCH",f"/api/monitoring/devices/{missing}",{"display_name":"Synthetic"}, {"admin","assistant"}),
    ]
    for method,path,body,allowed in cases:
        response = c.request(method,path,json=body)
        assert response.status_code == (404 if role in allowed else 403), (role,path,response.text)


@pytest.fixture
def direct_origin(records, monkeypatch):
    # Retain the isolated PostgreSQL engine. Simulate the external URL and
    # deployment boundary only after the disposable fixtures have been created.
    from test_render_direct import META, PILOT_ORIGIN, pilot
    for name, value in META.items():
        monkeypatch.setenv(name, value)
    current = get_settings()
    profile = pilot()
    for key in ("cloud_isolated_test", "cloud_hosted_enabled", "cloud_render_direct_pilot",
                "cloud_pilot_until", "app_public_base_url", "cors_origins"):
        monkeypatch.setattr(current, key, getattr(profile, key))
    monkeypatch.setattr(app.state, "hosted_cloud_ready", True, raising=False)
    return PILOT_ORIGIN


def test_direct_render_pilot_with_disposable_sessions(records, direct_origin):
    c = TestClient(app, base_url=direct_origin)
    c.headers.update({"Origin": direct_origin, "X-Forwarded-For": "127.0.0.1",
                      "X-Demo-Actor-Id": "1", "X-User-Role": "admin"})
    assert c.get("/api/dashboard").status_code == 401
    result = c.post("/api/staff/session", json={"username": "test-faculty", "password": PASSWORD})
    assert result.status_code == 200
    assert all(s in result.headers["set-cookie"] for s in ("HttpOnly", "Secure", "SameSite=strict"))
    assert c.get("/api/dashboard").status_code == 200
    assert c.get("/api/computers/" + str(records["pcs"][1])).status_code in (403, 404)
    assert c.delete("/api/staff/session").status_code == 403
    assert c.delete("/api/staff/session", headers={"X-CSRF-Token": result.json()["csrf_token"]}).status_code == 200


def test_direct_agent_lifecycle(records, direct_origin, monkeypatch):
    from contextlib import closing
    from uuid import uuid4
    import test_cloud_agent as agent

    monkeypatch.setattr(get_settings(), "cloud_agent_enabled", True)
    monkeypatch.setattr(agent, "ORIGIN", direct_origin)
    # Synthetic ASGI clients only. Avoid a second lifespan on the isolated DB.
    monkeypatch.setattr(agent, "client", lambda: closing(TestClient(app, base_url=direct_origin)))
    staff = TestClient(app, base_url=direct_origin)
    staff.headers.update({"Origin": direct_origin})
    login = staff.post("/api/staff/session", json={"username": "test-assistant", "password": PASSWORD})
    assert login.status_code == 200
    staff.headers.update({"X-CSRF-Token": login.json()["csrf_token"]})
    values = agent.package(staff.post("/api/monitoring/devices", json={
        "lab_id": records["labs"][0], "pc_code": "SYN-" + uuid4().hex[:8],
        "display_name": "Synthetic direct pilot", "operating_system": "Linux",
    }))
    pc = values["expected_computer_id"]
    token = agent.enroll(values)
    with agent.client() as device:
        assert device.post("/api/agent/enroll", json={
            "enrollment_token": values["enrollment_token"]
        }).status_code == 401
    assert agent.heartbeat(token).status_code == 200
    data = agent.report()
    initial = agent.post("diagnostics", token, data)
    assert initial.status_code == 200
    assert agent.post("diagnostics", token, data).json()["received_at"] == initial.json()["received_at"]
    data["diagnostics"][0]["result"] = "passed"
    assert agent.post("diagnostics", token, data).status_code == 409
    rows = staff.get("/api/monitoring/status").json()["items"]
    device = next(row for row in rows if row["computer_id"] == pc)
    assert device["connection_status"] == "connected" and len(device["diagnostics"]) == 2
    assert staff.post(f"/api/monitoring/devices/{pc}/revoke", json={"confirm": True}).status_code == 200
    assert agent.heartbeat(token).status_code == 401


def test_workspace_switch_is_request_scoped(records):
    c, _ = signed("admin")
    demo = {"X-LabNexus-Workspace": "demo"}
    for path, ids in (("labs", records["labs"]), ("computers", records["pcs"]),
                      ("diagnostics", records["diags"]), ("exam-profiles", records["profiles"])):
        url = "/api/" + path
        assert c.get(url + f"/{ids[0]}", headers=demo).status_code == 404
        assert c.get(url + f"/{ids[-1]}").status_code == 404
        assert [r["id"] for r in c.get(url, headers=demo).json()["items"]] == ids[-1:]
        live = c.get(url).json()["items"]
        assert set(ids[:-1]) <= {r["id"] for r in live}
        assert all(not r["is_demo"] for r in live)
    for headers, total in [(demo, 1), ({}, c.get("/api/computers").json()["total"])]:
        dashboard = c.get("/api/dashboard", headers=headers).json()
        assert dashboard["total_computers"] == total
        assert dashboard["is_demo"] is bool(headers)
    for path in ("faults", "repairs", f"computers/{records['pcs'][-1]}/history"):
        assert c.get("/api/" + path, headers=demo).status_code == 200
    assert c.get(f"/api/computers/{records['pcs'][0]}/history", headers=demo).status_code == 404
    payload = {"lab_id": records["labs"][-1], "profile_id": records["profiles"][-1]}
    assert c.post("/api/exam-readiness/check", headers=demo, json=payload).json()["is_demo"]
    assert c.post("/api/exam-readiness/check", json=payload).status_code == 404
    del c.headers["X-CSRF-Token"]
    assert c.post("/api/exam-readiness/check", headers=demo, json=payload).status_code == 403
    c.cookies.clear()
    assert c.get("/api/dashboard", headers=demo).status_code == 401


def test_workspace_denied_operations(records):
    key = "X-LabNexus-Workspace"
    for role in ("faculty", "assistant"):
        c, _ = signed(role)
        assert c.get("/api/dashboard", headers={key: "demo"}).status_code == 403
    c, _ = signed("admin")
    for invalid in ([(key, "live"), (key, "demo")], {key: "other"}, {key: ""}):
        assert c.get("/api/dashboard", headers=invalid).status_code == 403
    for method, path in [("POST", "faults"), ("PATCH", "faults/1/status"), ("POST", "repairs"),
                         ("POST", "repairs/1/verify"), ("GET", "monitoring/devices"),
                         ("POST", "monitoring/devices"), ("POST", "voice/interpret"),
                         ("GET", "staff/users"), ("POST", "agent/heartbeat"), ("GET", "complaints")]:
        assert c.request(method, "/api/" + path, headers={key: "demo"}).status_code == 403


def test_workspace_history_and_write_isolation(records):
    from app.models import Fault, Repair, User

    with SessionLocal.begin() as db:
        user = User(name="Demo", email="demo@example.invalid", role="lab_assistant", is_demo=True)
        db.add(user)
        db.flush()
        fault = Fault(computer_id=records["pcs"][-1], reported_by_id=user.id, title="Demo fault",
                      description="Demo", reported_symptoms="Demo", is_demo=True)
        db.add(fault)
        db.flush()
        repair = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="Demo fix", is_demo=True)
        db.add(repair)
        db.flush()
        fault_id, repair_id = fault.id, repair.id
    c, _ = signed("admin")
    demo = {"X-LabNexus-Workspace": "demo"}
    for path, key in [("faults", fault_id), ("repairs", repair_id)]:
        url = f"/api/{path}"
        assert c.get(f"{url}/{key}").status_code == 404
        assert c.get(f"{url}/{key}", headers=demo).json()["is_demo"]
        assert [row["id"] for row in c.get(url, headers=demo).json()["items"]] == [key]
    history = c.get(f"/api/computers/{records['pcs'][-1]}/history", headers=demo).json()
    assert history["items"][0]["repairs"][0]["id"] == repair_id
    assert c.post("/api/repairs", json={"fault_id": fault_id, "repair_description": "Live edit"}).status_code == 404
