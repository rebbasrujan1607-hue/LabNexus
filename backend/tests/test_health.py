import asyncio

from httpx import ASGITransport, AsyncClient

from app.database import check_database_connection, create_database_engine
from app.main import app
from app.routes import health


async def _request_health():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        return await client.get("/api/health")


def request_health():
    return asyncio.run(_request_health())


def test_database_connection_uses_real_query():
    test_engine = create_database_engine("sqlite://")
    try:
        assert check_database_connection(test_engine) is True
    finally:
        test_engine.dispose()


def test_health_endpoint_reports_connected_database():
    response = request_health()
    assert response.status_code == 200
    assert response.json() == {
        "status": "healthy",
        "application": "LabNexus",
        "version": "0.1.0",
        "database": "connected",
    }


def test_database_failure_is_reported_as_unavailable():
    broken_engine = create_database_engine("sqlite:////dev/null/labnexus.db")
    try:
        assert check_database_connection(broken_engine) is False
    finally:
        broken_engine.dispose()


def test_health_endpoint_returns_degraded_response_when_database_fails(monkeypatch):
    monkeypatch.setattr(health, "check_database_connection", lambda: False)
    response = request_health()
    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "application": "LabNexus",
        "version": "0.1.0",
        "database": "unavailable",
    }
