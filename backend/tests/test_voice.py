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
