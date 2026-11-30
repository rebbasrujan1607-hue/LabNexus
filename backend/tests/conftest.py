import pytest
import asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database import create_database_engine, initialize_database
from app.main import app
from app.models import User
from app.services.seed_data import seed_demo_data
from app.database import get_db
from app.routes import dependencies as access_dependencies


@pytest.fixture
def db_engine(tmp_path):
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
    demo_settings = Settings(_env_file=None, demo_mode=True, app_env="test")
    monkeypatch.setattr(access_dependencies, "get_settings", lambda: demo_settings)

    def override_db():
        try:
            yield db_session
            db_session.commit()
        except Exception:
            db_session.rollback()
            raise

    app.dependency_overrides[get_db] = override_db

    def request(method: str, path: str, **kwargs):
        async def perform():
            async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://localhost") as client:
                return await client.request(method, path, **kwargs)

        return asyncio.run(perform())

    yield request
    app.dependency_overrides.clear()
