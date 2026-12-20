"""Exercise real HTTP routes and independent SQLite transactions on temporary files."""
import asyncio
from datetime import timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from app.database import create_database_engine, get_db, initialize_database
from app.main import app
from app.models import Complaint, Computer, Laboratory, StaffAccount, StaffLab, StaffSession
from app.models.base import utc_now
from app.services.staff_access import hash_password, token_hash

ORIGIN = {"Origin": "http://localhost"}


@pytest.fixture
def installation(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'complaints.db'}")
    initialize_database(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory.begin() as db:
        labs = [Laboratory(lab_code=f"L{i}", name=f"Lab {i}", location="Test") for i in range(2)]
        db.add_all(labs); db.flush()
        pcs = [Computer(lab_id=lab.id, pc_code="PC-12") for lab in labs]
        db.add_all(pcs); db.flush()
        ids = [(lab.id, pc.id) for lab, pc in zip(labs, pcs)]
        password = hash_password("test-only-long-password")
        for role in ("admin", "faculty", "lab_assistant"):
            staff = StaffAccount(username=role, password_hash=password, role=role)
            db.add(staff); db.flush()
            if role != "admin":
                db.add(StaffLab(staff_id=staff.id, lab_id=ids[0][0]))

    def override():
        with factory() as db:
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
    app.dependency_overrides[get_db] = override
    yield factory, ids
    app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def run(coro):
    return asyncio.run(coro)


def client():
    return AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://localhost")


def body(ids, description="The monitor screen is flickering continuously.", **changes):
    return {"lab_id": ids[0][0], "computer_id": ids[0][1], "category": "hardware",
            "description": description, **changes}


async def login(c, role):
    response = await c.post("/api/staff/session", headers=ORIGIN,
                            json={"username": role, "password": "test-only-long-password"})
    assert response.status_code == 200, response.text
    assert "httponly" in response.headers["set-cookie"].lower()
    assert "samesite=strict" in response.headers["set-cookie"].lower()


def test_acceptance_flow_and_persistence(installation):
    factory, ids = installation
    async def scenario():
        async with client() as student, client() as faculty, client() as assistant:
            labs = (await student.get("/api/complaints/labs")).json()
            assert len(labs) == 2
            computers = (await student.get(f"/api/complaints/labs/{ids[0][0]}/computers")).json()
            assert [p["id"] for p in computers] == [ids[0][1]]
            first = await student.post("/api/complaints", headers=ORIGIN, json=body(ids))
            assert first.status_code == 201
            row = first.json()
            assert row["status"] == "pending" and row["resolved_at"] is None
            assert set(row) == {"id", "lab_id", "lab_name", "computer_id", "pc_code", "category", "description", "status", "reported_at", "resolved_at"}
            duplicate = await student.post("/api/complaints", headers=ORIGIN,
                                           json=body(ids, "The display screen keeps flickering"))
            assert duplicate.status_code == 409
            assert duplicate.json()["error"]["message"] == "This complaint already exists."
            await login(faculty, "faculty"); await login(assistant, "lab_assistant")
            assert len((await faculty.get("/api/complaints/staff?category=hardware&status=pending")).json()) == 1
            assert (await faculty.post(f"/api/complaints/{row['id']}/solve", headers=ORIGIN)).status_code == 403
            solved = await assistant.post(f"/api/complaints/{row['id']}/solve", headers=ORIGIN)
            assert solved.status_code == 200 and solved.json()["status"] == "solved"
            again = await assistant.post(f"/api/complaints/{row['id']}/solve", headers=ORIGIN)
            assert again.json()["resolved_at"] == solved.json()["resolved_at"]
            assert (await student.get("/api/complaints?status=solved")).json()[0]["id"] == row["id"]
            assert (await faculty.get("/api/complaints/staff?status=pending")).json() == []
            recurring = await student.post("/api/complaints", headers=ORIGIN, json=body(ids))
            assert recurring.status_code == 201
    run(scenario())
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Complaint)) == 2
        initialize_database(db.bind)
        assert db.scalar(select(func.count()).select_from(Complaint)) == 2


