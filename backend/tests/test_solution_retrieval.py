from datetime import timedelta

from sqlalchemy import func, select

from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair, User
from app.models.base import utc_now


def _computer(db, code):
    return db.scalar(select(Computer).where(Computer.pc_code == code, Computer.is_demo.is_(True)))


def _search(api, **payload):
    return api("POST", "/api/solutions/search", json={"limit": 5, **payload})


def test_search_normalizes_application_aliases_and_returns_pc23_pc03_match(api, db_session):
    pc23 = _computer(db_session, "PC-23")
    response = _search(api, query="PC-23 lo My SQL open avvatledu; previous solution?", application="My SQL", computer_id=pc23.id)
    assert response.status_code == 200
    body = response.json()
    assert body["total"] >= 1
    match = next(item for item in body["items"] if item["source_pc_code"] == "PC-03")
    assert match["source_location"] == "another_laboratory"
    assert match["match_category"] in {"strong_match", "related_issue"}
    assert "service" in match["match_explanation"].lower() or "symptom" in match["match_explanation"].lower()
    assert match["verification_details"] and match["associated_repair_id"]
    assert match["is_demo"] is True
    assert match["diagnostic_compatibility"]["status"] == "insufficient_evidence"
    assert any("unknown" in item for item in match["diagnostic_compatibility"]["missing_information"])


def test_same_computer_history_is_prioritized_when_issue_is_relevant(api, db_session):
    pc03 = _computer(db_session, "PC-03")
    response = _search(api, query="MySQL service unavailable connection failed", application="MySQL", computer_id=pc03.id)
    assert response.status_code == 200
    assert response.json()["items"][0]["source_location"] == "same_computer"
    assert response.json()["items"][0]["source_pc_code"] == "PC-03"


def test_application_alias_jupyter_notebook_and_java_jdk_normalize():
    from app.services.solution_retrieval import canonical_application

    assert canonical_application("My SQL") == "mysql"
    assert canonical_application("Jupyter Notebook") == "jupyter"
    assert canonical_application("JDK") == "java"
    assert canonical_application("NodeJS") == "node.js"
    assert canonical_application("sklearn") == "scikit-learn"


def test_unrelated_mysql_authentication_issue_is_not_given_service_recommendation(api, db_session):
    pc23 = _computer(db_session, "PC-23")
    response = _search(api, query="MySQL authentication failure login rejected", application="MySQL", computer_id=pc23.id)
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert "No sufficiently relevant" in response.json()["no_results_message"]


def test_search_result_limit_is_bounded_and_invalid_limit_rejected(api, db_session):
    pc23 = _computer(db_session, "PC-23")
    response = _search(api, query="MySQL service connection refused", application="MySQL", computer_id=pc23.id, limit=1)
    assert response.status_code == 200 and len(response.json()["items"]) <= 1
    invalid = api("POST", "/api/solutions/search", json={"query": "MySQL", "limit": 21})
    assert invalid.status_code == 422


def test_search_rejects_empty_queries_and_protected_identifiers(api):
    empty = api("POST", "/api/solutions/search", json={})
    assert empty.status_code == 422
    credential = api("POST", "/api/solutions/search", json={"query": "mysql password=secret"})
    assert credential.status_code == 422


def test_search_validates_demo_computer_lab_and_fault_context(api, db_session):
    pc23 = _computer(db_session, "PC-23")
    wrong_lab = db_session.scalar(select(Laboratory).where(Laboratory.lab_code == "DEMO-DBMS-LAB"))
    response = _search(api, query="MySQL connection failed", computer_id=pc23.id, laboratory_id=wrong_lab.id)
    assert response.status_code == 400
    real_lab = Laboratory(lab_code="REAL-LAB", name="Real lab", location="Private", is_demo=False)
    db_session.add(real_lab)
    db_session.flush()
    real_computer = Computer(lab_id=real_lab.id, pc_code="REAL-PC", is_demo=False)
    db_session.add(real_computer)
    db_session.commit()
    hidden = _search(api, query="MySQL connection failed", computer_id=real_computer.id)
    assert hidden.status_code == 404


