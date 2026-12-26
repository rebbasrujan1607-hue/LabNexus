import pytest
import asyncio
import os
from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database import create_database_engine, initialize_database
from app.main import app
from app.models import User, StaffAccount, StaffSession, StaffLab, Laboratory
from app.services.staff_access import COOKIE, token_hash
from app.models.base import utc_now
from datetime import timedelta
from sqlalchemy import select
from app.services.seed_data import seed_demo_data
from app.database import get_db
from app.routes import dependencies as access_dependencies


@pytest.fixture(autouse=True)
def isolate_external_providers(monkeypatch):
    # A developer's private .env must never activate a provider during tests.
    # Explicit MockTransport and ASGITransport remain available to tests.
    import httpx
    from app.routes import voice

    async def deny_async_network(*_args, **_kwargs):
        raise AssertionError("External HTTP is disabled in tests; use a mock transport.")

    def deny_sync_network(*_args, **_kwargs):
        raise AssertionError("External HTTP is disabled in tests; use a mock transport.")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", deny_async_network)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", deny_sync_network)
    monkeypatch.setattr(voice, "local_development_configured", lambda _settings: False)


@pytest.fixture(autouse=True)
def isolate_open_groq_limits(monkeypatch):
    from collections import deque
    from app.services import groq_open_troubleshooting
    monkeypatch.setattr(groq_open_troubleshooting, "_requests", deque())
    monkeypatch.setattr(groq_open_troubleshooting, "_inflight", set())


@pytest.fixture
def db_engine(tmp_path):
    if os.environ.get("LABNEXUS_TEST_BACKEND") == "postgresql":
        from postgres_test_support import disposable_postgres
        with disposable_postgres() as engine:
            initialize_database(engine, demo_mode=False)
            yield engine
        return
    engine = create_database_engine(f"sqlite:///{tmp_path / 'api-test.sqlite'}")
    initialize_database(engine, demo_mode=False)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(db_engine):
    factory = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    with factory() as session:
        yield session
        session.rollback()


@pytest.fixture
def api(db_session, monkeypatch):
    seed_demo_data(db_session)
    # Legacy feature tests run as provisioned staff. Role-specific mutation
    # cases use the corresponding test session, never a client role header.
    tokens = {}
    for role in ("admin", "faculty", "lab_assistant"):
        account = StaffAccount(username="test-" + role, password_hash="unused", role=role)
        db_session.add(account)
        db_session.flush()
        token = "test-session-" + role
        db_session.add(StaffSession(token_hash=token_hash(token), staff_id=account.id,
                                    expires_at=utc_now() + timedelta(hours=1)))
        if role != "admin":
            db_session.add_all(StaffLab(staff_id=account.id, lab_id=lab_id)
                               for lab_id in db_session.scalars(select(Laboratory.id)).all())
        tokens[role] = token
    db_session.commit()
    demo_settings = Settings(_env_file=None, demo_mode=True, app_env="test")
    monkeypatch.setattr(access_dependencies, "get_settings", lambda: demo_settings)

    def override_db():
        try:
            yield db_session
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise
        finally:
            db_session.info.pop("staff_lab_ids", None)

    app.dependency_overrides[get_db] = override_db

    def request(method: str, path: str, **kwargs):
        headers = dict(kwargs.pop("headers", {}))
        omit_origin = kwargs.pop("omit_origin", False)
        explicit_role = kwargs.pop("staff_role", None)
        actor_id = headers.get("X-Demo-Actor-Id")
        actor = db_session.get(User, int(actor_id)) if actor_id and str(actor_id).isdigit() else None
        role = explicit_role or (actor.role if actor and actor.role in tokens else "admin")
        cookie = headers.get("Cookie", "")
        headers["Cookie"] = (cookie + "; " if cookie else "") + COOKIE + "=" + tokens[role]
        body = kwargs.get("json")
        if path == "/api/voice/interpret" and isinstance(body, dict) and body.get("external_ai_consent") and "consent_session_id" not in body:
            from app.services.staff_access import consent_session_metadata
            kwargs["json"] = {**body, "consent_session_id": consent_session_metadata(db_session, tokens[role])["consent_session_id"]}
        if not omit_origin and method.upper() not in {"GET", "HEAD", "OPTIONS"}:
            headers.setdefault("Origin", "http://localhost")
        async def perform():
            async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://localhost") as client:
                return await client.request(method, path, headers=headers, **kwargs)

        return asyncio.run(perform())

    yield request
    app.dependency_overrides.clear()
