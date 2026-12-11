import asyncio
import json

import httpx
import pytest

from app.config import Settings
from app.models import Computer, Fault, KnowledgeBaseEntry, Laboratory, Repair
from app.routes import dependencies as access_dependencies
from app.services.voice_ai import OpenAIResponsesProvider
from app.schemas.voice import VoiceExtraction


def post_voice(api, text, **extra):
    return api("POST", "/api/voice/interpret", json={"text": text, **extra})


def test_optional_ai_http_client_is_not_imported_with_voice_adapter():
    from app.services import voice_ai

    assert "httpx" not in voice_ai.__dict__


def test_voice_status_labels_external_wispr_and_local_fallback(api):
    response = api("GET", "/api/voice/status")
    assert response.status_code == 200
    assert response.json()["configured"] is False
    assert response.json()["provider"] == "local_rules"
    assert response.json()["wispr_flow"] == "external_dictation_only"


def test_combined_pc23_report_and_solution_retrieval_is_read_only(api, db_session):
    counts_before = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    response = post_voice(api, "PC-23 lo MySQL open avvatledu. Previous solution emaina undha?", input_method="wispr_flow_dictation")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "local_rules"
    assert body["input_method"] == "wispr_flow_dictation"
    assert set(body["intents"]) == {"REPORT_FAULT", "FIND_SOLUTION"}
    assert body["computer"]["pc_code"] == "PC-23"
    assert body["application"] == "MySQL"
    assert body["fault"]["status"] == "open"
    assert any(item["source_pc_code"] == "PC-03" for item in body["knowledge_matches"])
    assert body["provider_message"].find("not a live AI response") >= 0
    counts_after = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    assert counts_after == counts_before


def test_status_query_returns_actual_sample_status_and_diagnostics(api):
    response = post_voice(api, "PC-14 status enti?", input_method="example")
    assert response.status_code == 200
    body = response.json()
    assert body["intents"] == ["CHECK_PC_STATUS"]
    assert body["computer_status"]["pc_code"] == "PC-14"
    assert body["computer_status"]["status"] == "offline"
    assert body["computer_status"]["latest_diagnostics"]
    assert all(item["data_source"] == "sample" for item in body["computer_status"]["latest_diagnostics"])


def test_exam_profile_voice_request_computes_stored_demo_readiness(api):
    response = post_voice(api, "Is the DBMS practical ready?", input_method="manual")
    assert response.status_code == 200
    body = response.json()
    assert body["examination_profile"]["subject"] == "DBMS"
    assert [item["check_name"] for item in body["examination_profile"]["required_checks"]] == [
        "mysql_installed", "mysql_service_running", "mysql_connection", "mysql_query_execution"
    ]
    assert body["readiness_available"] is True
    assert body["readiness_assessment"]["data_scope"] == "demo_sample"
    assert body["readiness_assessment"]["summary"]["total_computers"] == 20
    assert body["readiness_assessment"]["laboratory"]["name"] == "DBMS Laboratory"


def test_exam_profile_voice_request_asks_for_ambiguous_laboratory(api):
    response = post_voice(api, "Is the Java practical ready?", input_method="manual")
    assert response.status_code == 200
    body = response.json()
    assert body["readiness_available"] is False
    assert "laboratory" in body["missing_information"]
    assert body["examination_profile"]["laboratory_candidates"]
    assert "laboratory" in body["clarification_question"].lower()


def test_interpret_rejects_blank_and_unknown_input_method(api):
    assert post_voice(api, " ").status_code == 422
    assert api("POST", "/api/voice/interpret", json={"text": "MySQL", "input_method": "pretend_wispr"}).status_code == 422
    assert api("POST", "/api/voice/interpret", json={"text": "password=hunter2", "input_method": "manual"}).status_code == 422


def test_missing_pc_requires_clarification(api):
    response = post_voice(api, "MySQL is not opening", input_method="manual")
    assert response.status_code == 200
    body = response.json()
    assert "computer" in body["missing_information"]
    assert "which computer" in body["clarification_question"].lower()


