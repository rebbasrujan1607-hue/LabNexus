from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.models import Computer, Diagnostic, Fault, KnowledgeBaseEntry, Laboratory, Repair, User
from app.models.base import utc_now


def demo_actor(db_session, role):
    return db_session.scalar(select(User).where(User.is_demo.is_(True), User.role == role, User.is_active.is_(True))).id


def demo_computer(db_session, code):
    return db_session.scalar(select(Computer).where(Computer.is_demo.is_(True), Computer.pc_code == code))


def demo_fault(db_session, pc_code):
    return db_session.scalar(
        select(Fault).join(Computer).where(Fault.is_demo.is_(True), Computer.is_demo.is_(True), Computer.pc_code == pc_code)
    )


def test_users_api_is_demo_scoped_and_supports_role_filter(api):
    response = api("GET", "/api/users?role=faculty")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert all(item["role"] == "faculty" and item["is_demo"] for item in body["items"])
    assert "email" not in body["items"][0]


def test_dashboard_returns_database_aggregates_and_demo_indicator(api):
    response = api("GET", "/api/dashboard")
    assert response.status_code == 200
    body = response.json()
    assert body["total_laboratories"] == 3
    assert body["total_computers"] == 60
    assert body["open_faults"] == 5
    assert body["verified_repairs"] == 8
    assert body["knowledge_base_entries"] == 8
    assert body["is_demo"] is True and body["data_scope"] == "demo"


def test_dashboard_lab_filter_and_statistics_change_after_new_fault(api, db_session):
    dbms_lab = db_session.scalar(select(Laboratory).where(Laboratory.lab_code == "DEMO-DBMS-LAB"))
    before = api("GET", f"/api/dashboard?lab_id={dbms_lab.id}").json()
    assert before["total_laboratories"] == 1 and before["total_computers"] == 20

    assistant_id = demo_actor(db_session, "lab_assistant")
    computer = demo_computer(db_session, "PC-06")
    db_session.add(
        Fault(
            computer_id=computer.id,
            reported_by_id=assistant_id,
            title="Dashboard update test",
            description="A test fault record.",
            reported_symptoms="Only test-reported symptoms.",
            input_method="manual",
            is_demo=True,
        )
    )
    db_session.commit()
    after = api("GET", f"/api/dashboard?lab_id={dbms_lab.id}").json()
    assert after["open_faults"] == before["open_faults"] + 1


def test_laboratory_list_and_detail_have_database_derived_computer_counts(api, db_session):
    response = api("GET", "/api/labs?search=DBMS&limit=1")
    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 1 and body["items"][0]["computer_count"] == 20
    lab = db_session.scalar(select(Laboratory).where(Laboratory.lab_code == "DEMO-DBMS-LAB"))
    detail = api("GET", f"/api/labs/{lab.id}")
    assert detail.status_code == 200
    assert detail.json()["computer_status_counts"]["offline"] > 0


def test_lab_not_found_uses_standard_error_envelope(api):
    response = api("GET", "/api/labs/999999")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "laboratory_not_found"


