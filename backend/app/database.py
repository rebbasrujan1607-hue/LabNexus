"""SQLAlchemy engine and connection checks."""

from pathlib import Path
from threading import RLock

from sqlalchemy import JSON, create_engine, event, inspect, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.config import get_settings

_DATABASE_INITIALIZATION_LOCK = RLock()


def create_database_engine(database_url: str | None = None) -> Engine:
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    parsed_url = make_url(url)
    if parsed_url.drivername.startswith("sqlite") and parsed_url.database not in (None, ":memory:"):
        database_path = parsed_url.database
        if database_path != "" and database_path != "/:memory:":
            database_parent = Path(database_path).expanduser().resolve().parent
            if not database_parent.exists():
                database_parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True, hide_parameters=True)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def enable_sqlite_foreign_keys(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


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
    """Create missing tables and optionally seed a fresh database once.

    The process-local lock serializes concurrent serverless lifespan starts that
    share the same writable SQLite file. Other function instances have isolated
    temporary files and initialize their own fictional demo dataset.
    """
    from app.models import Base

    with _DATABASE_INITIALIZATION_LOCK:
        Base.metadata.create_all(bind=database_engine)
        _add_computer_metadata_columns(database_engine)
        _add_computer_monitoring_enabled_column(database_engine)
        _add_computer_deleted_at_column(database_engine)
        _add_monitoring_metric_data_column(database_engine)
        _install_sqlite_integrity_triggers(database_engine)
        _install_complaint_scope_triggers(database_engine)

        if demo_mode:
            from app.services.seed_data import seed_demo_data

            session_factory = sessionmaker(bind=database_engine, autoflush=False, expire_on_commit=False)
            with session_factory() as session:
                seed_demo_data(session)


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


def _install_sqlite_integrity_triggers(database_engine: Engine) -> None:
    """Enforce cross-table knowledge and append-only diagnostic rules in SQLite."""
    if database_engine.dialect.name != "sqlite":
        return

    statements = (
        """
        CREATE TRIGGER knowledge_base_requires_verified_repair_insert
        BEFORE INSERT ON knowledge_base
        WHEN NOT EXISTS (
            SELECT 1 FROM repairs r
            WHERE r.id = NEW.repair_id
              AND r.verification_status = 'verified'
              AND r.verification_details IS NOT NULL
              AND trim(r.verification_details) <> ''
              AND r.verified_by_id IS NOT NULL
              AND r.verified_at IS NOT NULL
              AND r.is_demo = NEW.is_demo
        )
        BEGIN
            SELECT RAISE(ABORT, 'knowledge entries require a verified repair with matching demo status');
        END
        """,
        """
        CREATE TRIGGER knowledge_base_requires_verified_repair_update
        BEFORE UPDATE OF repair_id, is_demo ON knowledge_base
        WHEN NOT EXISTS (
            SELECT 1 FROM repairs r
            WHERE r.id = NEW.repair_id
              AND r.verification_status = 'verified'
              AND r.verification_details IS NOT NULL
              AND trim(r.verification_details) <> ''
              AND r.verified_by_id IS NOT NULL
              AND r.verified_at IS NOT NULL
              AND r.is_demo = NEW.is_demo
        )
        BEGIN
            SELECT RAISE(ABORT, 'knowledge entries require a verified repair with matching demo status');
        END
        """,
        """
        CREATE TRIGGER verified_repair_cannot_be_downgraded_with_knowledge
        BEFORE UPDATE OF verification_status, is_demo, fault_id, performed_by_id, verified_by_id ON repairs
        WHEN EXISTS (SELECT 1 FROM knowledge_base k WHERE k.repair_id = OLD.id)
          AND (NEW.verification_status <> 'verified' OR NEW.is_demo <> OLD.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'repair provenance cannot invalidate an existing knowledge entry');
        END
        """,
        """
        CREATE TRIGGER diagnostics_are_append_only_update
        BEFORE UPDATE ON diagnostics
        BEGIN
            SELECT RAISE(ABORT, 'diagnostic records are append-only');
        END
        """,
        """
        CREATE TRIGGER diagnostics_are_append_only_delete
        BEFORE DELETE ON diagnostics
        BEGIN
            SELECT RAISE(ABORT, 'diagnostic records are append-only');
        END
        """,
        """
        CREATE TRIGGER computers_require_matching_lab_demo_flag
        BEFORE INSERT ON computers
        WHEN NOT EXISTS (SELECT 1 FROM labs l WHERE l.id = NEW.lab_id AND l.is_demo = NEW.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'computer and laboratory demo labels must match');
        END
        """,
        """
        CREATE TRIGGER faults_require_matching_source_demo_flags
        BEFORE INSERT ON faults
        WHEN NOT EXISTS (
            SELECT 1 FROM computers c, users u
            WHERE c.id = NEW.computer_id AND u.id = NEW.reported_by_id
              AND c.is_demo = NEW.is_demo AND u.is_demo = NEW.is_demo
        )
        BEGIN
            SELECT RAISE(ABORT, 'fault, computer and reporting user demo labels must match');
        END
        """,
        """
        CREATE TRIGGER repairs_require_matching_source_demo_flags
        BEFORE INSERT ON repairs
        WHEN NOT EXISTS (
            SELECT 1 FROM faults f, users p
            WHERE f.id = NEW.fault_id AND p.id = NEW.performed_by_id
              AND f.is_demo = NEW.is_demo AND p.is_demo = NEW.is_demo
        ) OR (NEW.verified_by_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM users v WHERE v.id = NEW.verified_by_id AND v.is_demo = NEW.is_demo
        ))
        BEGIN
            SELECT RAISE(ABORT, 'repair and related records must have matching demo labels');
        END
        """,
        """
        CREATE TRIGGER diagnostics_require_matching_computer_demo_flag
        BEFORE INSERT ON diagnostics
        WHEN NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.is_demo = NEW.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'diagnostic and computer demo labels must match');
        END
        """,
        """
        CREATE TRIGGER computers_preserve_demo_provenance_update
        BEFORE UPDATE OF is_demo, lab_id ON computers
        WHEN NOT EXISTS (SELECT 1 FROM labs l WHERE l.id = NEW.lab_id AND l.is_demo = NEW.is_demo)
          OR EXISTS (SELECT 1 FROM faults f WHERE f.computer_id = OLD.id AND f.is_demo <> NEW.is_demo)
          OR EXISTS (SELECT 1 FROM diagnostics d WHERE d.computer_id = OLD.id AND d.is_demo <> NEW.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'computer demo label must match its history and laboratory');
        END
        """,
        """
        CREATE TRIGGER labs_preserve_demo_provenance_update
        BEFORE UPDATE OF is_demo ON labs
        WHEN EXISTS (SELECT 1 FROM computers c WHERE c.lab_id = OLD.id AND c.is_demo <> NEW.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'laboratory demo label must match its computers');
        END
        """,
        """
        CREATE TRIGGER users_preserve_demo_provenance_update
        BEFORE UPDATE OF is_demo ON users
        WHEN EXISTS (SELECT 1 FROM faults f WHERE f.reported_by_id = OLD.id AND f.is_demo <> NEW.is_demo)
          OR EXISTS (SELECT 1 FROM repairs r WHERE (r.performed_by_id = OLD.id OR r.verified_by_id = OLD.id) AND r.is_demo <> NEW.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'user demo label must match its maintenance history');
        END
        """,
        """
        CREATE TRIGGER faults_preserve_demo_provenance_update
        BEFORE UPDATE OF is_demo, computer_id, reported_by_id ON faults
        WHEN NOT EXISTS (
            SELECT 1 FROM computers c, users u
            WHERE c.id = NEW.computer_id AND u.id = NEW.reported_by_id
              AND c.is_demo = NEW.is_demo AND u.is_demo = NEW.is_demo
        ) OR EXISTS (SELECT 1 FROM repairs r WHERE r.fault_id = OLD.id AND r.is_demo <> NEW.is_demo)
        BEGIN
            SELECT RAISE(ABORT, 'fault demo label must match its related history');
        END
        """,
        """
        CREATE TRIGGER repairs_preserve_demo_provenance_update
        BEFORE UPDATE OF is_demo, fault_id, performed_by_id, verified_by_id ON repairs
        WHEN NOT EXISTS (
            SELECT 1 FROM faults f, users u
            WHERE f.id = NEW.fault_id AND u.id = NEW.performed_by_id
              AND f.is_demo = NEW.is_demo AND u.is_demo = NEW.is_demo
        ) OR (NEW.verified_by_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM users v WHERE v.id = NEW.verified_by_id AND v.is_demo = NEW.is_demo
        )) OR EXISTS (
            SELECT 1 FROM knowledge_base k WHERE k.repair_id = OLD.id AND k.is_demo <> NEW.is_demo
        )
        BEGIN
            SELECT RAISE(ABORT, 'repair demo label must match its related history');
        END
        """,
        """
        CREATE TRIGGER agent_credentials_require_real_computer_insert
        BEFORE INSERT ON agent_credentials
        WHEN NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.is_demo = 0)
        BEGIN
            SELECT RAISE(ABORT, 'monitoring agents can only be bound to real computers');
        END
        """,
        """
        CREATE TRIGGER agent_credentials_require_real_computer_update
        BEFORE UPDATE OF computer_id ON agent_credentials
        WHEN NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.is_demo = 0)
        BEGIN
            SELECT RAISE(ABORT, 'monitoring agents can only be bound to real computers');
        END
        """,
    )
    trigger_names = (
        "knowledge_base_requires_verified_repair_insert",
        "knowledge_base_requires_verified_repair_update",
        "verified_repair_cannot_be_downgraded_with_knowledge",
        "diagnostics_are_append_only_update",
        "diagnostics_are_append_only_delete",
        "computers_require_matching_lab_demo_flag",
        "faults_require_matching_source_demo_flags",
        "repairs_require_matching_source_demo_flags",
        "diagnostics_require_matching_computer_demo_flag",
        "computers_preserve_demo_provenance_update",
        "labs_preserve_demo_provenance_update",
        "users_preserve_demo_provenance_update",
        "faults_preserve_demo_provenance_update",
        "repairs_preserve_demo_provenance_update",
        "agent_credentials_require_real_computer_insert",
        "agent_credentials_require_real_computer_update",
    )
    with database_engine.begin() as connection:
        for trigger_name in trigger_names:
            connection.exec_driver_sql(f"DROP TRIGGER IF EXISTS {trigger_name}")
        for statement in statements:
            connection.exec_driver_sql(statement)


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


def _install_complaint_scope_triggers(database_engine: Engine) -> None:
    """Keep the lab and computer references consistent even for direct SQLite writes."""
    if database_engine.dialect.name != "sqlite":
        return
    statements = (
        """CREATE TRIGGER IF NOT EXISTS complaint_lab_computer_insert
           BEFORE INSERT ON student_complaints
           WHEN NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.lab_id = NEW.lab_id)
           BEGIN SELECT RAISE(ABORT, 'complaint computer must belong to laboratory'); END""",
        """CREATE TRIGGER IF NOT EXISTS complaint_lab_computer_update
           BEFORE UPDATE OF lab_id, computer_id ON student_complaints
           WHEN NOT EXISTS (SELECT 1 FROM computers c WHERE c.id = NEW.computer_id AND c.lab_id = NEW.lab_id)
           BEGIN SELECT RAISE(ABORT, 'complaint computer must belong to laboratory'); END""",
        """CREATE TRIGGER IF NOT EXISTS computers_preserve_complaint_lab
           BEFORE UPDATE OF lab_id ON computers
           WHEN EXISTS (SELECT 1 FROM student_complaints c WHERE c.computer_id = OLD.id AND c.lab_id <> NEW.lab_id)
           BEGIN SELECT RAISE(ABORT, 'computer has complaints in its laboratory'); END""",
    )
    with database_engine.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)