def test_diagnostic_compatibility_supporting_conflicting_unknown_and_stale(api, db_session):
    pc23 = _computer(db_session, "PC-23")
    common = {"computer_id": pc23.id, "check_name": "mysql_service_running", "check_category": "database", "data_source": "sample", "is_demo": True}
    db_session.add(Diagnostic(**common, result="failed", details="Illustrative failed service check.", checked_at=utc_now(), received_at=utc_now()))
    db_session.commit()
    supporting = _search(api, query="MySQL service stopped", application="MySQL", computer_id=pc23.id).json()["items"]
    pc03_match = next(item for item in supporting if item["source_pc_code"] == "PC-03")
    assert pc03_match["diagnostic_compatibility"]["status"] == "supporting_evidence"

    db_session.add(Diagnostic(**common, result="passed", details="Illustrative passing service check.", checked_at=utc_now() + timedelta(minutes=1), received_at=utc_now() + timedelta(minutes=1)))
    db_session.commit()
    conflicting = _search(api, query="MySQL service stopped", application="MySQL", computer_id=pc23.id).json()["items"]
    pc03_match = next(item for item in conflicting if item["source_pc_code"] == "PC-03")
    assert pc03_match["diagnostic_compatibility"]["status"] == "conflicting_evidence"

    # A separate demo computer with only stale/unsupported evidence remains insufficient.
    pc = Computer(lab_id=pc23.lab_id, pc_code="PC-STALE", is_demo=True)
    db_session.add(pc)
    db_session.flush()
    db_session.add(Diagnostic(computer_id=pc.id, check_name="mysql_service_running", check_category="database", result="passed", data_source="sample", is_demo=True, checked_at=utc_now() - timedelta(days=3), received_at=utc_now() - timedelta(days=3)))
    db_session.commit()
    stale = _search(api, query="MySQL service stopped", application="MySQL", computer_id=pc.id).json()["items"]
    pc03_match = next(item for item in stale if item["source_pc_code"] == "PC-03")
    assert pc03_match["diagnostic_compatibility"]["status"] == "insufficient_evidence"
    assert any("stale" in item for item in pc03_match["diagnostic_compatibility"]["missing_information"])


def test_search_excludes_inactive_knowledge(api, db_session):
    entry = db_session.scalar(select(KnowledgeBaseEntry).where(KnowledgeBaseEntry.is_demo.is_(True)))
    entry.is_active = False
    db_session.commit()
    response = _search(api, query=entry.problem_title, application=entry.application)
    assert all(item["id"] != entry.id for item in response.json()["items"])


def test_search_is_read_only_and_newly_verified_repair_is_immediately_searchable(api, db_session):
    pc23 = _computer(db_session, "PC-23")
    fault = db_session.scalar(select(Fault).where(Fault.computer_id == pc23.id, Fault.status == "open"))
    assistant = db_session.scalar(select(User).where(User.is_demo.is_(True), User.role == "lab_assistant"))
    before_faults = db_session.scalar(select(func.count()).select_from(Fault))
    before_repairs = db_session.scalar(select(func.count()).select_from(Repair))
    response = _search(api, query="MySQL service stopped", application="MySQL", computer_id=pc23.id)
    assert response.status_code == 200
    assert db_session.scalar(select(func.count()).select_from(Fault)) == before_faults
    assert db_session.scalar(select(func.count()).select_from(Repair)) == before_repairs

    repair_response = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "Restarted MySQL service for the isolated retrieval test."}, headers={"X-Demo-Actor-Id": str(assistant.id)})
    assert repair_response.status_code == 201
    repair_id = repair_response.json()["id"]
    verified = api("POST", f"/api/repairs/{repair_id}/verify", json={"outcome": "verified", "verification_details": "Opened a test connection and ran SELECT 1 successfully.", "confirmed": True}, headers={"X-Demo-Actor-Id": str(assistant.id)})
    assert verified.status_code == 200
    search = _search(api, query="MySQL service stopped", application="MySQL", computer_id=pc23.id)
    assert any(item["associated_repair_id"] == repair_id for item in search.json()["items"])


def test_voice_find_solution_uses_ranked_retrieval_and_distinguishes_recurring_faults(api, db_session):
    response = api("POST", "/api/voice/interpret", json={"text": "PC-23 lo MySQL open avvatledu. Previous solution emaina undha?", "input_method": "manual"})
    assert response.status_code == 200
    body = response.json()
    assert "FIND_SOLUTION" in body["intents"] and "REPORT_FAULT" in body["intents"]
    pc03 = next(item for item in body["knowledge_matches"] if item["source_pc_code"] == "PC-03")
    assert pc03["match_explanation"] and pc03["source_location"] == "another_laboratory"
    assert body["computer"]["pc_code"] == "PC-23"
    assert any(fault["pc_code"] == "PC-03" for fault in body["possible_recurring"])
    assert body["possible_duplicates"]


def test_demo_mode_false_disables_solution_search(api, monkeypatch):
    from app.config import Settings
    from app.routes import dependencies

    monkeypatch.setattr(dependencies, "get_settings", lambda: Settings(_env_file=None, demo_mode=False, app_env="test"))
    response = _search(api, query="MySQL service stopped", application="MySQL")
    assert response.status_code == 403
