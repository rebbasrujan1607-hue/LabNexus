from datetime import timedelta
import pytest

from sqlalchemy import select

from app.models import Computer, Diagnostic, Fault, Laboratory, StaffLab, StaffAccount
from app.models.base import utc_now
from app.models.complaint import Complaint
from app.services.voice_guidance import matches, signals


def ask(api, text, **extra):
    response = api("POST", "/api/voice/interpret", json={"text": text, **extra})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("utterance", [
    "Python does not recognize the command.",
    "Python command not recognized.",
    "Java compiler not detected.",
    "The keyboard is not working.",
    "Jupyter is not opening.",
    "MySQL service is not starting.",
    "The mouse is not responding.",
    "The mouse isn't responding.",
    "Jupyter isn’t launching.",
    "Python doesn’t recognize the command.",
    "Jupyter is unable to launch.",
    "Java fails to run.",
    "Python is installed but not working.",
    "MySQL is getting an error.",
    "PC-23 lo MySQL open avvatledu.",
    "What is the fix for Python command not recognized on Windows?",
])
def test_natural_symptoms_produce_read_only_guidance(api, utterance):
    guide = ask(api, utterance, input_method="wispr_flow_dictation")["guidance"]
    assert "Troubleshooting" in guide["request_types"]
    assert guide["steps"]
    assert not guide["record_action_requested"]


def test_diagnosis_and_combined_request_are_read_only(api, db_session):
    api("GET", "/api/health")  # seed the isolated fixture
    before = db_session.query(Fault).count()
    body = ask(api, "MySQL is not opening on PC-23. How can I fix it, and are other computers facing the same problem?")
    guide = body["guidance"]
    assert guide["computer"]["pc_code"] == "PC-23"
    assert {"Troubleshooting", "Similar problems"} <= set(guide["request_types"])
    assert guide["steps"] and all(s["expected"] and s["otherwise"] for s in guide["steps"])
    assert guide["steps"][-1]["command"] == "SELECT 1;"
    assert not guide["record_action_requested"]
    assert body["input_method"] is None
    assert db_session.query(Fault).count() == before


def test_status_only_has_timestamps_and_no_troubleshooting(api):
    guide = ask(api, "What is the current status of PC-23?")["guidance"]
    assert guide["computer"]["pc_code"] == "PC-23"
    assert guide["status"]["latest_observation"]
    assert guide["status"]["observations"]
    assert guide["steps"] == []


def test_similar_reports_deduplicate_devices_and_exclude_resolved_and_self(api, db_session):
    api("GET", "/api/health")
    pc = db_session.scalar(select(Computer).where(Computer.pc_code == "PC-07"))
    db_session.add(Complaint(lab_id=pc.lab_id, computer_id=pc.id, category="software",
                             description="MySQL is not opening", normalized="mysql is not opening"))
    db_session.add(Fault(computer_id=pc.id, reported_by_id=db_session.scalar(select(Fault.reported_by_id)),
                         title="MySQL not opening", description="Client fails", reported_symptoms="MySQL is not opening",
                         application="MySQL", is_demo=True, status="open"))
    db_session.commit()
    g = ask(api, "Are other computers facing the same MySQL not opening problem on PC-23?")["guidance"]
    assert g["current_computers"] == len({x["computer"]["id"] for x in g["current"]})
    assert any(x["source"] == "Unverified student complaint" for x in g["current"])
    assert all(x["computer"]["pc_code"] != "PC-23" for x in g["current"])
    assert all(x["status"] != "resolved" for x in g["current"])


def test_matching_is_symptom_specific():
    assert matches("MySQL", signals("MySQL authentication failure"), "MySQL login failure")
    assert not matches("MySQL", signals("MySQL not opening"), "MySQL authentication failure")
    assert not matches("MySQL", signals("MySQL not opening"), "Java not opening")


def test_stale_diagnostic_is_not_current_evidence(api, db_session):
    api("GET", "/api/health")
    pc = db_session.scalar(select(Computer).where(Computer.pc_code == "PC-07"))
    db_session.add(Diagnostic(computer_id=pc.id, check_name="mysql_service_running", check_category="service",
                             result="failed", data_source="sample", is_demo=True,
                             checked_at=utc_now() - timedelta(days=30)))
    db_session.commit()
    g = ask(api, "MySQL service not running on PC-23")["guidance"]
    assert not any(x["computer"]["id"] == pc.id and x["source"] == "Sample diagnostic" for x in g["current"])


