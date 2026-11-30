from datetime import datetime, timezone

import pytest
from sqlalchemy import func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from app.database import create_database_engine, initialize_database
from app.models import (
    Base,
    Computer,
    Diagnostic,
    ExaminationProfile,
    Fault,
    KnowledgeBaseEntry,
    Laboratory,
    Repair,
    User,
)
from app.services.knowledge import create_knowledge_entry, trusted_knowledge_query
from app.services.seed_data import demo_record_counts, seed_demo_data


def add_personal_lab_computer(session, *, demo=False):
    user = User(name="Test Lab Assistant", email=f"assistant-{id(session)}@example.invalid", role="lab_assistant", is_demo=demo)
    lab = Laboratory(lab_code=f"LAB-{id(session)}", name="Test Lab", location="Test Building", is_demo=demo)
    session.add_all([user, lab])
    session.flush()
    computer = Computer(lab_id=lab.id, pc_code="PC-01", is_demo=demo)
    session.add(computer)
    session.flush()
    return user, lab, computer


def add_fault(session, user, computer, *, is_demo=False, status="open"):
    fault = Fault(
        computer_id=computer.id,
        reported_by_id=user.id,
        title="Reported application issue",
        description="The application did not behave as expected.",
        reported_symptoms="The user reports an error; no root cause has been confirmed.",
        severity="unknown",
        status=status,
        input_method="manual",
        is_demo=is_demo,
    )
    session.add(fault)
    session.flush()
    return fault


def add_verified_repair(session, user, fault, *, is_demo=False):
    repair = Repair(
        fault_id=fault.id,
        performed_by_id=user.id,
        repair_description="Applied an approved repair and tested the application.",
        verification_details="A successful connection and read-only test query were recorded.",
        verification_status="verified",
        verified_by_id=user.id,
        verified_at=datetime.now(timezone.utc),
        input_method="manual",
        is_demo=is_demo,
    )
    session.add(repair)
    session.flush()
    return repair


def test_initialization_registers_all_core_tables_and_is_repeatable(db_engine):
    expected = {"users", "labs", "computers", "faults", "repairs", "knowledge_base", "diagnostics", "exam_profiles"}
    assert expected.issubset(set(inspect(db_engine).get_table_names()))
    initialize_database(db_engine, demo_mode=False)
    assert expected.issubset(set(inspect(db_engine).get_table_names()))


def test_metric_data_migration_adds_nullable_column_without_losing_old_diagnostics(tmp_path):
    engine = create_database_engine(f"sqlite:///{tmp_path / 'legacy-monitoring.sqlite'}")
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE diagnostics (id INTEGER PRIMARY KEY, computer_id INTEGER NOT NULL, "
                "check_name VARCHAR(80) NOT NULL, check_category VARCHAR(80) NOT NULL, result VARCHAR(24) NOT NULL, "
                "measured_value FLOAT, details TEXT, data_source VARCHAR(24) NOT NULL, is_demo BOOLEAN NOT NULL, "
                "checked_at DATETIME NOT NULL, received_at DATETIME NOT NULL)"
            )
            connection.exec_driver_sql(
                "INSERT INTO diagnostics (id, computer_id, check_name, check_category, result, measured_value, details, "
                "data_source, is_demo, checked_at, received_at) VALUES (7, 44, 'cpu_usage', 'system', 'passed', 41, "
                "'legacy observation', 'agent', 0, '2026-11-30 00:00:00', '2026-11-30 00:00:00')"
            )

        initialize_database(engine, demo_mode=False)
        initialize_database(engine, demo_mode=False)

        assert "metric_data" in {column["name"] for column in inspect(engine).get_columns("diagnostics")}
        with engine.connect() as connection:
            row = connection.execute(text("SELECT id, details, metric_data FROM diagnostics WHERE id = 7")).one()
        assert row.id == 7
        assert row.details == "legacy observation"
        assert row.metric_data is None
    finally:
        engine.dispose()


