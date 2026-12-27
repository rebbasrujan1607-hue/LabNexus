"""SQLAlchemy engine and connection checks."""

from threading import RLock

from sqlalchemy import JSON, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.config import get_settings
from app.db_engine import build_engine
from app.db_migrations.runner import initialize_engine

_DATABASE_INITIALIZATION_LOCK = RLock()


def create_database_engine(database_url: str | None = None) -> Engine:
    """Build a portable engine; application profiles validate cloud configuration."""
    return build_engine(database_url or get_settings().database_url)


engine = create_database_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    """Provide one request-scoped transaction using the shared session factory."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def check_database_connection(database_engine: Engine = engine) -> bool:
    """Run a lightweight real query and return False for database errors."""
    try:
        with database_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except SQLAlchemyError:
        return False


def initialize_database(database_engine: Engine = engine, *, demo_mode: bool = False) -> None:
    """Advance the database revision and seed once under the same transaction lock."""
    with _DATABASE_INITIALIZATION_LOCK:
        initialize_engine(database_engine, demo_mode=demo_mode)


def _add_computer_metadata_columns(database_engine: Engine) -> None:
    """Add optional onboarding metadata to existing populated computer tables."""
    if "computers" not in inspect(database_engine).get_table_names():
        return
    columns = {column["name"] for column in inspect(database_engine).get_columns("computers")}
    additions = []
    if "display_name" not in columns:
        additions.append("ALTER TABLE computers ADD COLUMN display_name VARCHAR(120) NULL")
    if "description" not in columns:
        additions.append("ALTER TABLE computers ADD COLUMN description TEXT NULL")
    if additions:
        with database_engine.begin() as connection:
            for statement in additions:
                connection.exec_driver_sql(statement)


def _add_monitoring_metric_data_column(database_engine: Engine) -> None:
    """Add nullable structured resource measurements without rebuilding populated diagnostics."""
    if "diagnostics" not in inspect(database_engine).get_table_names():
        return
    columns = {column["name"] for column in inspect(database_engine).get_columns("diagnostics")}
    if "metric_data" in columns:
        return
    column_type = database_engine.dialect.type_compiler.process(JSON())
    with database_engine.begin() as connection:
        connection.exec_driver_sql(f"ALTER TABLE diagnostics ADD COLUMN metric_data {column_type} NULL")


def _add_computer_monitoring_enabled_column(database_engine: Engine) -> None:
    """Add an operational enable flag without rebuilding or deleting existing computers."""
    if "computers" not in inspect(database_engine).get_table_names():
        return
    columns = {column["name"] for column in inspect(database_engine).get_columns("computers")}
    if "monitoring_enabled" not in columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE computers ADD COLUMN monitoring_enabled BOOLEAN NOT NULL DEFAULT 1")


def _add_computer_deleted_at_column(database_engine: Engine) -> None:
    """Add a soft-deletion timestamp while preserving historical foreign-key records."""
    if "computers" not in inspect(database_engine).get_table_names():
        return
    columns = {column["name"] for column in inspect(database_engine).get_columns("computers")}
    if "deleted_at" not in columns:
        with database_engine.begin() as connection:
            connection.exec_driver_sql("ALTER TABLE computers ADD COLUMN deleted_at DATETIME NULL")
