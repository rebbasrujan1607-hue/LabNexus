from datetime import timedelta
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database import create_database_engine, get_db, initialize_database
from app.main import app
from app.models import (AgentCredential, Complaint, Computer, Diagnostic, Fault, Laboratory,
                        MonitoringOperatorSession, ResourceSample, StaffAccount, StaffLab, StaffSession, User)
from app.models.base import utc_now
from app.services.common_faults import diagnostic_condition, sustained_condition, symptom_signature
from app.services.monitoring import operator_credential_version
from app.services.staff_access import token_hash


@pytest.mark.parametrize(("description", "signature"), [
    ("MySQL service is not starting", "mysql_service"),
    ("MySQL service won't start", "mysql_service"),
    ("MySQL client will not open", "mysql_client"),
    ("MySQL connection refused", "mysql_connection"),
    ("MySQL authentication failed", "mysql_auth"),
    ("Python module not found", "python_packages"),
    ("CPU is high and the computer is slow", "resource_cpu"),
    ("RAM is high and the computer is slow", "resource_ram"),
    ("CPU usage is low", None),
    ("MySQL service is not failing", None),
    ("MySQL not working", None),
    ("Keyboard not working", "keyboard_input"),
    ("USB device not detected", "usb_device"),
    ("Network not working", "network_connection"),
    ("The screen is strange", None),
])
def test_specific_symptoms(description, signature):
    assert symptom_signature(description)[0] == signature


def test_sustained_resource_and_recovery():
    cfg = Settings(_env_file=None)
    now = utc_now()
    def values(points):
        return [(now - timedelta(seconds=seconds), value) for seconds, value in points]
    assert sustained_condition(values([(120, 95), (60, 95), (0, 95)]), "cpu", 90, now, cfg) is None
    high = [(360, 95), (240, 95), (120, 95), (60, 95)]
    assert sustained_condition(values(high), "cpu", 90, now, cfg) is not None
    assert sustained_condition(values(high + [(0, 20)]), "cpu", 90, now, cfg) is not None
    assert sustained_condition(values([(540, 95), (420, 95), (300, 95), (240, 20),
                                       (120, 20), (0, 20)]), "cpu", 90, now, cfg) is None
    assert sustained_condition(values([(900, 95), (780, 95), (660, 95), (0, 95)]), "cpu", 90, now, cfg) is None
    assert sustained_condition(values([(600, 95), (480, 95), (360, 95), (240, None), (0, 95)]), "cpu", 90, now, cfg) is None


def test_direct_checks_require_fresh_relevant_recovery():
    from types import SimpleNamespace
    cfg, now = Settings(_env_file=None), utc_now()
    def row(seconds, result, metric=None):
        return SimpleNamespace(checked_at=now-timedelta(seconds=seconds), result=result, metric_data=metric)
    failure = row(180, "failed")
    assert diagnostic_condition([failure, row(60, "passed")], "mysql_service_running", now, cfg) is failure
    assert diagnostic_condition([failure, row(120, "passed"), row(60, "passed"), row(0, "passed")],
                                "mysql_service_running", now, cfg) is None
    assert diagnostic_condition([failure, row(0, "unsupported")], "mysql_service_running", now, cfg) is None
    assert diagnostic_condition([row(0, "failed")], "disk_space", now, cfg) is None
    low = {"scope": "root_volume", "free_bytes": 100}
    assert diagnostic_condition([row(120, "warning", low), row(60, "warning", low), row(0, "warning", low)],
                                "disk_space", now, cfg) is None