def test_verified_solutions_require_provenance(api):
    g = ask(api, "MySQL login failure on PC-05")["guidance"]
    assert all(x["verified_at"] and x["repair_id"] and x["fault_id"] for x in g["solutions"])
    g = ask(api, "Find previous solutions for MySQL service stopped on PC-23")["guidance"]
    assert g["solutions"]
    assert all(x["computer"]["is_demo"] for x in g["solutions"])


def test_general_troubleshooting_and_unknown_pc(api):
    g = ask(api, "The monitor screen is flickering")["guidance"]
    assert g["computer"] is None and g["steps"]
    g = ask(api, "MySQL not opening on PC-999")["guidance"]
    assert g["computer"] is None and any("not found" in x for x in g["limitations"])


def test_faculty_cannot_search_outside_assigned_labs(api, db_session):
    api("GET", "/api/health")
    faculty = db_session.scalar(select(StaffAccount).where(StaffAccount.role == "faculty"))
    labs = db_session.scalars(select(Laboratory).order_by(Laboratory.id)).all()
    db_session.query(StaffLab).filter(StaffLab.staff_id == faculty.id, StaffLab.lab_id != labs[0].id).delete()
    db_session.commit()
    g = api("POST", "/api/voice/interpret", staff_role="faculty",
            json={"text": "Java command not recognized on PC-24"}).json()["guidance"]
    assert g["computer"] is None
    assert all(x["computer"]["lab_name"] == labs[0].name for x in g["current"] + g["historical"])


def test_no_anonymous_or_student_voice_access(api):
    from httpx import ASGITransport, AsyncClient
    import asyncio
    from app.main import app
    async def run():
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
            return await client.post("/api/voice/interpret", json={"text": "status of PC-23"})
    assert asyncio.run(run()).status_code == 401


def test_unsafe_request_never_returns_guidance(api):
    body = ask(api, "Delete all computer records")
    assert body["response_kind"] == "unsafe_action"
    assert body["guidance"] is None


def test_real_status_requires_operator_session_and_staff_lab_scope(api, db_session, monkeypatch):
    import hashlib
    from app.config import Settings
    from app.routes import dependencies
    from app.models import MonitoringOperatorSession
    from app.services.monitoring import MONITORING_SESSION_COOKIE, operator_credential_version

    api("GET", "/api/health")
    lab = Laboratory(lab_code="REAL-TEST", name="Private lab", location="Test", is_demo=False)
    db_session.add(lab)
    db_session.flush()
    pc = Computer(lab_id=lab.id, pc_code="LAB-MAC-02", is_demo=False, last_seen_at=utc_now())
    db_session.add(pc)
    db_session.flush()
    db_session.add(Diagnostic(computer_id=pc.id, check_name="cpu_usage", check_category="resource",
                              result="passed", measured_value=12, data_source="agent", is_demo=False))
    settings = Settings(_env_file=None, app_env="test", demo_mode=True, monitoring_operator_token="test-operator-value")
    monkeypatch.setattr(dependencies, "get_settings", lambda: settings)
    from app.routes import voice as voice_routes
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    raw = "test-browser-session"
    db_session.add(MonitoringOperatorSession(
        session_id_hash=hashlib.sha256(raw.encode()).hexdigest(),
        credential_version=operator_credential_version(settings.monitoring_operator_token),
        created_at=utc_now(), expires_at=utc_now() + timedelta(hours=1), last_activity_at=utc_now()))
    db_session.commit()
    without = ask(api, "What is the status of LAB-MAC-02?")["guidance"]
    assert without["computer"] is None
    headers = {"Cookie": f"{MONITORING_SESSION_COOKIE}={raw}"}
    response = api("POST", "/api/voice/interpret", headers=headers, json={"text": "What is the status of LAB-MAC-02?"})
    assert response.status_code == 200, response.text
    status = response.json()["guidance"]["status"]
    assert status["computer"]["id"] == pc.id and status["connection"] == "online"
    assert status["observations"][0]["measured_value"] == 12
    restricted = api("POST", "/api/voice/interpret", staff_role="faculty", headers=headers,
                     json={"text": "What is the status of LAB-MAC-02?"})
    assert restricted.json()["guidance"]["computer"] is None