def test_computer_list_filters_and_details_include_unknown_diagnostics(api, db_session):
    computer = demo_computer(db_session, "PC-23")
    listing = api("GET", f"/api/computers?lab_id={computer.lab_id}&status=attention&search=PC-23")
    assert listing.status_code == 200 and listing.json()["total"] == 1
    detail = api("GET", f"/api/computers/{computer.id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["pc_code"] == "PC-23" and body["lab"]["name"] == "Programming Laboratory"
    mysql = next(item for item in body["diagnostic_summaries"] if item["check_name"] == "mysql_service_running")
    assert mysql["result"] == "unknown"


def test_computer_history_includes_faults_repairs_and_provenance(api, db_session):
    computer = demo_computer(db_session, "PC-03")
    response = api("GET", f"/api/computers/{computer.id}/history")
    assert response.status_code == 200
    body = response.json()
    fault = body["items"][0]
    assert fault["status"] == "resolved"
    assert fault["repairs"][0]["verification_status"] == "verified"
    assert fault["repairs"][0]["knowledge_entry_id"] is not None


def test_computer_diagnostics_latest_and_history_modes(api, db_session):
    computer = demo_computer(db_session, "PC-03")
    db_session.add(
        Diagnostic(
            computer_id=computer.id,
            check_name="mysql_service_running",
            check_category="database",
            result="unknown",
            details="Newer sample has not been checked.",
            data_source="sample",
            is_demo=True,
            checked_at=utc_now() + timedelta(minutes=1),
        )
    )
    db_session.commit()
    latest = api("GET", f"/api/computers/{computer.id}/diagnostics?check_name=mysql_service_running&result=passed&latest_only=true")
    assert latest.status_code == 200 and latest.json()["total"] == 0
    history = api("GET", f"/api/computers/{computer.id}/diagnostics?check_name=mysql_service_running&result=passed&latest_only=false")
    assert history.status_code == 200 and history.json()["total"] == 1


def test_fault_list_filters_and_nonexistent_fault(api):
    response = api("GET", "/api/faults?application=MySQL&status=open&limit=2")
    assert response.status_code == 200
    assert response.json()["total"] >= 1
    assert all(item["status"] == "open" for item in response.json()["items"])
    missing = api("GET", "/api/faults/999999")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "fault_not_found"


def test_fault_creation_requires_actor_and_starts_open(api, db_session):
    computer = demo_computer(db_session, "PC-23")
    payload = {
        "computer_id": computer.id,
        "application": "MySQL",
        "title": "New reported issue",
        "description": "A test user reports that the client closes.",
        "reported_symptoms": "Client closes after launch; service state is not confirmed.",
        "severity": "unknown",
        "input_method": "manual",
    }
    response = api("POST", "/api/faults", json=payload, headers={"X-Demo-Actor-Id": str(demo_actor(db_session, "faculty"))})
    assert response.status_code == 201
    assert response.json()["status"] == "open"
    assert response.json()["reported_symptoms"].endswith("not confirmed.")
    assert response.json()["is_demo"] is True


def test_fault_creation_rejects_invalid_computer_and_protected_fields(api, db_session):
    actor = str(demo_actor(db_session, "faculty"))
    payload = {
        "computer_id": 987654,
        "title": "Missing computer",
        "description": "Test.",
        "reported_symptoms": "Only reported symptoms.",
        "reported_by_id": 1,
        "status": "resolved",
        "is_demo": False,
    }
    invalid_fields = api("POST", "/api/faults", json=payload, headers={"X-Demo-Actor-Id": actor})
    assert invalid_fields.status_code == 422 and invalid_fields.json()["error"]["code"] == "validation_error"
    payload = {"computer_id": 987654, "title": "Missing computer", "description": "Test.", "reported_symptoms": "Reported symptoms."}
    missing_pc = api("POST", "/api/faults", json=payload, headers={"X-Demo-Actor-Id": actor})
    assert missing_pc.status_code == 404


def test_mutation_text_rejects_inline_credentials(api, db_session):
    computer = demo_computer(db_session, "PC-23")
    actor = str(demo_actor(db_session, "faculty"))
    response = api(
        "POST",
        "/api/faults",
        json={
            "computer_id": computer.id,
            "title": "Credential rejection check",
            "description": "The operator wrote password=hunter2 in the report.",
            "reported_symptoms": "The application closes unexpectedly.",
        },
        headers={"X-Demo-Actor-Id": actor},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_fault_status_transition_cannot_directly_resolve(api, db_session):
    fault = demo_fault(db_session, "PC-23")
    actor = str(demo_actor(db_session, "lab_assistant"))
    direct = api("PATCH", f"/api/faults/{fault.id}/status", json={"status": "resolved"}, headers={"X-Demo-Actor-Id": actor})
    assert direct.status_code == 409
    transition = api("PATCH", f"/api/faults/{fault.id}/status", json={"status": "in_progress"}, headers={"X-Demo-Actor-Id": actor})
    assert transition.status_code == 200 and transition.json()["status"] == "in_progress"
    invalid = api("PATCH", f"/api/faults/{fault.id}/status", json={"status": "open"}, headers={"X-Demo-Actor-Id": actor})
    assert invalid.status_code == 409


def test_fault_mutation_rejects_invalid_or_inactive_demo_actor(api, db_session):
    computer = demo_computer(db_session, "PC-23")
    payload = {"computer_id": computer.id, "title": "Actor check", "description": "x", "reported_symptoms": "x"}
    invalid = api("POST", "/api/faults", json=payload, headers={"X-Demo-Actor-Id": "99999"})
    assert invalid.status_code == 403 and invalid.json()["error"]["code"] == "invalid_demo_actor"
    inactive = db_session.scalar(select(User).where(User.is_demo.is_(True), User.role == "faculty"))
    inactive.is_active = False
    db_session.commit()
    response = api("POST", "/api/faults", json=payload, headers={"X-Demo-Actor-Id": str(inactive.id)})
    assert response.status_code == 403


def test_repair_creation_is_unverified_and_does_not_resolve_fault(api, db_session):
    fault = demo_fault(db_session, "PC-23")
    actor = str(demo_actor(db_session, "lab_assistant"))
    response = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "Restarted the service for evaluation."}, headers={"X-Demo-Actor-Id": actor})
    assert response.status_code == 201
    repair = response.json()
    assert repair["verification_status"] == "unverified" and repair["is_demo"] is True
    assert api("GET", f"/api/faults/{fault.id}").json()["status"] == "open"
    assert repair["knowledge_entry_id"] is None


