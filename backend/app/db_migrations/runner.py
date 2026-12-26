"""Run migrations transactionally on an explicitly supplied engine."""
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session


def initialize_engine(engine: Engine, *, demo_mode: bool = False) -> None:
    # Database-wide lock also serializes processes (not just Python threads).
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        elif engine.dialect.name == "postgresql":
            connection.execute(text("SELECT pg_advisory_xact_lock(716403, 3)"))
        else:
            raise ValueError("Unsupported migration engine.")
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).resolve().parent).replace("%", "%%"))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")

        if demo_mode:
            from app.services.seed_data import seed_demo_data
            with Session(bind=connection, autoflush=False, expire_on_commit=False,
                         join_transaction_mode="create_savepoint") as session:
                seed_demo_data(session)