@pytest.fixture
def installation(tmp_path, monkeypatch):
    from app.routes import common_faults as routes
    from app.services import common_faults as service
    from app.services import monitoring
    cfg = Settings(_env_file=None, app_env="test", monitoring_operator_token="test-only-operator")
    monkeypatch.setattr(routes, "get_settings", lambda: cfg)
    monkeypatch.setattr(service, "get_settings", lambda: cfg)
    engine = create_database_engine(f"sqlite:///{tmp_path / 'common.sqlite'}")
    initialize_database(engine, demo_mode=False)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    now = utc_now()
    with factory.begin() as db:
        labs = [Laboratory(lab_code=f"L{i}", name=f"Lab {i}", location="Test", is_demo=(i == 2)) for i in range(3)]
        db.add_all(labs); db.flush()
        pcs = [Computer(lab_id=labs[0].id, pc_code=f"PC-{i}", is_demo=False) for i in range(4)]
        pcs += [Computer(lab_id=labs[1].id, pc_code="PRIVATE", is_demo=False),
                Computer(lab_id=labs[2].id, pc_code="SAMPLE", is_demo=True)]
        db.add_all(pcs); db.flush()
        for pc in pcs[:4]:
            db.add(AgentCredential(computer_id=pc.id, token_hash=sha256(str(pc.id).encode()).hexdigest(), is_active=True))
        user = User(name="Test staff", email="test@example.invalid", role="faculty", is_demo=False)
        db.add(user)
        staff = StaffAccount(username="test-assistant", password_hash="unused", role="lab_assistant")
        db.add(staff); db.flush()
        db.add(StaffLab(staff_id=staff.id, lab_id=labs[0].id))
        db.add(StaffSession(token_hash=token_hash("staff-test"), staff_id=staff.id, expires_at=now+timedelta(hours=1)))
        for pc in pcs[:2] + pcs[4:]:
            db.add(Complaint(lab_id=pc.lab_id, computer_id=pc.id, category="software",
                             description="MySQL service is not starting", normalized="mysql service not starting"))
        db.add(Fault(computer_id=pcs[0].id, reported_by_id=user.id, title="MySQL service not starting",
                     description="MySQL service not starting", reported_symptoms="MySQL service not starting",
                     is_demo=False))
        db.add(Complaint(lab_id=labs[0].id, computer_id=pcs[2].id, category="software",
                         description="MySQL authentication failed", normalized="mysql authentication failed"))
        db.add(Diagnostic(computer_id=pcs[3].id, check_name="mysql_service_running", check_category="database",
                          result="failed", data_source="agent", is_demo=False, checked_at=now, received_at=now))
        db.add(Diagnostic(computer_id=pcs[2].id, check_name="mysql_service_running", check_category="database",
                          result="failed", data_source="agent", is_demo=False,
                          checked_at=now-timedelta(hours=2), received_at=now))
        db.add(MonitoringOperatorSession(session_id_hash=sha256(b"monitor-test").hexdigest(),
            credential_version=operator_credential_version("test-only-operator"),
            expires_at=now+timedelta(hours=1)))
        ids = [pc.id for pc in pcs]
    def override():
        with factory() as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.info.pop("staff_lab_ids", None)
    app.dependency_overrides[get_db] = override
    try:
        # Do not enter the application lifespan: it initializes the configured
        # installation database. This fixture owns only its temporary database.
        client = TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost")
        try:
            yield client, factory, ids
        finally:
            client.close()
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_scoped_groups_deduplicate_and_require_monitoring_session(installation):
    client, _, ids = installation
    path = "/api/monitoring/common-faults"
    assert client.get(path).status_code == 401
    client.cookies.set("labnexus_staff", "staff-test")
    result = client.get(path).json()
    assert result["summary"] == {"total_computers": 4, "affected_computers": 3, "common_groups": 1}
    group = next(g for g in result["groups"] if g["signature"] == "mysql_service")
    assert group["computer_count"] == 2  # complaint + report on one PC counts once
    assert result["monitoring_access"] is False
    client.cookies.set("labnexus_monitoring_session", "monitor-test")
    result = client.get(path).json()
    group = next(g for g in result["groups"] if g["signature"] == "mysql_service")
    assert group["computer_count"] == 3
    detail = client.get(path + "/" + group["id"]).json()
    assert {c["id"] for c in detail["computers"]} == {ids[0], ids[1], ids[3]}
    first_page = client.get(path + "/" + group["id"], params={"limit": 1}).json()
    assert len(first_page["computers"]) == 1 and first_page["next_offset"] == 1
    assert len(detail["computers"][0]["evidence"]) == 2
    assert client.get(path, params={"lab_id": 2}).status_code == 403
    assert client.get(path, params={"category": "invalid"}).status_code == 422
    assert client.get(path, params={"search": "PRIVATE"}).json()["total"] == 0
    assert client.get(path, params={"search": "PC-0"}).json()["total"] == 1