def test_failed_repair_verification_keeps_fault_open_and_adds_no_knowledge(api, db_session):
    fault = demo_fault(db_session, "PC-23")
    actor = str(demo_actor(db_session, "lab_assistant"))
    repair = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "Attempted a service restart."}, headers={"X-Demo-Actor-Id": actor}).json()
    verify = api("POST", f"/api/repairs/{repair['id']}/verify", json={"outcome": "failed", "verification_details": "Connection test still failed.", "confirmed": True}, headers={"X-Demo-Actor-Id": actor})
    assert verify.status_code == 200 and verify.json()["verification_status"] == "failed"
    assert api("GET", f"/api/faults/{fault.id}").json()["status"] == "open"
    assert api("GET", "/api/knowledge-base?search=Attempted%20a%20service%20restart").json()["total"] == 0


def test_successful_verification_resolves_fault_and_creates_provenance_knowledge(api, db_session):
    before_dashboard = api("GET", "/api/dashboard").json()
    lab_page = api("GET", "/api/labs?search=Programming%20Laboratory").json()
    lab = lab_page["items"][0]
    computer_page = api("GET", f"/api/computers?lab_id={lab['id']}&search=PC-23").json()
    computer = computer_page["items"][0]
    fault_page = api("GET", f"/api/faults?lab_id={lab['id']}&computer_id={computer['id']}&status=open").json()
    assert fault_page["total"] == 1
    fault = fault_page["items"][0]
    assert fault["title"] == "MySQL client does not open"

    prior_knowledge = api("GET", "/api/knowledge-base?search=MySQL%20service%20unavailable").json()
    assert prior_knowledge["total"] == 1
    assert prior_knowledge["items"][0]["source_pc_code"] == "PC-03"
    assert prior_knowledge["items"][0]["verification_details"]

    actor = str(demo_actor(db_session, "lab_assistant"))
    repair = api("POST", "/api/repairs", json={"fault_id": fault["id"], "repair_description": "Restarted MySQL and tested a connection."}, headers={"X-Demo-Actor-Id": actor}).json()
    verified = api("POST", f"/api/repairs/{repair['id']}/verify", json={"outcome": "verified", "verification_details": "Opened a database connection and ran SELECT 1 successfully.", "confirmed": True}, headers={"X-Demo-Actor-Id": actor})
    assert verified.status_code == 200
    assert verified.json()["verification_status"] == "verified"
    assert verified.json()["verified_by_id"] == int(actor)
    assert verified.json()["verified_at"] is not None and verified.json()["knowledge_entry_id"] is not None
    resolved = api("GET", f"/api/faults/{fault['id']}").json()
    assert resolved["status"] == "resolved" and resolved["resolved_at"] is not None
    knowledge = api("GET", f"/api/knowledge-base/{verified.json()['knowledge_entry_id']}")
    assert knowledge.status_code == 200
    assert knowledge.json()["source_pc_code"] == "PC-23"
    assert knowledge.json()["associated_fault_id"] == fault["id"]
    assert knowledge.json()["is_demo"] is True
    after_dashboard = api("GET", "/api/dashboard").json()
    assert after_dashboard["open_faults"] == before_dashboard["open_faults"] - 1
    assert after_dashboard["resolved_faults"] == before_dashboard["resolved_faults"] + 1
    assert after_dashboard["verified_repairs"] == before_dashboard["verified_repairs"] + 1
    assert after_dashboard["knowledge_base_entries"] == before_dashboard["knowledge_base_entries"] + 1