@pytest.mark.parametrize("description", [" MYSQL IS NOT OPENING!!! ", "Unable to open MySQL",
                                          "MySQL is not launching", "MySQL application is not starting"])
def test_semantic_and_exact_duplicates(installation, description):
    _, ids = installation
    async def scenario():
        async with client() as c:
            initial = await c.post("/api/complaints", headers=ORIGIN, json=body(ids, "MySQL is not opening.", category="software"))
            assert initial.status_code == 201
            duplicate = await c.post("/api/complaints", headers=ORIGIN, json=body(ids, description, category="software"))
            assert duplicate.status_code == 409
    run(scenario())


def test_distinct_symptoms_computers_and_labs(installation):
    _, ids = installation
    async def scenario():
        async with client() as c:
            for desc in ("MySQL is not installed", "MySQL is not opening", "MySQL password authentication failed",
                         "MySQL database connection failed"):
                assert (await c.post("/api/complaints", headers=ORIGIN, json=body(ids, desc, category="software"))).status_code == 201
            other = body(ids, "MySQL is not opening", category="software", lab_id=ids[1][0], computer_id=ids[1][1])
            assert (await c.post("/api/complaints", headers=ORIGIN, json=other)).status_code == 201
            assert (await c.post("/api/complaints", headers=ORIGIN,
                                 json=body(ids, "Monitor is not switching on"))).status_code == 201
            assert (await c.post("/api/complaints", headers=ORIGIN,
                                 json=body(ids, "Screen has a strange visual problem"))).status_code == 201
    run(scenario())


def test_validation_and_access_boundaries(installation):
    _, ids = installation
    async def scenario():
        async with client() as student, client() as assistant, client() as admin:
            for invalid in ({"lab_id": 9999}, {"computer_id": 9999}, {"computer_id": ids[1][1]},
                            {"category": "other"}, {"description": "   "}, {"student_name": "Not stored"}):
                assert (await student.post("/api/complaints", headers=ORIGIN, json=body(ids, **invalid))).status_code == 422
            for field in ("lab_id", "computer_id", "category", "description"):
                data = body(ids); del data[field]
                assert (await student.post("/api/complaints", headers=ORIGIN, json=data)).status_code == 422
            assert (await student.post("/api/complaints", headers={"Origin": "https://evil.example"}, json=body(ids))).status_code == 403
            assert (await student.get("/api/dashboard")).status_code == 401
            assert (await student.get("/api/monitoring/devices")).status_code == 401
            assert (await student.get("/api/staff/accounts")).status_code == 401
            assert (await student.post("/api/staff/session", headers=ORIGIN, json={"username": "admin", "password": "wrong"})).status_code == 401
            await login(assistant, "lab_assistant"); await login(admin, "admin")
            assert (await assistant.get("/api/complaints/staff", params={"lab_id": ids[1][0]})).status_code == 403
            assert (await assistant.post("/api/staff/accounts", headers=ORIGIN,
                                         json={"username": "x", "password": "long-test-password", "role": "admin"})).status_code == 403
            assert (await admin.post("/api/complaints/1/solve", headers=ORIGIN)).status_code == 403
            other = await student.post("/api/complaints", headers=ORIGIN,
                                       json=body(ids, lab_id=ids[1][0], computer_id=ids[1][1]))
            assert (await assistant.post(f"/api/complaints/{other.json()['id']}/solve", headers=ORIGIN)).status_code == 403
            assert (await assistant.post(f"/api/complaints/{other.json()['id']}/solve", headers={"Origin": "https://evil.example"})).status_code == 403
            assert (await assistant.post("/api/staff/session", headers=ORIGIN,
                                         json={"username": "admin", "password": "wrong", "role": "admin"})).status_code == 422
    run(scenario())