def test_user_and_lab_creation(db_session):
    user = User(name="Faculty One", email="faculty@example.invalid", role="faculty")
    lab = Laboratory(lab_code="LAB-DB-1", name="DBMS Laboratory", location="Block A")
    db_session.add_all([user, lab])
    db_session.commit()
    assert user.id is not None and lab.id is not None
    assert user.is_active is True and user.is_demo is False
    assert user.created_at.tzinfo is not None and lab.updated_at.tzinfo is not None


def test_user_email_must_be_unique(db_session):
    db_session.add(User(name="A", email="same@example.invalid", role="faculty"))
    db_session.flush()
    db_session.add(User(name="B", email="same@example.invalid", role="faculty"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_user_role_constraint(db_session):
    db_session.add(User(name="Invalid Role", email="invalid@example.invalid", role="student"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_computer_defaults_to_unchecked_and_lab_pc_code_is_unique(db_session):
    _, lab, computer = add_personal_lab_computer(db_session)
    assert computer.status == "unchecked"
    db_session.add(Computer(lab_id=lab.id, pc_code="PC-01"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_same_pc_code_is_allowed_in_a_different_lab(db_session):
    _, _, first = add_personal_lab_computer(db_session)
    second_lab = Laboratory(lab_code="LAB-OTHER", name="Other Lab", location="Block B")
    db_session.add(second_lab)
    db_session.flush()
    second = Computer(lab_id=second_lab.id, pc_code="PC-01")
    db_session.add(second)
    db_session.flush()
    assert first.pc_code == second.pc_code and first.lab_id != second.lab_id


def test_foreign_key_enforcement_prevents_orphan_computer(db_session, db_engine):
    with pytest.raises(IntegrityError):
        with db_engine.begin() as connection:
            connection.execute(text("INSERT INTO computers (lab_id, pc_code, status, is_demo) VALUES (99999, 'PC-X', 'unchecked', 0)"))


def test_lab_computer_relationship_and_demo_status_must_match(db_session):
    _, lab, _ = add_personal_lab_computer(db_session)
    db_session.add(Computer(lab_id=lab.id, pc_code="PC-DEMO", is_demo=True))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_fault_creation_keeps_reported_symptoms_separate(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    fault = add_fault(db_session, user, computer)
    assert fault.reported_symptoms.startswith("The user reports")
    assert fault.severity == "unknown" and fault.status == "open"


def test_fault_status_and_input_method_constraints(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    db_session.add(Fault(computer_id=computer.id, reported_by_id=user.id, title="Bad status", description="x", reported_symptoms="x", severity="low", status="closed", input_method="manual"))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_multiple_repair_attempts_and_default_unverified_status(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    fault = add_fault(db_session, user, computer)
    first = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="First attempt", input_method="manual")
    second = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="Second attempt", input_method="manual")
    db_session.add_all([first, second])
    db_session.flush()
    assert first.verification_status == second.verification_status == "unverified"
    assert len(fault.repairs) == 2


def test_verified_repair_requires_details_timestamp_and_verifier(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    fault = add_fault(db_session, user, computer)
    repair = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="Premature verified record", verification_status="verified", input_method="manual")
    db_session.add(repair)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_knowledge_service_rejects_unverified_and_failed_repairs(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    fault = add_fault(db_session, user, computer)
    for status in ("unverified", "failed"):
        repair = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="Attempt", verification_status=status, input_method="manual")
        db_session.add(repair)
        db_session.flush()
        with pytest.raises(ValueError, match="Only verified"):
            create_knowledge_entry(db_session, repair_id=repair.id, problem_title="Issue", symptoms="Symptom", solution="Repair")


def test_database_trigger_rejects_raw_unverified_knowledge_entry(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    fault = add_fault(db_session, user, computer)
    repair = Repair(fault_id=fault.id, performed_by_id=user.id, repair_description="Attempt", input_method="manual")
    db_session.add(repair)
    db_session.flush()
    with pytest.raises(IntegrityError):
        db_session.add(KnowledgeBaseEntry(repair_id=repair.id, problem_title="Issue", symptoms="Symptom", solution="Solution"))
        db_session.flush()


def test_verified_repair_can_create_one_provenance_linked_knowledge_entry(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    fault = add_fault(db_session, user, computer)
    repair = add_verified_repair(db_session, user, fault)
    entry = create_knowledge_entry(db_session, repair_id=repair.id, problem_title="Database connection issue", symptoms="Connection refused", solution="Restart service and test connection", application="MySQL")
    assert entry.repair_id == repair.id and entry.is_demo is False
    assert entry.repair.fault.computer.id == computer.id
    assert db_session.scalars(trusted_knowledge_query()).one() == entry


def test_duplicate_knowledge_entry_for_repair_is_rejected(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    repair = add_verified_repair(db_session, user, add_fault(db_session, user, computer))
    create_knowledge_entry(db_session, repair_id=repair.id, problem_title="Issue", symptoms="Symptom", solution="Solution")
    with pytest.raises(IntegrityError):
        create_knowledge_entry(db_session, repair_id=repair.id, problem_title="Duplicate", symptoms="Symptom", solution="Other solution")


def test_demo_repairs_cannot_be_labelled_as_real_knowledge(db_session):
    user, _, computer = add_personal_lab_computer(db_session, demo=True)
    repair = add_verified_repair(db_session, user, add_fault(db_session, user, computer, is_demo=True), is_demo=True)
    entry = create_knowledge_entry(db_session, repair_id=repair.id, problem_title="Demo issue", symptoms="Demo symptom", solution="Demo resolution")
    assert entry.is_demo is True
    assert db_session.scalars(trusted_knowledge_query()).all() == []


def test_knowledge_link_prevents_downgrading_its_verified_repair(db_session):
    user, _, computer = add_personal_lab_computer(db_session)
    repair = add_verified_repair(db_session, user, add_fault(db_session, user, computer))
    create_knowledge_entry(db_session, repair_id=repair.id, problem_title="Issue", symptoms="Symptom", solution="Solution")
    repair.verification_status = "failed"
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_diagnostic_creation_and_append_only_history(db_session):
    _, _, computer = add_personal_lab_computer(db_session)
    record = Diagnostic(computer_id=computer.id, check_name="mysql_service_running", check_category="database", result="unknown", data_source="manual")
    db_session.add(record)
    db_session.flush()
    record.result = "passed"
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_diagnostic_check_name_and_result_are_validated(db_session):
    _, _, computer = add_personal_lab_computer(db_session)
    with pytest.raises(ValueError, match="Unsupported diagnostic"):
        Diagnostic(computer_id=computer.id, check_name="made_up_check", check_category="test", result="passed", data_source="manual")


def test_exam_profile_persists_expected_results(db_session):
    profile = ExaminationProfile(name="DBMS Demo Test", subject="DBMS", required_checks=[{"check_name": "mysql_connection", "expected_result": "passed"}], is_demo=True)
    db_session.add(profile)
    db_session.flush()
    assert profile.required_checks == [{"check_name": "mysql_connection", "expected_result": "passed"}]


def test_exam_profile_rejects_unknown_or_duplicate_checks(db_session):
    with pytest.raises(ValueError, match="Unsupported diagnostic"):
        ExaminationProfile(name="Unknown Check", subject="Test", required_checks=[{"check_name": "root_cause", "expected_result": "passed"}])
    with pytest.raises(ValueError, match="duplicate"):
        ExaminationProfile(name="Duplicate Check", subject="Test", required_checks=[{"check_name": "python_installed", "expected_result": "passed"}] * 2)


def test_sqlite_database_persists_after_engine_recreation(tmp_path):
    database_path = tmp_path / "persistent.sqlite"
    first_engine = create_database_engine(f"sqlite:///{database_path}")
    initialize_database(first_engine, demo_mode=False)
    factory = sessionmaker(bind=first_engine)
    with factory() as session:
        session.add(User(name="Persistent", email="persistent@example.invalid", role="faculty"))
        session.commit()
    first_engine.dispose()

    second_engine = create_database_engine(f"sqlite:///{database_path}")
    try:
        with sessionmaker(bind=second_engine)() as session:
            assert session.scalar(select(User).where(User.email == "persistent@example.invalid")).name == "Persistent"
    finally:
        second_engine.dispose()


def test_seed_generates_required_demo_counts_and_main_scenario(db_session):
    counts = seed_demo_data(db_session)
    assert counts == {
        "users": 4,
        "laboratories": 3,
        "computers": 60,
        "faults": 18,
        "repair_attempts": 12,
        "verified_repairs": 8,
        "knowledge_base_entries": 8,
        "diagnostics": 281,
        "examination_profiles": 5,
    }
    current_fault = db_session.scalar(select(Fault).where(Fault.is_demo.is_(True), Fault.computer.has(Computer.pc_code == "PC-23")))
    assert current_fault.status == "open" and current_fault.resolved_at is None
    similar_repair = db_session.scalar(select(Repair).join(Repair.fault).where(Fault.is_demo.is_(True), Fault.computer.has(Computer.pc_code == "PC-03"), Repair.verification_status == "verified"))
    assert similar_repair is not None and similar_repair.verification_details and similar_repair.verified_by_id
    assert similar_repair.knowledge_entry is not None and similar_repair.knowledge_entry.is_demo is True
    assert current_fault.computer.status != "healthy"


def test_seed_is_idempotent_and_preserves_modified_demo_and_real_records(db_session):
    real_user = User(name="Institutional User", email="real@example.invalid", role="faculty", is_demo=False)
    db_session.add(real_user)
    db_session.commit()
    initial = seed_demo_data(db_session)
    demo_user = db_session.scalar(select(User).where(User.email == "admin@demo.labnexus.invalid"))
    demo_user.name = "Edited Demo Name"
    db_session.commit()

    repeated = seed_demo_data(db_session)
    assert repeated == initial
    assert db_session.get(User, demo_user.id).name == "Edited Demo Name"
    assert db_session.scalar(select(User).where(User.email == "real@example.invalid")).is_demo is False


def test_seed_rejects_reserved_demo_identity_without_partial_inserts(db_session):
    db_session.add(User(name="Real Person", email="admin@demo.labnexus.invalid", role="admin", is_demo=False))
    db_session.commit()
    with pytest.raises(ValueError, match="conflicts with a non-demo user"):
        seed_demo_data(db_session)
    assert db_session.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))) == 0
    assert db_session.scalar(select(func.count()).select_from(Laboratory).where(Laboratory.is_demo.is_(True))) == 0


def test_seed_profile_checks_use_supported_names_and_explicit_pass_expectation(db_session):
    seed_demo_data(db_session)
    profile = db_session.scalar(select(ExaminationProfile).where(ExaminationProfile.subject == "Machine Learning"))
    assert profile.is_demo is True
    assert all(item["expected_result"] == "passed" for item in profile.required_checks)
    assert {item["check_name"] for item in profile.required_checks} == {"python_installed", "jupyter_installed", "numpy_installed", "pandas_installed", "sklearn_installed"}


def test_sample_computer_statuses_match_sample_diagnostics_and_staleness(db_session):
    seed_demo_data(db_session)
    computers = {row.pc_code: row for row in db_session.scalars(select(Computer)).all() if row.is_demo}
    healthy = computers["PC-01"]
    attention = computers["PC-07"]
    critical = computers["PC-11"]
    offline = computers["PC-13"]
    unchecked = computers["PC-17"]
    assert healthy.status == "healthy" and all(item.result == "passed" for item in healthy.diagnostics)
    assert attention.status == "attention" and any(item.result == "warning" for item in attention.diagnostics)
    assert critical.status == "critical" and any(item.result == "failed" for item in critical.diagnostics)
    assert offline.status == "offline" and offline.last_seen_at is not None
    assert all(item.result == "unknown" and item.data_source == "sample" for item in offline.diagnostics)
    assert unchecked.status == "unchecked" and unchecked.last_seen_at is None
    assert all(item.result in {"unknown", "unsupported"} and item.data_source == "sample" for item in unchecked.diagnostics)