def test_individual_resolution_updates_group_without_resolving_others(installation):
    client, factory, ids = installation
    client.cookies.set("labnexus_staff", "staff-test")
    path = "/api/monitoring/common-faults"
    group = next(g for g in client.get(path).json()["groups"] if g["signature"] == "mysql_service")
    with factory() as db:
        complaint = db.query(Complaint).filter_by(computer_id=ids[1]).one()
        cid = complaint.id
    response = client.post(f"/api/complaints/{cid}/solve", headers={"Origin": "http://localhost"})
    assert response.status_code == 200
    result = client.get(path).json()
    assert result["summary"]["common_groups"] == 0
    detail = client.get(path + "/" + group["id"]).json()
    assert detail["state"] == "individual"
    assert detail["computer_count"] == 1
    assert detail["history"][0]["reference"] == cid


def test_demo_and_real_do_not_share_group_and_persist(installation):
    client, factory, ids = installation
    with factory.begin() as db:
        db.add(StaffAccount(username="admin-test", password_hash="unused", role="admin"))
        db.flush()
        admin = db.query(StaffAccount).filter_by(username="admin-test").one()
        db.add(StaffSession(token_hash=token_hash("admin-test"), staff_id=admin.id,
                            expires_at=utc_now()+timedelta(hours=1)))
    client.cookies.set("labnexus_staff", "admin-test")
    result = client.get("/api/monitoring/common-faults").json()
    assert result["summary"]["total_computers"] == 6
    groups = [g for g in result["groups"] if g["signature"] == "mysql_service"]
    assert len(groups) == 3
    assert len({g["id"] for g in groups}) == 3
    assert any(g["is_demo"] and g["computer_count"] == 1 for g in groups)
    sample = client.get("/api/monitoring/common-faults", params={"record_scope": "sample"}).json()
    assert sample["summary"]["total_computers"] == 1
    assert all(g["is_demo"] for g in sample["groups"])


def test_monitoring_sustained_samples_and_revocation(installation):
    client, factory, ids = installation
    now = utc_now()
    with factory.begin() as db:
        for cid in ids[:2]:
            for minute in range(7):
                db.add(ResourceSample(computer_id=cid, checked_at=now-timedelta(minutes=6-minute),
                                      cpu_percent=95, ram_percent=15))
        # A short spike on another computer is not a condition.
        db.add(ResourceSample(computer_id=ids[2], checked_at=now, cpu_percent=99, ram_percent=15))
    client.cookies.set("labnexus_staff", "staff-test")
    client.cookies.set("labnexus_monitoring_session", "monitor-test")
    path = "/api/monitoring/common-faults"
    groups = client.get(path, params={"category": "resource"}).json()["groups"]
    assert len(groups) == 1 and groups[0]["computer_count"] == 2
    with factory.begin() as db:
        credential = db.query(AgentCredential).filter_by(computer_id=ids[1]).one()
        credential.is_active = False
    groups = client.get(path, params={"category": "resource"}).json()["groups"]
    assert len(groups) == 1 and groups[0]["state"] == "individual"
    assert groups[0]["computer_count"] == 1


def test_concurrent_duplicate_complaints_do_not_inflate_counts(installation):
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.services.complaints import submit

    client, factory, ids = installation
    with factory() as db:
        lab_id = db.get(Computer, ids[3]).lab_id

    def submit_one(_):
        with factory() as db:
            try:
                submit(db, SimpleNamespace(lab_id=lab_id, computer_id=ids[3], category="software",
                                           description="MySQL service is not starting"))
                db.commit()
                return 201
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(submit_one, range(2))) == [201, 409]
    client.cookies.set("labnexus_staff", "staff-test")
    groups = client.get("/api/monitoring/common-faults").json()["groups"]
    assert next(g for g in groups if g["signature"] == "mysql_service")["computer_count"] == 3