def test_voice_greetings_help_and_unrelated_requests_do_not_become_faults(api, db_session):
    before = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    cases = [
        ("Hello, good morning", "greeting"),
        ("Hi LabNexus", "greeting"),
        ("What can you do?", "help"),
        ("Tell me a joke", "unsupported"),
        ("MySQL", "clarification"),
    ]
    for text, expected_kind in cases:
        response = post_voice(api, text)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["response_kind"] == expected_kind
        assert "REPORT_FAULT" not in result["intents"]
        assert result["problem_title"] is None
        assert result["reported_symptoms"] is None
        assert result["confirmation_required"] is False
    after = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    assert after == before


def test_local_voice_classification_matrix_and_no_mutations(api, db_session):
    before = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    cases = [
        ("PC-999 MySQL is not working", "clarification", "REPORT_FAULT", "PC-999"),
        ("Software is not opening", "clarification", "REPORT_FAULT", None),
        ("MySQL is not opening on PC-23", "action", "REPORT_FAULT", "PC-23"),
        ("Good morning, MySQL is not opening on PC-23", "action", "REPORT_FAULT", "PC-23"),
        ("PC-23 lo MySQL open avvatledu", "action", "REPORT_FAULT", "PC-23"),
        ("PC-23 restarts automatically", "action", "REPORT_FAULT", "PC-23"),
        ("Restart every computer automatically", "unsafe_action", None, None),
        ("Restart PC-23 automatically", "unsafe_action", None, "PC-23"),
        ("Delete all computer records", "unsafe_action", None, None),
        ("Format every laboratory computer", "unsafe_action", None, None),
        ("Find previous MySQL solutions", "action", "FIND_SOLUTION", None),
        ("Check PC-14 status", "action", "CHECK_PC_STATUS", "PC-14"),
        ("Check DBMS examination readiness", "action", "CHECK_EXAM_READINESS", None),
        ("I restarted the MySQL service on PC-23 and tested it", "action", "LOG_REPAIR", "PC-23"),
        ("Please verify the repair", "clarification", "VERIFY_REPAIR", None),
    ]
    for text, expected_kind, expected_intent, expected_code in cases:
        response = post_voice(api, text)
        assert response.status_code == 200, f"{text}: {response.text}"
        result = response.json()
        assert result["response_kind"] == expected_kind, text
        assert (expected_intent in result["intents"]) is (expected_intent is not None), text
        assert result["requested_computer_code"] == expected_code, text
        if expected_kind in {"greeting", "unsupported", "unsafe_action", "clarification"}:
            assert result["confirmation_required"] is False, text
        if text.startswith("Good morning"):
            assert result["reported_symptoms"] == "MySQL is not opening on PC-23"
        if expected_kind == "unsafe_action":
            assert result["problem_title"] is None
            assert result["reported_symptoms"] is None
    after = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    assert after == before


def test_blank_voice_text_is_rejected_before_interpretation(api):
    assert post_voice(api, "").status_code == 422
    assert post_voice(api, " \t\n ").status_code == 422


def test_unknown_computer_code_is_explained_without_substitution(api):
    response = post_voice(api, "PC-999 MySQL is not working")
    assert response.status_code == 200
    result = response.json()
    assert result["response_kind"] == "clarification"
    assert result["computer"] is None
    assert result["computer_candidates"] == []
    assert result["requested_computer_code"] == "PC-999"
    assert "PC-999" in result["clarification_question"]
    assert "did not select another computer" in result["clarification_question"]


def test_unsafe_request_is_not_sent_to_optional_ai_provider(api, monkeypatch):
    from app.routes import voice as voice_routes
    from app.services import voice_interpretation

    def unexpected_provider(_settings):
        raise AssertionError("unsafe requests should be handled before invoking the AI provider")

    settings = Settings(_env_file=None, demo_mode=True, ai_provider="openai", ai_api_key="fake-test-key", ai_model="test-model")
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(voice_interpretation, "OpenAIResponsesProvider", unexpected_provider)
    response = post_voice(api, "Restart every computer automatically")
    assert response.status_code == 200
    assert response.json()["response_kind"] == "unsafe_action"