def test_repair_verification_rejects_missing_evidence_and_unpermitted_role(api, db_session):
    fault = demo_fault(db_session, "PC-23")
    assistant = str(demo_actor(db_session, "lab_assistant"))
    repair = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "Repair attempt."}, headers={"X-Demo-Actor-Id": assistant}).json()
    missing = api("POST", f"/api/repairs/{repair['id']}/verify", json={"outcome": "verified", "verification_details": " ", "confirmed": True}, headers={"X-Demo-Actor-Id": assistant})
    assert missing.status_code == 422
    faculty = str(demo_actor(db_session, "faculty"))
    denied = api("POST", f"/api/repairs/{repair['id']}/verify", json={"outcome": "verified", "verification_details": "Test passed.", "confirmed": True}, headers={"X-Demo-Actor-Id": faculty})
    assert denied.status_code == 403


def test_repeated_verification_is_conflict_and_does_not_duplicate_knowledge(api, db_session):
    fault = demo_fault(db_session, "PC-23")
    actor = str(demo_actor(db_session, "lab_assistant"))
    repair = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "Verified repair."}, headers={"X-Demo-Actor-Id": actor}).json()
    payload = {"outcome": "verified", "verification_details": "A test query passed.", "confirmed": True}
    first = api("POST", f"/api/repairs/{repair['id']}/verify", json=payload, headers={"X-Demo-Actor-Id": actor})
    second = api("POST", f"/api/repairs/{repair['id']}/verify", json=payload, headers={"X-Demo-Actor-Id": actor})
    assert first.status_code == 200
    assert second.status_code == 409 and second.json()["error"]["code"] == "repair_already_finalized"
    assert db_session.scalar(select(func.count()).select_from(KnowledgeBaseEntry).where(KnowledgeBaseEntry.repair_id == repair["id"])) == 1


def test_demo_mode_false_disables_demo_reads_and_mutations(api, monkeypatch):
    from app.routes import dependencies
    from app.config import Settings

    monkeypatch.setattr(dependencies, "get_settings", lambda: Settings(_env_file=None, demo_mode=False, app_env="test"))
    reads = api("GET", "/api/dashboard")
    writes = api("POST", "/api/faults", json={}, headers={"X-Demo-Actor-Id": "1"})
    assert reads.status_code == 403 and writes.status_code == 403


