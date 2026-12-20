"""Offline checks for the developer-only comparison utility."""
import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
from pydantic import SecretStr
import pytest

from app.schemas.gemini_troubleshooting import TroubleshootingResponse
from app.services.gemini_troubleshooting import validate_safety


@pytest.fixture
def utility():
    path = Path(__file__).resolve().parents[2] / "scripts" / "verify_gemini_developer.py"
    spec = importlib.util.spec_from_file_location("gemini_verify", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def settings():
    return SimpleNamespace(gemini_model="gemini-3.5-flash-lite", gemini_api_key=SecretStr("test-only"),
                           gemini_timeout_seconds=10, gemini_max_output_tokens=2048)


def response(value):
    return httpx.Response(200, json={"candidates": [{"finishReason": "STOP",
        "content": {"parts": [{"text": json.dumps(value)}]}}]})


def valid():
    return {"steps": [{"step_number": 1, "title": "Check Python version",
        "instruction": "Open Command Prompt and enter the command.",
        "command": "python --version", "command_environment": "Windows Command Prompt",
        "expected_result": "A version appears.", "requires_admin": False,
        "conditional_action": None}], "clarification": None}


def test_progressive_stops_on_validated_steps(utility):
    calls = []
    def handler(request):
        calls.append(json.loads(request.content))
        return response({"answer": "Python command issue"} if len(calls) == 1 else valid())
    assert asyncio.run(utility.progressive(settings(), transport=httpx.MockTransport(handler))) == 0
    assert len(calls) == 2
    assert "responseJsonSchema" in calls[1]["generationConfig"]


def test_progressive_stops_after_repeated_503(utility, monkeypatch):
    calls = []
    async def no_wait(_):
        pass
    monkeypatch.setattr(utility.asyncio, "sleep", no_wait)
    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}}, headers={"Retry-After": "0"})
    assert asyncio.run(utility.progressive(settings(), transport=httpx.MockTransport(handler))) == 1
    assert len(calls) == 3


def test_validation_rejects_unsafe_and_malformed(utility, capsys):
    assert utility.validate_diagnostic("not json") is None
    bad = valid()
    bad["steps"][0]["command"] = "python --version & del file"
    assert utility.validate_diagnostic(json.dumps(bad)) is None
    bad = valid()
    bad["steps"][0]["step_number"] = "1"
    assert utility.validate_diagnostic(json.dumps(bad)) is None
    bad = valid()
    bad["steps"][0]["title"] = "Step 1"
    assert utility.validate_diagnostic(json.dumps(bad)) is None
    assert "del file" not in capsys.readouterr().out
    assert validate_safety(TroubleshootingResponse.model_validate(valid()))


def test_staged_diagnostics_do_not_include_rejected_values(utility):
    _, report = utility.validation_report("{")
    assert report["json"] == "failed"
    bad = valid()
    bad["steps"][0]["step_number"] = "private-value"
    _, report = utility.validation_report(json.dumps(bad))
    assert report["schema"] == "failed" and report["safety"] == "pending"
    assert report["errors"][0] == {"stage": "schema", "path": "steps.0.step_number",
        "type": "int_type", "expected": "integer", "received_type": "str"}
    assert "private-value" not in json.dumps(report)
    bad = valid()
    bad["steps"][0]["command"] = "unapproved-command"
    _, report = utility.validation_report(json.dumps(bad))
    assert report["schema"] == "passed" and report["safety"] == "failed"


def test_single_request_replay_is_private_and_redacted(utility, tmp_path, monkeypatch):
    import os
    monkeypatch.setattr(utility.tempfile, "tempdir", str(tmp_path))
    calls = []
    def handler(request):
        calls.append(request)
        return response(valid())
    assert asyncio.run(utility.validation_once(settings(), transport=httpx.MockTransport(handler))) == 0
    assert len(calls) == 1
    directory = next(tmp_path.iterdir())
    assert os.stat(directory).st_mode & 0o077 == 0
    assert all(os.stat(file).st_mode & 0o077 == 0 for file in directory.iterdir())
    assert "test-only" not in (directory / "response.txt").read_text()
    assert utility.redact_synthetic("test-only token=private 192.168.1.2", "test-only") == "[redacted] [redacted] [redacted]"


def test_validation_check_stops_on_503(utility):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={"error": {"status": "UNAVAILABLE"}})
    assert asyncio.run(utility.validation_once(settings(), transport=httpx.MockTransport(handler))) == 1
    assert len(calls) == 1