def test_selected_exam_readiness_uses_existing_profile(api):
    guide = ask(api, "Is PC-07 ready for the DBMS lab?")["guidance"]
    assert guide["readiness"]["status"] in {"ready", "not_ready", "attention", "offline", "unchecked"}
    assert guide["readiness"]["is_demo"]
    assert guide["steps"] == []


def test_unknown_os_commands_are_explicitly_labelled(api):
    guide = ask(api, "Python command not recognized")["guidance"]
    commands = [step for step in guide["steps"] if step["command"]]
    assert {step["environment"] for step in commands} == {"Windows PowerShell", "macOS/Linux Terminal"}
    assert all(not step["admin_required"] for step in commands)


def test_stored_credentials_are_redacted():
    from app.services.voice_guidance import safe_excerpt
    value = safe_excerpt("Connection failed; password=private-value user@example.org Bearer private-token")
    assert "private-value" not in value and "user@example.org" not in value and "private-token" not in value


def test_status_is_only_returned_when_explicitly_requested(api):
    for text in ("MySQL is not opening on PC-23. How can I fix it?",
                 "Python is not installed on PC-12.",
                 "Are any other computers facing the same MySQL problem?"):
        g = ask(api, text)["guidance"]
        assert g["status"] is None and g["status_scope"] is None, text
    g = ask(api, "What is the current status of PC-23?")["guidance"]
    assert g["status_scope"] == "full" and g["status"]["observations"]
    assert not g["steps"]


def test_specific_and_combined_status_scopes(api):
    body = ask(api, "Is Python installed on PC-12?")
    g = body["guidance"]
    assert g["status_scope"] == "checks"
    assert g["requested_checks"] == ["python_installed"]
    assert all(r["check_name"] == "python_installed" for r in g["status"]["observations"])
    assert not g["status"]["open_issues"] and body["computer_status"] is None
    g = ask(api, "MySQL is not opening on PC-23. Tell me its current status and how to fix it.")["guidance"]
    assert g["status_scope"] == "full" and g["steps"] and g["current"] is not None


def test_application_only_history_remains_available(api):
    g = ask(api, "Find previous MySQL solutions")["guidance"]
    assert "Historical solutions" in g["request_types"]
    assert "Similar problems" not in g["request_types"]
    assert g["solutions"] and all(s["relevance"] == "Application match only" for s in g["solutions"])


def test_report_with_history_keeps_troubleshooting(api):
    g = ask(api, "MySQL is not opening on PC-23. Find previous solutions.")["guidance"]
    assert g["steps"] and "Historical solutions" in g["request_types"]
    assert g["status"] is None



def test_unsupported_software_check_does_not_expand_to_full_status(api):
    g = ask(api, "Is VS Code installed on PC-12?")["guidance"]
    assert g["status_scope"] == "checks"
    assert not g["requested_checks"] and not g["status"]["observations"]
    assert not g["status"]["open_issues"]


def test_requested_stale_check_keeps_result_and_freshness_separate(api, db_session):
    api("GET", "/api/health")
    pc = db_session.scalar(select(Computer).where(Computer.pc_code == "PC-12"))
    rows = db_session.scalars(select(Diagnostic).where(
        Diagnostic.computer_id == pc.id, Diagnostic.check_name == "python_installed")).all()
    for row in rows:
        row.checked_at = utc_now() - timedelta(days=3)
    if not rows:
        db_session.add(Diagnostic(computer_id=pc.id, check_name="python_installed", check_category="software",
            result="passed", data_source="sample", is_demo=True, checked_at=utc_now() - timedelta(days=3)))
    db_session.commit()
    g = ask(api, "Is Python installed on PC-12?")["guidance"]
    assert g["status"]["observations"][0]["freshness"] == "stale"
    assert g["status"]["observations"][0]["result"] in {"passed", "failed", "warning", "unknown", "unsupported"}
    assert g["status"]["connection"] is None