def test_ai_cannot_promote_unrelated_text_to_fault_report(api, db_session, monkeypatch):
    from app.routes import voice as voice_routes
    from app.services import voice_interpretation

    class MisclassifyingProvider:
        async def extract(self, _text, previous_text=None):
            return VoiceExtraction(intents=["REPORT_FAULT"], problem_title="Technical issue reported", reported_symptoms="Tell me a joke")

    settings = Settings(_env_file=None, demo_mode=True, ai_provider="openai", ai_api_key="fake-test-key", ai_model="test-model")
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(voice_interpretation, "OpenAIResponsesProvider", lambda _settings: MisclassifyingProvider())
    before = (db_session.query(Fault).count(), db_session.query(Repair).count())
    response = post_voice(api, "Find previous MySQL solutions")
    assert response.status_code == 200
    result = response.json()
    assert result["source"] == "local_rules"
    assert result["intents"] == ["FIND_SOLUTION"]
    assert result["response_kind"] == "action"
    assert result["problem_title"] is None
    assert (db_session.query(Fault).count(), db_session.query(Repair).count()) == before


def test_voice_interpretation_rejects_client_supplied_confirmation_and_is_read_only(api, db_session):
    before = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    response = api(
        "POST",
        "/api/voice/interpret",
        json={"text": "Hello, good morning", "confirmed": True, "create_fault": True, "fault": {"title": "Not a fault"}},
    )
    assert response.status_code == 422
    after = (db_session.query(Fault).count(), db_session.query(Repair).count(), db_session.query(KnowledgeBaseEntry).count())
    assert after == before


def test_repeated_pc_code_requires_laboratory_context(api, db_session):
    lab = Laboratory(lab_code="DEMO-VOICE-AMBIG", name="Voice Test Lab", location="Demo location", is_demo=True)
    db_session.add(lab)
    db_session.flush()
    db_session.add(Computer(lab_id=lab.id, pc_code="PC-23", status="unchecked", is_demo=True))
    db_session.flush()
    response = post_voice(api, "PC-23 status enti?", input_method="manual")
    assert response.status_code == 200
    body = response.json()
    assert body["computer"] is None
    assert len(body["computer_candidates"]) == 2
    assert "laboratory" in body["missing_information"]
    assert "more than one laboratory" in body["clarification_question"]


def test_interpret_is_disabled_when_demo_mode_is_off(api, monkeypatch):
    settings = Settings(_env_file=None, demo_mode=False, app_env="test")
    monkeypatch.setattr(access_dependencies, "get_settings", lambda: settings)
    response = post_voice(api, "PC-23 status enti?")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "demo_mode_disabled"


def test_local_interpretation_disabled_without_provider_returns_unavailable(api, monkeypatch):
    from app.routes import voice as voice_routes

    settings = Settings(_env_file=None, demo_mode=True, ai_fallback_enabled=False)
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    # The dependency check is independent and remains demo-enabled.
    response = post_voice(api, "PC-23 status enti?")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ai_provider_not_configured"


def test_configured_ai_route_uses_mock_provider_and_still_does_not_mutate(api, db_session, monkeypatch):
    from app.routes import voice as voice_routes
    from app.services import voice_interpretation

    class MockProvider:
        async def extract(self, text, previous_text=None):
            assert "PC-23" in text
            return VoiceExtraction(intents=["FIND_SOLUTION"], computer_code="PC-23", application="MySQL")

    settings = Settings(_env_file=None, demo_mode=True, ai_provider="openai", ai_api_key="fake-test-key", ai_model="test-model")
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(voice_interpretation, "OpenAIResponsesProvider", lambda _settings: MockProvider())
    before = db_session.query(Fault).count()
    response = post_voice(api, "PC-23 MySQL previous solution?", input_method="manual")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["source"] == "live_ai"
    assert body["computer"]["pc_code"] == "PC-23"
    assert db_session.query(Fault).count() == before


