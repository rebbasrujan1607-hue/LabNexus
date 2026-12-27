"""Engine-parity tests. Set LABNEXUS_TEST_BACKEND=postgresql for real PG runs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import CheckConstraint, UniqueConstraint, delete, func, insert, inspect, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import check_database_connection, create_database_engine, initialize_database
from app.db_migrations.integrity_v1 import RULES
from app.models import (
    AgentCredential, Base, Complaint, Computer, Diagnostic, Fault,
    KnowledgeBaseEntry, Laboratory, MonitoringIcon, Repair, StaffLab, User,
)
from app.services.analytics import analytics_report
from app.services.complaints import normalize, submit
from app.services.seed_data import demo_record_counts


@pytest.fixture
def records(db_engine):
    with Session(db_engine, expire_on_commit=False) as db, db.begin():
        lab = Laboratory(lab_code="TEST-A", name="Test A", location="Test")
        other = Laboratory(lab_code="TEST-B", name="Test B", location="Test")
        demo = Laboratory(lab_code="TEST-D", name="Demo", location="Test", is_demo=True)
        user = User(name="Test", email="test@example.invalid", role="lab_assistant")
        demo_user = User(name="Demo", email="demo@example.invalid", role="lab_assistant", is_demo=True)
        db.add_all([lab, other, demo, user, demo_user]); db.flush()
        pc = Computer(lab_id=lab.id, pc_code="PC-01")
        demo_pc = Computer(lab_id=demo.id, pc_code="PC-01", is_demo=True)
        db.add_all([pc, demo_pc]); db.flush()
        f = Fault(computer_id=pc.id, reported_by_id=user.id, title="Test", description="Test", reported_symptoms="Test")
        db.add(f); db.flush()
        verified = Repair(fault_id=f.id, performed_by_id=user.id, repair_description="Test",
                          verification_status="verified", verification_details="Passed",
                          verified_by_id=user.id, verified_at=datetime.now(timezone.utc))
        unverified = Repair(fault_id=f.id, performed_by_id=user.id, repair_description="Test")
        db.add_all([verified, unverified]); db.flush()
        knowledge = KnowledgeBaseEntry(repair_id=verified.id, problem_title="Test", symptoms="Test", solution="Test")
        diagnostic = Diagnostic(computer_id=pc.id, check_name="cpu_usage", check_category="resource",
                                result="passed", data_source="agent")
        agent = AgentCredential(computer_id=pc.id, token_hash="a" * 64)
        complaint = Complaint(lab_id=lab.id, computer_id=pc.id, category="hardware",
                              description="Test complaint", normalized="test complaint")
        db.add_all([knowledge, diagnostic, agent, complaint]); db.flush()
        return SimpleNamespace(lab=lab.id, other=other.id, demo=demo.id, user=user.id,
                               demo_user=demo_user.id, pc=pc.id, demo_pc=demo_pc.id, f=f.id,
                               verified=verified.id, unverified=unverified.id, knowledge=knowledge.id,
                               diagnostic=diagnostic.id, agent=agent.id, complaint=complaint.id)


def invalid_write(rule, r):
    knowledge = dict(repair_id=r.unverified, problem_title="Test", symptoms="Test", solution="Test")
    diagnostic = dict(computer_id=r.pc, check_name="cpu_usage", check_category="resource",
                      result="passed", data_source="sample", is_demo=True)
    fault = dict(computer_id=r.pc, reported_by_id=r.demo_user, title="Test", description="Test", reported_symptoms="Test")
    complaint = dict(lab_id=r.other, computer_id=r.pc, category="software", description="Bad scope", normalized="bad scope")
    return {
        "knowledge_base_requires_verified_repair_insert": insert(KnowledgeBaseEntry).values(**knowledge),
        "knowledge_base_requires_verified_repair_update": update(KnowledgeBaseEntry).where(KnowledgeBaseEntry.id == r.knowledge).values(repair_id=r.unverified),
        "verified_repair_cannot_be_downgraded_with_knowledge": update(Repair).where(Repair.id == r.verified).values(verification_status="failed"),
        "diagnostics_are_append_only_update": update(Diagnostic).where(Diagnostic.id == r.diagnostic).values(details="altered"),
        "diagnostics_are_append_only_delete": delete(Diagnostic).where(Diagnostic.id == r.diagnostic),
        "computers_require_matching_lab_demo_flag": insert(Computer).values(lab_id=r.demo, pc_code="bad", is_demo=False),
        "faults_require_matching_source_demo_flags": insert(Fault).values(**fault),
        "repairs_require_matching_source_demo_flags": insert(Repair).values(fault_id=r.f, performed_by_id=r.demo_user, repair_description="Test"),
        "diagnostics_require_matching_computer_demo_flag": insert(Diagnostic).values(**diagnostic),
        "computers_preserve_demo_provenance_update": update(Computer).where(Computer.id == r.pc).values(is_demo=True),
        "labs_preserve_demo_provenance_update": update(Laboratory).where(Laboratory.id == r.lab).values(is_demo=True),
        "users_preserve_demo_provenance_update": update(User).where(User.id == r.user).values(is_demo=True),
        "faults_preserve_demo_provenance_update": update(Fault).where(Fault.id == r.f).values(reported_by_id=r.demo_user),
        "repairs_preserve_demo_provenance_update": update(Repair).where(Repair.id == r.verified).values(performed_by_id=r.demo_user),
        "agent_credentials_require_real_computer_insert": insert(AgentCredential).values(computer_id=r.demo_pc, token_hash="b" * 64),
        "agent_credentials_require_real_computer_update": update(AgentCredential).where(AgentCredential.id == r.agent).values(computer_id=r.demo_pc),
        "complaint_lab_computer_insert": insert(Complaint).values(**complaint),
        "complaint_lab_computer_update": update(Complaint).where(Complaint.id == r.complaint).values(lab_id=r.other),
        "computers_preserve_complaint_lab": update(Computer).where(Computer.id == r.pc).values(lab_id=r.other),
    }[rule]


@pytest.mark.parametrize("name,message", [(name, msg) for name, _, _, msg in RULES])
def test_each_integrity_trigger_rejects_invalid_direct_write(db_engine, records, name, message):
    with Session(db_engine) as db:
        with pytest.raises(IntegrityError, match=message):
            db.execute(invalid_write(name, records))
        db.rollback()
        assert db.get(Computer, records.pc).lab_id == records.lab
        assert db.get(Complaint, records.complaint).lab_id == records.lab


def test_migration_head_schema_and_trigger_catalog(db_engine):
    with db_engine.connect() as connection:
        inspector = inspect(connection)
        assert set(inspector.get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0005_intelligent_storage"
        statement = ("SELECT name FROM sqlite_master WHERE type='trigger'" if db_engine.dialect.name == "sqlite"
                     else "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal")
        assert set(connection.scalars(text(statement))) == {rule[0] for rule in RULES}
        for table in Base.metadata.sorted_tables:
            assert {column["name"] for column in inspector.get_columns(table.name)} == set(table.columns.keys())
            assert len(inspector.get_foreign_keys(table.name)) == len(table.foreign_key_constraints)
            assert set(inspector.get_pk_constraint(table.name)["constrained_columns"]) == set(table.primary_key.columns.keys())
            assert {c["name"] for c in inspector.get_check_constraints(table.name)} == {
                c.name for c in table.constraints if isinstance(c, CheckConstraint)}
            assert {c["name"] for c in inspector.get_unique_constraints(table.name)} == {
                c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
            expected_indexes = {index.name for index in table.indexes}
            if table.name == "student_complaints":
                expected_indexes.remove("uq_complaint_pending_normalized_hash" if db_engine.dialect.name == "sqlite"
                                        else "uq_complaint_pending_normalized")
            assert expected_indexes <= {index["name"] for index in inspector.get_indexes(table.name)}
        if db_engine.dialect.name == "postgresql":
            assert connection.scalar(text("SHOW timezone")) == "UTC"
            assert connection.scalar(text("SHOW transaction_isolation")) == "read committed"
    initialize_database(db_engine)
    assert check_database_connection(db_engine)


def test_phase_0005_backfills_current_state_without_removing_history(tmp_path):
    from alembic import command
    from alembic.config import Config
    from pathlib import Path
    from app.models import DiagnosticState, ResourceSample
    from app.models.base import utc_now

    engine = create_database_engine(f"sqlite:///{tmp_path / 'phase-0005.db'}")
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "app" / "db_migrations"))
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0004_cloud_telemetry")
        when = utc_now() - timedelta(minutes=3)
        with Session(engine) as db, db.begin():
            lab = Laboratory(lab_code="MIGRATION", name="Migration fixture", location="Disposable")
            db.add(lab); db.flush()
            computer = Computer(lab_id=lab.id, pc_code="MIGRATION-01")
            db.add(computer); db.flush()
            db.add_all([
                Diagnostic(computer_id=computer.id, check_name="mysql_service_running", check_category="database",
                           result="passed", data_source="agent", checked_at=when, received_at=when),
                Diagnostic(computer_id=computer.id, check_name="mysql_service_running", check_category="database",
                           result="failed", data_source="agent", checked_at=when + timedelta(minutes=1),
                           received_at=when + timedelta(minutes=1)),
                ResourceSample(computer_id=computer.id, checked_at=when, cpu_percent=91, ram_percent=55),
            ])
            computer_id = computer.id
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        with Session(engine) as db:
            history = db.scalars(select(Diagnostic).where(Diagnostic.computer_id == computer_id)
                                 .order_by(Diagnostic.checked_at)).all()
            state = db.scalar(select(DiagnosticState).where(DiagnosticState.computer_id == computer_id))
            assert len(history) == 2 and [row.result for row in history] == ["passed", "failed"]
            assert state.result == "failed" and state.observation_count == 1
            assert state.first_observed_at == when and state.last_observed_at == when + timedelta(minutes=1)
            assert db.scalar(select(func.count()).select_from(ResourceSample).where(
                ResourceSample.computer_id == computer_id)) == 1
        with engine.connect() as connection:
            indexes = {row["name"] for row in inspect(connection).get_indexes("diagnostics")}
            assert "ix_diagnostics_agent_latest" not in indexes
            assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0005_intelligent_storage"
    finally:
        engine.dispose()


def test_json_binary_utc_analytics_and_repeated_seed(db_engine, records):
    payload = {"nested": {"units": "GiB", "value": 2.5}, "array": [True, None, "日本語"]}
    image = b"\x89PNG\r\n\x1a\n\x00\xff"
    when = datetime(2026, 1, 1, 1, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    with Session(db_engine) as db, db.begin():
        db.add(MonitoringIcon(sha256=sha256(image).hexdigest(), png=image))
        db.add(Diagnostic(computer_id=records.pc, check_name="ram_usage", check_category="resource",
                          result="passed", data_source="agent", metric_data=payload, checked_at=when))
    initialize_database(db_engine, demo_mode=True)
    with Session(db_engine) as db:
        observation = db.scalar(select(Diagnostic).where(Diagnostic.computer_id == records.pc, Diagnostic.check_name == "ram_usage"))
        assert observation.metric_data == payload
        assert observation.checked_at == when.astimezone(timezone.utc)
        assert observation.checked_at.utcoffset() == timedelta(0)
        assert db.get(MonitoringIcon, sha256(image).hexdigest()).png == image
        before = demo_record_counts(db)
        if db_engine.dialect.name == "postgresql":
            db.execute(text("SET LOCAL TIME ZONE 'Pacific/Honolulu'"))
        report = analytics_report(db, lab_id=None, period="all", start_date=None, end_date=None)
        assert report["faults"]["total_reported_in_period"] == before["faults"]
    initialize_database(db_engine, demo_mode=True)
    with Session(db_engine) as db:
        assert demo_record_counts(db) == before
        assert db.get(Computer, records.pc).pc_code == "PC-01"


def _payload(records, description):
    return SimpleNamespace(lab_id=records.lab, computer_id=records.pc, category="software", description=description)


@pytest.mark.parametrize("descriptions", [
    ("MySQL not opening", "MySQL not opening"),
    ("MySQL not opening", "Unable to launch MySQL"),
])
def test_concurrent_duplicate_submission(db_engine, records, descriptions):
    barrier = Barrier(2)

    def worker(description):
        with Session(db_engine) as db:
            barrier.wait(timeout=10)
            try:
                submit(db, _payload(records, description))
                db.commit()
                return 201
            except HTTPException as exc:
                db.rollback()
                return exc.status_code

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(worker, descriptions))
    assert sorted(results) == [201, 409]
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(Complaint).where(Complaint.category == "software")) == 1


def test_submission_rollback_releases_transaction_lock(db_engine, records):
    with Session(db_engine) as db:
        submit(db, _payload(records, "MySQL not opening"))
        db.rollback()
    with Session(db_engine) as db, db.begin():
        row = submit(db, _payload(records, "Unable to launch MySQL"))
        assert row.id
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(Complaint).where(Complaint.category == "software")) == 1


def test_partial_unique_index_large_unicode_and_solved_recurrence(db_engine, records):
    # Diverse 3-byte characters exceed a PostgreSQL B-tree's inline key limit.
    description = "".join(chr(0x4e00 + (i * 7919) % 20000) for i in range(1000))
    value = normalize(description)
    assert len(value.encode()) > 2704
    data = dict(lab_id=records.lab, computer_id=records.pc, category="software",
                description=description, normalized=value)
    with Session(db_engine) as db, db.begin():
        db.execute(insert(Complaint).values(**data))
    with Session(db_engine) as db:
        with pytest.raises(IntegrityError):
            db.execute(insert(Complaint).values(**data))
        db.rollback()
        db.execute(update(Complaint).where(Complaint.category == "software").values(status="solved", resolved_at=datetime.now(timezone.utc)))
        db.execute(insert(Complaint).values(**data))
        db.commit()


def test_postgresql_connection_recovery(db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL-specific pooled connection recovery")
    with db_engine.connect() as first, db_engine.connect() as second:
        pid = first.scalar(text("SELECT pg_backend_pid()"))
        first.close()
        assert second.scalar(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
    assert check_database_connection(db_engine)


def test_parent_provenance_locked_during_child_insert(db_engine):
    if db_engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL row-lock concurrency test")
    with Session(db_engine) as db, db.begin():
        lab = Laboratory(lab_code="LOCK-TEST", name="Test", location="Test")
        db.add(lab); db.flush(); lab_id = lab.id
    started = Event()

    def update_parent():
        with Session(db_engine) as db:
            started.set()
            with pytest.raises(IntegrityError, match="laboratory demo label must match"):
                db.execute(update(Laboratory).where(Laboratory.id == lab_id).values(is_demo=True))
            db.rollback()

    with ThreadPoolExecutor(max_workers=1) as executor:
        with Session(db_engine) as db, db.begin():
            db.add(Computer(lab_id=lab_id, pc_code="LOCK", is_demo=False))
            db.flush()
            future = executor.submit(update_parent)
            assert started.wait(5)
        future.result(timeout=10)


@pytest.mark.parametrize("url", [
    "postgresql://user@example.invalid/lab?sslmode=disable",
    "postgresql://user@example.invalid/lab?sslmode=require",
    "postgresql://user@example.invalid/lab?host=127.0.0.1",
    "postgresql://user@example.invalid/lab?options=-csearch_path=unsafe",
    "postgresql+psycopg2://user@example.invalid/lab",
])
def test_insecure_postgres_configuration_is_rejected(url):
    with pytest.raises(ValueError):
        create_database_engine(url)


def test_remote_url_uses_verified_tls_and_psycopg():
    pytest.importorskip("psycopg")
    engine = create_database_engine("postgresql://user@example.invalid/lab")
    try:
        assert engine.dialect.driver == "psycopg"
        assert engine.url.query["sslmode"] == "verify-full"
        assert engine.pool.size() == 5
        assert engine.pool._pre_ping
    finally:
        engine.dispose()


def test_legacy_sqlite_adoption_preserves_records_and_credentials(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    try:
        initialize_database(engine)
        with Session(engine) as db, db.begin():
            lab = Laboratory(lab_code="LEGACY", name="Test", location="Test")
            db.add(lab); db.flush()
            pc = Computer(lab_id=lab.id, pc_code="PC-LEGACY", display_name="Legacy test")
            db.add(pc); db.flush()
            db.add(AgentCredential(computer_id=pc.id, token_hash="c" * 64))
            pc_id = pc.id
        # Represent an existing unversioned installation, as before Phase 3.
        with engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE alembic_version")
            connection.exec_driver_sql("DROP INDEX IF EXISTS ix_diagnostics_agent_latest")
            connection.exec_driver_sql("DROP TABLE diagnostic_states")
            connection.exec_driver_sql("DROP TABLE resource_sample_buckets")
            connection.exec_driver_sql("ALTER TABLE monitoring_snapshots DROP COLUMN telemetry_digest")
            connection.exec_driver_sql("ALTER TABLE monitoring_snapshots DROP COLUMN software_payload")
            connection.exec_driver_sql("ALTER TABLE monitoring_snapshots DROP COLUMN software_digest")
            for table in ("cloud_staff_identities", "cloud_student_grants", "cloud_rate_buckets", "cloud_agent_reports"):
                connection.exec_driver_sql(f"DROP TABLE {table}")
            for name, _, _, _ in RULES:
                connection.exec_driver_sql(f"DROP TRIGGER {name}")
            connection.exec_driver_sql("ALTER TABLE computers DROP COLUMN monitoring_enabled")
            connection.exec_driver_sql("ALTER TABLE computers DROP COLUMN deleted_at")
            connection.exec_driver_sql("ALTER TABLE diagnostics DROP COLUMN metric_data")
            connection.exec_driver_sql("ALTER TABLE agent_enrollments DROP COLUMN runtime_mode")
            for field in ("runtime_mode", "extended_consent", "icons_consent"):
                connection.exec_driver_sql(f"ALTER TABLE agent_credentials DROP COLUMN {field}")
        initialize_database(engine)
        initialize_database(engine)
        with Session(engine) as db:
            pc = db.get(Computer, pc_id)
            assert pc.display_name == "Legacy test" and pc.monitoring_enabled and pc.deleted_at is None
            assert db.scalar(select(AgentCredential.token_hash)) == "c" * 64
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA quick_check").scalar() == "ok"
            assert not connection.exec_driver_sql("PRAGMA foreign_key_check").all()
    finally:
        engine.dispose()


def test_sqlite_migration_failure_rolls_back_schema_and_version(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'inconsistent-legacy.db'}")
    try:
        with engine.begin() as connection:
            # Deliberately unsupported legacy table; index creation must fail,
            # and all preceding DDL and the revision stamp must be rolled back.
            connection.exec_driver_sql("CREATE TABLE computers (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql("INSERT INTO computers VALUES (7)")
        with pytest.raises(Exception):
            initialize_database(engine)
        with engine.connect() as connection:
            assert inspect(connection).get_table_names() == ["computers"]
            assert [column["name"] for column in inspect(connection).get_columns("computers")] == ["id"]
            assert connection.exec_driver_sql("SELECT id FROM computers").scalar() == 7
    finally:
        engine.dispose()


def test_postgresql_unversioned_nonempty_refused_without_changes():
    import os
    if os.environ.get("LABNEXUS_TEST_BACKEND") != "postgresql":
        pytest.skip("Real PostgreSQL migration test")
    from postgres_test_support import disposable_postgres
    with disposable_postgres() as engine:
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE unrelated_test (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql("INSERT INTO unrelated_test VALUES (9)")
        with pytest.raises(RuntimeError, match="non-empty PostgreSQL"):
            initialize_database(engine)
        with engine.connect() as connection:
            assert inspect(connection).get_table_names() == ["unrelated_test"]
            assert connection.exec_driver_sql("SELECT id FROM unrelated_test").scalar() == 9


def test_concurrent_initialization_on_fresh_database(tmp_path):
    import os
    from contextlib import nullcontext
    from app.db_migrations.runner import initialize_engine
    if os.environ.get("LABNEXUS_TEST_BACKEND") == "postgresql":
        from postgres_test_support import disposable_postgres
        factory = disposable_postgres()
    else:
        factory = nullcontext(create_database_engine(f"sqlite:///{tmp_path / 'concurrent.db'}"))
    with factory as engine:
        try:
            barrier = Barrier(2)

            def initialize(_):
                barrier.wait(timeout=10)
                # Call directly to verify the database lock even without the
                # application process-local initialization lock.
                initialize_engine(engine, demo_mode=True)

            with ThreadPoolExecutor(max_workers=2) as workers:
                list(workers.map(initialize, range(2)))
            with Session(engine) as db:
                counts = demo_record_counts(db)
                assert counts["laboratories"] == 3 and counts["computers"] > 0
                assert db.scalar(text("SELECT count(*) FROM alembic_version")) == 1
        finally:
            engine.dispose()


def test_foreign_key_without_cross_table_trigger(db_engine):
    with Session(db_engine) as db:
        with pytest.raises(IntegrityError) as error:
            db.execute(insert(StaffLab).values(staff_id=99999, lab_id=99999))
        if db_engine.dialect.name == "postgresql":
            assert error.value.orig.sqlstate == "23503"
        db.rollback()