def test_filters_scope_and_expiry(installation):
    factory, ids = installation
    async def scenario():
        async with client() as c, client() as staff:
            for i in range(2):
                await c.post("/api/complaints", headers=ORIGIN,
                             json=body(ids, f"Problem {i}", lab_id=ids[i][0], computer_id=ids[i][1],
                                       category="software" if i else "hardware"))
            await login(staff, "lab_assistant")
            assert len((await staff.get("/api/complaints/staff")).json()) == 1
            assert len((await c.get("/api/complaints?category=software&status=pending")).json()) == 1
            assert (await c.get("/api/complaints?category=software&status=solved")).json() == []
            with factory.begin() as db:
                for session in db.scalars(select(StaffSession)):
                    session.expires_at = utc_now() - timedelta(seconds=1)
            assert (await staff.get("/api/complaints/staff")).status_code == 401
    run(scenario())


def test_concurrent_equivalent_submissions(installation):
    factory, ids = installation
    async def scenario():
        async with client() as c:
            return await asyncio.gather(*[
                c.post("/api/complaints", headers=ORIGIN, json=body(ids, desc))
                for desc in ["Monitor screen flickers", "Display keeps flickering"] * 5
            ])
    statuses = [r.status_code for r in run(scenario())]
    assert statuses.count(201) == 1 and statuses.count(409) == 9
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Complaint)) == 1


def test_groq_consent_reference_is_bound_to_login(installation, monkeypatch):
    from pydantic import SecretStr
    from app.config import Settings
    from app.routes import voice
    from app.services.groq_open_troubleshooting import OpenGroqTroubleshooter

    for name in ("VERCEL", "VERCEL_URL", "RENDER", "RENDER_EXTERNAL_URL"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None, app_env="test", groq_api_key=SecretStr("mock-only"),
        groq_troubleshooting_enabled=True, groq_free_tier_confirmed=True,
        groq_staff_eligibility_confirmed=True, groq_institutional_approval_confirmed=True)
    monkeypatch.setattr(voice, "get_settings", lambda: settings)
    calls = []
    async def answer(_self, text):
        calls.append(text)
        return "Mock answer"
    monkeypatch.setattr(OpenGroqTroubleshooter, "generate", answer)

    async def scenario():
        async with client() as c:
            credentials = {"username": "faculty", "password": "test-only-long-password"}
            first = (await c.post("/api/staff/session", headers=ORIGIN, json=credentials)).json()
            restored = (await c.get("/api/staff/session")).json()
            ref = first["consent_session_id"]
            assert restored["consent_session_id"] == ref and first["session_expires_at"]
            payload = {"text": "What is Python?", "external_ai_consent": True}
            assert (await c.post("/api/voice/interpret", headers=ORIGIN, json=payload)).status_code == 401
            assert (await c.post("/api/voice/interpret", headers=ORIGIN, json={
                **payload, "consent_session_id": ref})).status_code == 200
            assert (await c.delete("/api/staff/session", headers=ORIGIN)).status_code == 200
            second = (await c.post("/api/staff/session", headers=ORIGIN, json=credentials)).json()
            assert second["consent_session_id"] != ref
            assert (await c.post("/api/voice/interpret", headers=ORIGIN, json={
                **payload, "consent_session_id": ref})).status_code == 401
    run(scenario())
    assert calls == ["What is Python?"]


def test_existing_staff_apis_respect_lab_assignments(installation):
    factory, ids = installation
    with factory.begin() as db:
        for i in range(2):
            lab = Laboratory(lab_code=f"D{i}", name=f"Demo {i}", location="Test", is_demo=True)
            db.add(lab); db.flush()
            db.add(Computer(lab_id=lab.id, pc_code=f"DPC-{i}", is_demo=True))
    async def scenario():
        async with client() as staff:
            await login(staff, "faculty")
            labs = (await staff.get("/api/labs")).json()["items"]
            assert labs == []  # Neither demo lab is assigned.
            assert (await staff.get("/api/computers")).json()["total"] == 0
            assert (await staff.get("/api/staff/labs")).json()[0]["id"] == ids[0][0]
            assert (await staff.post("/api/complaints", headers=ORIGIN, json=body(ids))).status_code == 403
    run(scenario())