def test_demo_mutations_reject_nonlocal_host_even_with_demo_actor(api, db_session):
    computer = demo_computer(db_session, "PC-23")
    response = api(
        "POST",
        "/api/faults",
        json={"computer_id": computer.id, "title": "Remote mutation attempt", "description": "x", "reported_symptoms": "x"},
        headers={"X-Demo-Actor-Id": str(demo_actor(db_session, "faculty")), "Host": "public.example"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_mutations_local_only"


def test_production_mode_disables_demo_mutations(api, monkeypatch, db_session):
    from app.routes import dependencies
    from app.config import Settings

    monkeypatch.setattr(dependencies, "get_settings", lambda: Settings(_env_file=None, demo_mode=True, app_env="production"))
    computer = demo_computer(db_session, "PC-23")
    response = api("POST", "/api/faults", json={"computer_id": computer.id, "title": "No production demo write", "description": "x", "reported_symptoms": "x"}, headers={"X-Demo-Actor-Id": str(demo_actor(db_session, "faculty"))})
    assert response.status_code == 403 and response.json()["error"]["code"] == "demo_mutations_disabled"


def test_demo_endpoints_do_not_expose_real_records(api, db_session):
    real_user = User(name="Private Institutional User", email="private@example.invalid", role="faculty", is_demo=False)
    real_lab = Laboratory(lab_code="REAL-LAB", name="Private Lab", location="Private location", is_demo=False)
    db_session.add_all([real_user, real_lab])
    db_session.flush()
    real_pc = Computer(lab_id=real_lab.id, pc_code="PC-SECRET", status="unchecked", is_demo=False)
    db_session.add(real_pc)
    db_session.commit()
    users = api("GET", "/api/users").json()
    computers = api("GET", "/api/computers?search=PC-SECRET").json()
    detail = api("GET", f"/api/computers/{real_pc.id}")
    assert all(item["name"] != real_user.name for item in users["items"])
    assert computers["total"] == 0 and detail.status_code == 404


def test_diagnostic_list_and_exam_profile_apis(api):
    diagnostics = api("GET", "/api/diagnostics?data_source=sample&result=unknown&limit=3")
    assert diagnostics.status_code == 200 and diagnostics.json()["total"] > 0
    assert all(item["is_demo"] and item["data_source"] == "sample" for item in diagnostics.json()["items"])
    profiles = api("GET", "/api/exam-profiles")
    assert profiles.status_code == 200 and profiles.json()["total"] == 5
    dbms = next(item for item in profiles.json()["items"] if item["subject"] == "DBMS")
    assert all(check["expected_result"] == "passed" for check in dbms["required_checks"])


def test_knowledge_api_filters_and_returns_verified_source(api):
    response = api("GET", "/api/knowledge-base?application=MySQL&search=MySQL%20service%20unavailable&limit=5")
    assert response.status_code == 200 and response.json()["total"] >= 1
    entry = response.json()["items"][0]
    assert entry["is_demo"] is True
    assert entry["source_pc_code"] == "PC-03"
    assert entry["verification_details"] and entry["verified_by"]["role"] == "lab_assistant"


def test_repair_list_filter_and_input_schema_forbids_server_fields(api, db_session):
    assistant = str(demo_actor(db_session, "lab_assistant"))
    fault = demo_fault(db_session, "PC-23")
    invalid = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "x", "verification_status": "verified", "is_demo": False}, headers={"X-Demo-Actor-Id": assistant})
    assert invalid.status_code == 422
    repairs = api("GET", "/api/repairs?verification_status=verified&limit=2")
    assert repairs.status_code == 200 and repairs.json()["total"] == 8


def test_repair_transaction_rolls_back_on_knowledge_creation_failure(api, db_session, monkeypatch):
    import app.services.repairs as repair_service

    fault = demo_fault(db_session, "PC-23")
    actor = str(demo_actor(db_session, "lab_assistant"))
    repair = api("POST", "/api/repairs", json={"fault_id": fault.id, "repair_description": "Repair for rollback test."}, headers={"X-Demo-Actor-Id": actor}).json()

    def fail_knowledge(*_args, **_kwargs):
        raise RuntimeError("simulated internal persistence failure")

    monkeypatch.setattr(repair_service, "create_knowledge_entry", fail_knowledge)
    response = api("POST", f"/api/repairs/{repair['id']}/verify", json={"outcome": "verified", "verification_details": "A test query passed.", "confirmed": True}, headers={"X-Demo-Actor-Id": actor})
    assert response.status_code == 500
    db_session.expire_all()
    persisted_repair = db_session.get(Repair, repair["id"])
    persisted_fault = db_session.get(Fault, fault.id)
    assert persisted_repair.verification_status == "unverified"
    assert persisted_fault.status == "open" and persisted_fault.resolved_at is None
    assert db_session.scalar(select(KnowledgeBaseEntry).where(KnowledgeBaseEntry.repair_id == repair["id"])) is None


def test_invalid_pagination_and_unexpected_fields_use_safe_error_schema(api):
    invalid_page = api("GET", "/api/computers?limit=1000")
    assert invalid_page.status_code == 422
    assert invalid_page.json()["error"]["code"] == "validation_error"
    assert "input" not in str(invalid_page.json())
