import asyncio

from fastapi import FastAPI
from sqlalchemy import inspect
from sqlalchemy.orm import sessionmaker

from app.main import make_lifespan
from app.models import Computer
from app.services.seed_data import demo_record_counts
from sqlalchemy import select


def test_application_startup_initializes_tables_and_seeds_demo_once(db_engine):
    test_app = FastAPI(lifespan=make_lifespan(db_engine, demo_mode=True))
    factory = sessionmaker(bind=db_engine, expire_on_commit=False)

    async def start_and_inspect():
        async with test_app.router.lifespan_context(test_app):
            assert "exam_profiles" in inspect(db_engine).get_table_names()
            with factory() as session:
                counts = demo_record_counts(session)
                return counts

    counts = asyncio.run(start_and_inspect())
    assert counts["computers"] == 60
    assert counts["faults"] == 18
    assert counts["knowledge_base_entries"] == 8


def test_default_demo_configuration_is_enabled_without_env_override(monkeypatch):
    from app.config import Settings

    monkeypatch.delenv("DEMO_MODE", raising=False)
    assert Settings(_env_file=None).demo_mode is True


def test_startup_with_demo_mode_disabled_creates_schema_without_sample_rows(db_engine):
    test_app = FastAPI(lifespan=make_lifespan(db_engine, demo_mode=False))
    factory = sessionmaker(bind=db_engine)

    async def start_and_count():
        async with test_app.router.lifespan_context(test_app):
            with factory() as session:
                return session.scalar(select(Computer).limit(1))

    assert asyncio.run(start_and_count()) is None