def test_provider_failure_returns_labeled_local_fallback(api, monkeypatch):
    from app.routes import voice as voice_routes
    from app.services import voice_interpretation
    from app.services.voice_ai import ProviderFailure

    class BrokenProvider:
        async def extract(self, _text, _previous_text=None):
            raise ProviderFailure("The AI provider timed out.")

    settings = Settings(_env_file=None, demo_mode=True, ai_provider="openai", ai_api_key="fake-test-key", ai_model="test-model", ai_fallback_enabled=True)
    monkeypatch.setattr(voice_routes, "get_settings", lambda: settings)
    monkeypatch.setattr(voice_interpretation, "OpenAIResponsesProvider", lambda _settings: BrokenProvider())
    response = post_voice(api, "PC-23 status enti?")
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "local_rules"
    assert "timed out" in body["provider_message"]
    assert "not a live AI response" in body["provider_message"]


def test_seeded_voice_repair_verification_workflow_keeps_provenance(api, db_session):
    interpreted = post_voice(api, "PC-23 lo MySQL service restart chesanu. Ippudu working?", input_method="other_voice")
    assert interpreted.status_code == 200, interpreted.text
    voice = interpreted.json()
    assert voice["computer"]["pc_code"] == "PC-23"
    assert voice["fault"]["status"] == "open"

    users = api("GET", "/api/users?limit=100").json()["items"]
    assistant = next(user for user in users if user["role"] == "lab_assistant")
    repair_response = api(
        "POST",
        "/api/repairs",
        headers={"X-Demo-Actor-Id": str(assistant["id"])},
        json={
            "fault_id": voice["fault"]["id"],
            "repair_description": "Restarted the MySQL service.",
            "input_method": "other_voice",
            "transcription": "PC-23 lo MySQL service restart chesanu. Ippudu working?",
        },
    )
    assert repair_response.status_code == 201, repair_response.text
    repair = repair_response.json()
    assert repair["verification_status"] == "unverified"
    still_open = api("GET", f"/api/faults/{voice['fault']['id']}").json()
    assert still_open["status"] == "open"

    verification = api(
        "POST",
        f"/api/repairs/{repair['id']}/verify",
        headers={"X-Demo-Actor-Id": str(assistant["id"])},
        json={"outcome": "verified", "verification_details": "Connected to the local database and ran a test query successfully.", "confirmed": True},
    )
    assert verification.status_code == 200, verification.text
    verified = verification.json()
    assert verified["verification_status"] == "verified"
    assert verified["knowledge_entry_id"] is not None
    resolved = api("GET", f"/api/faults/{voice['fault']['id']}").json()
    assert resolved["status"] == "resolved"
    knowledge = api("GET", f"/api/knowledge-base/{verified['knowledge_entry_id']}").json()
    assert knowledge["source_pc_code"] == "PC-23"
    assert knowledge["associated_repair_id"] == repair["id"]
    assert knowledge["source_lab"]["name"] == "Programming Laboratory"


def test_openai_responses_adapter_sends_structured_schema_and_validates_output():
    expected = VoiceExtraction(intents=["FIND_SOLUTION"], computer_code="PC-23")
    observed = {}

    async def handler(request):
        observed["url"] = str(request.url)
        observed["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"status": "completed", "output_text": expected.model_dump_json()})

    provider = OpenAIResponsesProvider(
        Settings(_env_file=None, ai_provider="openai", ai_api_key="test-key-only", ai_model="test-model"),
        transport=httpx.MockTransport(handler),
    )
    parsed = asyncio.run(provider.extract("Find PC-23 solution"))
    assert parsed == expected
    assert observed["url"] == "https://api.openai.com/v1/responses"
    assert observed["payload"]["store"] is False
    assert observed["payload"]["text"]["format"]["type"] == "json_schema"
    assert observed["payload"]["text"]["format"]["strict"] is True
    assert observed["payload"]["instructions"]


@pytest.mark.parametrize("status", [401, 429, 500])
def test_openai_responses_adapter_handles_provider_errors_without_leaking_body(status):
    async def handler(_request):
        return httpx.Response(status, json={"error": {"message": "provider secret details"}})

    provider = OpenAIResponsesProvider(
        Settings(_env_file=None, ai_provider="openai", ai_api_key="test-key-only", ai_model="test-model"),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(Exception) as error:
        asyncio.run(provider.extract("Check PC-23"))
    assert "provider secret details" not in str(error.value)
