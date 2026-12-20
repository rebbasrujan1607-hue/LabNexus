"""Synthetic provider fixtures; no network access."""
import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.schemas.gemini_troubleshooting import TroubleshootingResponse
from app.services.gemini_normalization import normalize_response_json
from app.services.gemini_troubleshooting import GeminiTroubleshooter, validate_safety


@pytest.fixture
def response():
    return {"steps": [{"step_number": 1, "title": "Check Python version",
        "instruction": "Open Command Prompt and enter the command.",
        "command": "python --version", "command_environment": "Windows Command Prompt",
        "expected_result": "A version appears.", "requires_admin": False}]}


def pipeline(raw):
    return validate_safety(TroubleshootingResponse.model_validate(normalize_response_json(raw)))


def test_valid_and_optional_fields(response):
    assert pipeline(json.dumps(response)).steps[0].command == "python --version"
    step = response["steps"][0]
    del step["command"], step["command_environment"]
    assert pipeline(json.dumps(response)).steps[0].command is None
    step["command"] = None
    assert pipeline(json.dumps(response)).steps[0].command is None


def test_whitespace_aliases_and_whole_fence(response):
    step = response["steps"][0]
    for old, new in (("title", "heading"), ("instruction", "instructions"),
                     ("expected_result", "expected_outcome"), ("requires_admin", "requires_administrator")):
        step[new] = step.pop(old)
    step["heading"] = "  Check Python version  "
    step["command"] = "  python --version  "
    result = pipeline("  ```json\n" + json.dumps(response) + "\n```  ")
    assert result.steps[0].title == "Check Python version"
    assert result.steps[0].command == "python --version"


@pytest.mark.parametrize(("field", "value"), [
    ("step_number", "1"), ("requires_admin", "false"), ("title", "Step 1"),
    ("step_number", 2), ("instruction", ""), ("expected_result", "x" * 351),
    ("command_environment", "Unknown terminal"), ("extra", "unexpected"),
])
def test_schema_rejects_invalid_fields(response, field, value):
    response["steps"][0][field] = value
    with pytest.raises(ValidationError):
        pipeline(json.dumps(response))


@pytest.mark.parametrize("field", ["title", "instruction", "expected_result", "requires_admin"])
def test_required_fields_not_invented(response, field):
    del response["steps"][0][field]
    with pytest.raises(ValidationError):
        pipeline(json.dumps(response))


@pytest.mark.parametrize("command", ["python --version & del file", "python -c 'x'", "python --version\nwhoami"])
def test_unsafe_commands_not_rewritten(response, command):
    response["steps"][0]["command"] = command
    with pytest.raises(ValueError, match="Unapproved command"):
        pipeline(json.dumps(response))


@pytest.mark.parametrize("raw", ['{', '[]', '{"steps":[],"steps":[]}', '{"steps":NaN}',
                                 '```json\n{}\n``` trailing text'])
def test_invalid_json_and_wrappers(raw):
    with pytest.raises(ValueError):
        pipeline(raw)


def test_conflicting_alias_rejected(response):
    response["steps"][0]["heading"] = "Different heading"
    with pytest.raises(ValueError, match="Conflicting"):
        pipeline(json.dumps(response))


def test_provider_uses_normalization(response):
    from app.config import Settings
    from app.services.gemini_troubleshooting import GeminiTroubleshooter
    from pydantic import SecretStr

    response["steps"][0]["heading"] = response["steps"][0].pop("title")
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"supportedGenerationMethods": ["generateContent"]})
        return httpx.Response(200, json={"candidates": [{"finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps(response)}]}}]})
    settings = Settings(_env_file=None, app_env="test", gemini_api_key=SecretStr("test-only"),
                        ai_troubleshooting_enabled=True, gemini_free_tier_confirmed=True,
                        gemini_staff_eligibility_confirmed=True)
    result = asyncio.run(GeminiTroubleshooter(settings, httpx.MockTransport(handler)).generate({"technical_terms": ["python"]}))
    assert result.steps[0].title == "Check Python version"
