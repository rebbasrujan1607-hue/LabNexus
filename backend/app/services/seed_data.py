"""Idempotent, fictional demonstration dataset for hackathon evaluation."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Computer,
    Diagnostic,
    ExaminationProfile,
    Fault,
    KnowledgeBaseEntry,
    Laboratory,
    Repair,
    User,
)
from app.models.base import utc_now
from app.services.knowledge import create_knowledge_entry

DEMO_MARKER_LAB_CODE = "DEMO-DBMS-LAB"

LABS = (
    ("DEMO-DBMS-LAB", "DBMS Laboratory", "Demonstration Building · Room D-101", "Fictional database systems lab; demonstration records only."),
    ("DEMO-PROG-LAB", "Programming Laboratory", "Demonstration Building · Room P-204", "Fictional programming lab; demonstration records only."),
    ("DEMO-ML-LAB", "Machine Learning Laboratory", "Demonstration Building · Room M-301", "Fictional machine learning lab; demonstration records only."),
)

PROFILE_CHECKS = {
    "DBMS": ("mysql_installed", "mysql_service_running", "mysql_connection", "mysql_query_execution"),
    "Java": ("java_installed", "java_compiler_available", "java_program_execution"),
    "Python": ("python_installed", "python_program_execution"),
    "Machine Learning": ("python_installed", "jupyter_installed", "numpy_installed", "pandas_installed", "sklearn_installed"),
    "Web Development": ("nodejs_installed", "browser_available", "network_connected"),
}


def _get_or_create_demo_user(session: Session, email: str, name: str, role: str) -> User:
    existing = session.scalar(select(User).where(User.email == email))
    if existing:
        if not existing.is_demo:
            raise ValueError(f"Reserved demonstration identity {email} conflicts with a non-demo user")
        return existing
    user = User(name=name, email=email, role=role, is_active=True, is_demo=True)
    session.add(user)
    session.flush()
    return user


def _get_or_create_demo_lab(session: Session, code: str, name: str, location: str, description: str) -> Laboratory:
    existing = session.scalar(select(Laboratory).where(Laboratory.lab_code == code))
    if existing:
        if not existing.is_demo:
            raise ValueError(f"Reserved demonstration lab code {code} conflicts with a non-demo laboratory")
        return existing
    lab = Laboratory(lab_code=code, name=name, location=location, description=description, is_demo=True)
    session.add(lab)
    session.flush()
    return lab


def _diagnostic_status_for(status: str, check_index: int) -> str:
    if status == "healthy":
        return "passed"
    if status == "attention":
        return "warning" if check_index == 0 else "passed"
    if status == "critical":
        return "failed" if check_index == 0 else "passed"
    if status == "offline":
        return "unknown"
    return "unsupported" if check_index % 2 else "unknown"


def _computer_status(local_number: int, pc_code: str) -> str:
    if pc_code == "PC-23":
        return "attention"
    if local_number <= 6:
        return "healthy"
    if local_number <= 10:
        return "attention"
    if local_number <= 12:
        return "critical"
    if local_number <= 16:
        return "offline"
    return "unchecked"


def _create_computers_and_diagnostics(session: Session, labs: list[Laboratory]) -> dict[str, Computer]:
    check_groups = (
        PROFILE_CHECKS["DBMS"],
        PROFILE_CHECKS["Java"] + PROFILE_CHECKS["Python"],
        PROFILE_CHECKS["Machine Learning"],
    )
    category_by_check = {
        name: category
        for category, names in (
            ("database", PROFILE_CHECKS["DBMS"]),
            ("programming", check_groups[1]),
            ("machine_learning", PROFILE_CHECKS["Machine Learning"]),
        )
        for name in names
    }
    computers: dict[str, Computer] = {}
    now = utc_now()

    for group_index, lab in enumerate(labs):
        for local_number in range(1, 21):
            number = group_index * 20 + local_number
            pc_code = f"PC-{number:02d}"
            status = _computer_status(local_number, pc_code)
            last_seen = now - timedelta(days=4) if status == "offline" else None if status == "unchecked" else now - timedelta(minutes=2 + local_number)
            computer = Computer(
                lab=lab,
                pc_code=pc_code,
                hostname=f"DEMO-{lab.lab_code.removeprefix('DEMO-').replace('-LAB', '')}-{local_number:02d}",
                operating_system="Windows 11 (illustrative sample)",
                status=status,
                last_seen_at=last_seen,
                is_demo=True,
            )
            session.add(computer)
            session.flush()
            computers[pc_code] = computer

            for check_index, check_name in enumerate(check_groups[group_index]):
                checked_at = now - timedelta(days=4) if status == "offline" else now - timedelta(days=30) if status == "unchecked" else now - timedelta(minutes=3 + check_index)
                result = _diagnostic_status_for(status, check_index)
                details = "Illustrative sample observation; not collected from a physical computer."
                if status == "unchecked":
                    details = "No current check is available; this old unsupported/unknown sample is not evidence of readiness."
                if status == "offline":
                    details = "Illustrative last observation is stale; computer is classified offline."
                session.add(
                    Diagnostic(
                        computer_id=computer.id,
                        check_name=check_name,
                        check_category=category_by_check[check_name],
                        result=result,
                        details=details,
                        data_source="sample",
                        is_demo=True,
                        checked_at=checked_at,
                        received_at=checked_at,
                    )
                )

    # The current PC-23 report does not assert a MySQL service state.
    session.add(
        Diagnostic(
            computer_id=computers["PC-23"].id,
            check_name="mysql_service_running",
            check_category="database",
            result="unknown",
            details="MySQL service state has not been checked; the fault contains user-reported symptoms only.",
            data_source="sample",
            is_demo=True,
            checked_at=now,
            received_at=now,
        )
    )
    return computers


FAULT_SEEDS = (
    ("PC-23", "MySQL client does not open", "MySQL", "User reports that the MySQL client does not open after launch.", "The service state has not been confirmed.", "high", "open"),
    ("PC-03", "MySQL service unavailable", "MySQL", "A previous user could not connect to the local database.", "Connection failed; service cause was subsequently checked during repair.", "high", "resolved"),
    ("PC-04", "Database connection failed", "MySQL", "Workbench reports a connection error.", "Connection error reported; no root cause inferred from the report.", "medium", "resolved"),
    ("PC-05", "MySQL login rejected", "MySQL", "User reports that a MySQL login attempt was rejected.", "Authentication failure was reported by the user; no password recorded.", "medium", "open"),
    ("PC-22", "Java development kit unavailable", "Java", "The Java compiler command is not available to the user.", "JDK availability requires diagnostic confirmation.", "high", "resolved"),
    ("PC-24", "Java command not found", "Java", "Java works in one terminal but not another.", "PATH configuration is suspected by reporter, not verified.", "medium", "in_progress"),
    ("PC-26", "Java program did not compile", "Java", "A classroom test program did not compile.", "Compiler output was reported; no cause assumed.", "medium", "resolved"),
    ("PC-46", "Jupyter Notebook unavailable", "Jupyter", "Faculty cannot find Jupyter Notebook in the application launcher.", "Installation state requires a check.", "high", "escalated"),
    ("PC-47", "NumPy import unavailable", "Python", "A notebook reports an import error for NumPy.", "Package availability was later checked by the repairer.", "medium", "resolved"),
    ("PC-48", "Pandas import unavailable", "Python", "A Python session reports that pandas cannot be imported.", "The reported import issue is not treated as a verified package diagnosis.", "medium", "open"),
    ("PC-43", "Python command unavailable", "Python", "The python command is not found from the lab terminal.", "Installation and PATH state were checked during the repair.", "high", "resolved"),
    ("PC-50", "Network access interrupted", "Network", "The computer cannot reach the configured learning resource.", "Connectivity issue reported; no network cause inferred.", "high", "resolved"),
    ("PC-53", "Disk space warning reported", "Operating System", "A user reports a low disk space warning.", "Available space must be measured before cleanup.", "medium", "in_progress"),
    ("PC-54", "Network connection intermittent", "Network", "The network connection drops during a practical session.", "Intermittent behavior reported; awaiting lab assistant review.", "high", "escalated"),
    ("PC-41", "Node.js command unavailable", "Node.js", "The node command is not found in the project terminal.", "Installation status has not been confirmed.", "medium", "open"),
    ("PC-45", "Scikit-learn import unavailable", "Python", "A machine learning exercise reports a scikit-learn import error.", "Package state requires verification.", "medium", "in_progress"),
    ("PC-12", "MySQL query output unexpected", "MySQL", "A user reports unexpected output after a query.", "Query and database state need review; no diagnosis recorded.", "low", "open"),
    ("PC-37", "Python exercise did not run", "Python", "A sample script did not execute in the lab session.", "Execution environment was checked as part of the repair.", "medium", "resolved"),
)

REPAIR_SEEDS = (
    (2, "Restarted the MySQL service after confirming it was stopped.", "A lab assistant opened a test connection and ran a harmless SELECT 1 query successfully.", "verified"),
    (3, "Reviewed the local MySQL service and restarted it.", "Database connection and a read-only test query both succeeded.", "verified"),
    (5, "Installed the approved JDK package from the lab's managed software source.", "The java and javac versions were checked and a small test program compiled and ran.", "verified"),
    (6, "Reviewed the user PATH entry and corrected the JDK bin path.", None, "unverified"),
    (7, "Checked the compiler output and corrected the source file encoding.", "The same test program compiled and ran after the encoding correction.", "verified"),
    (8, "Checked the approved Jupyter installation options; installation was not completed.", None, "failed"),
    (9, "Installed the approved NumPy package in the lab Python environment.", "Imported NumPy and displayed its version in a new Python session.", "verified"),
    (11, "Repaired the lab Python launcher configuration.", "Ran the agreed sample Python exercise and confirmed successful completion.", "verified"),
    (12, "Corrected the network adapter configuration with the lab administrator.", "Verified connectivity to the approved test endpoint and campus DNS.", "verified"),
    (13, "Reviewed available disk information; no cleanup was performed.", None, "failed"),
    (16, "Checked the package source and attempted an environment update.", None, "unverified"),
    (18, "Re-selected the lab Python environment for the exercise.", "Executed the approved sample script and confirmed the expected output.", "verified"),
)


def _create_faults(session: Session, computers: dict[str, Computer], users: dict[str, User]) -> list[Fault]:
    now = utc_now()
    faults: list[Fault] = []
    for index, seed in enumerate(FAULT_SEEDS, start=1):
        pc_code, title, application, description, symptoms, severity, status = seed
        occurred_at = now - timedelta(days=index + 1)
        fault = Fault(
            computer_id=computers[pc_code].id,
            reported_by_id=(users["faculty_one"] if index % 2 else users["faculty_two"]).id,
            application=application,
            title=title,
            description=description,
            reported_symptoms=symptoms,
            severity=severity,
            status=status,
            input_method="manual",
            is_demo=True,
            reported_at=occurred_at,
            updated_at=occurred_at,
            resolved_at=occurred_at + timedelta(hours=2) if status == "resolved" else None,
        )
        session.add(fault)
        faults.append(fault)
    session.flush()
    return faults


def _create_repairs_and_knowledge(session: Session, faults: list[Fault], users: dict[str, User]) -> None:
    for fault_number, description, verification, status in REPAIR_SEEDS:
        fault = faults[fault_number - 1]
        created_at = fault.reported_at + timedelta(hours=1)
        verified = status == "verified"
        repair = Repair(
            fault_id=fault.id,
            performed_by_id=users["assistant"].id,
            repair_description=description,
            verification_details=verification,
            verification_status=status,
            verified_by_id=users["assistant"].id if verified else None,
            verified_at=created_at + timedelta(minutes=30) if verified else None,
            input_method="manual",
            is_demo=True,
            created_at=created_at,
            updated_at=created_at,
        )
        session.add(repair)
        session.flush()
        if verified:
            create_knowledge_entry(
                session,
                repair_id=repair.id,
                problem_title=fault.title,
                symptoms=fault.reported_symptoms,
                solution=description,
                application=fault.application,
                keywords=f"{fault.application or ''}, verified sample repair, {fault.title}".strip(", "),
            )


def _create_profiles(session: Session) -> None:
    for subject, checks in PROFILE_CHECKS.items():
        session.add(
            ExaminationProfile(
                name=f"{subject} Laboratory Exam (Demo)",
                subject=subject,
                description="Illustrative exam requirements for the LabNexus demonstration; no readiness result is implied.",
                required_checks=[{"check_name": name, "expected_result": "passed"} for name in checks],
                is_active=True,
                is_demo=True,
            )
        )


def seed_demo_data(session: Session) -> dict[str, int]:
    """Insert the complete demo set once; preserve all data on later calls."""
    try:
        with session.begin():
            existing_marker = session.scalar(select(Laboratory).where(Laboratory.lab_code == DEMO_MARKER_LAB_CODE))
            if existing_marker is not None:
                if not existing_marker.is_demo:
                    raise ValueError("The reserved demo lab marker is occupied by a non-demo laboratory")
                return demo_record_counts(session)

            users = {
                "admin": _get_or_create_demo_user(session, "admin@demo.labnexus.invalid", "Avery Demo", "admin"),
                "assistant": _get_or_create_demo_user(session, "assistant@demo.labnexus.invalid", "Jordan Demo", "lab_assistant"),
                "faculty_one": _get_or_create_demo_user(session, "faculty.one@demo.labnexus.invalid", "Riley Demo", "faculty"),
                "faculty_two": _get_or_create_demo_user(session, "faculty.two@demo.labnexus.invalid", "Casey Demo", "faculty"),
            }
            labs = [_get_or_create_demo_lab(session, *values) for values in LABS]
            computers = _create_computers_and_diagnostics(session, labs)
            faults = _create_faults(session, computers, users)
            _create_repairs_and_knowledge(session, faults, users)
            _create_profiles(session)
    except Exception:
        session.rollback()
        raise

    return demo_record_counts(session)


def demo_record_counts(session: Session) -> dict[str, int]:
    """Return persisted demonstration row counts for inspection and reports."""
    counts = {}
    for label, model in (
        ("users", User),
        ("laboratories", Laboratory),
        ("computers", Computer),
        ("faults", Fault),
        ("repair_attempts", Repair),
        ("verified_repairs", Repair),
        ("knowledge_base_entries", KnowledgeBaseEntry),
        ("diagnostics", Diagnostic),
        ("examination_profiles", ExaminationProfile),
    ):
        statement = select(func.count()).select_from(model).where(model.is_demo.is_(True))
        if label == "verified_repairs":
            statement = statement.where(Repair.verification_status == "verified")
        counts[label] = session.scalar(statement) or 0
    return counts
