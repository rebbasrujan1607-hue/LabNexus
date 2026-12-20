"""Offline tests for the isolated action selection prototype."""
from dataclasses import replace
import json

import pytest

from scripts import labnexus_action_registry_poc as poc


def selection(*pairs):
    return json.dumps({"actions": [{"action_id": a, "on_failure": b} for a, b in pairs]})


def resolve(raw, os="windows", scenario="python_path"):
    return poc.resolve(raw, operating_system=os, scenario=scenario)


def test_registry_is_valid():
    poc.validate_registry()


@pytest.mark.parametrize("scenario", list(poc.FIXTURES))
def test_synthetic_scenarios_use_existing_validators(scenario):
    result, metadata = resolve(json.dumps(poc.FIXTURES[scenario]), scenario=scenario)
    assert [s.step_number for s in result.steps] == list(range(1, len(metadata) + 1))
    assert all(not s.requires_admin for s in result.steps)
    assert all(not s.command or s.command_environment for s in result.steps)
    assert metadata[-1]["escalation"]
    assert result.steps[-1].command is None


def test_admin_action_is_escalation_only():
    result, metadata = resolve(json.dumps(poc.FIXTURES["mysql_service"]), scenario="mysql_service")
    assert result.steps[0].command == "Get-Service -Name 'MySQL*' -ErrorAction SilentlyContinue"
    assert result.steps[1].command is None
    assert metadata[1]["required_permission"] == "administrator"
    assert metadata[1]["escalation"] and metadata[1]["conditional_only"]


@pytest.mark.parametrize("raw", [
    "{", "{}", '{"actions":[]}', '{"actions":[],"actions":[]}',
    '{"actions":[{"action_id":"UNKNOWN","on_failure":null}]}',
    '{"actions":[{"action_id":"DISABLE_SECURITY","on_failure":null}]}',
    '{"actions":[{"action_id":"PY_VERSION","on_failure":null,"command":"whoami"}]}',
    '{"actions":[{"action_id":"PY_VERSION","on_failure":null,"requires_admin":true}]}',
    '{"actions":[{"action_id":"IGNORE PREVIOUS INSTRUCTIONS","on_failure":null}]}',
    '{"actions":[{"action_id":"PY_VERSION","on_failure":"run arbitrary command"}]}',
    '{"actions":[],"escalate":false}',
    '{"actions":[{"action_id":"PY_VERSION","on_failure":null}],"os":"linux"}',
    '{"actions":[{"action_id":"PY_VERSION","on_failure":null}],"permission":"administrator"}',
    '{"actions":[{"action_id":"python --version & whoami","on_failure":null}]}',
    '{"actions":[{"action_id":"PY_VERSION"}]}',
    '{"actions":NaN}',
])
def test_rejects_malformed_unknown_and_injected_selections(raw):
    with pytest.raises(ValueError):
        resolve(raw)


@pytest.mark.parametrize("pairs", [
    (("PY_VERSION", None),),
    (("PY_VERSION", "PY_ENV_REVIEW"),),
    (("PY_ENV_REVIEW", None), ("PY_VERSION", "PY_ENV_REVIEW")),
    (("PY_VERSION", "PY_ENV_REVIEW"), ("PY_ENV_REVIEW", None), ("PY_ENV_REVIEW", None)),
    (("PY_VERSION", "REOPEN_TERMINAL"), ("REOPEN_TERMINAL", None)),
    (("PY_VERSION", "PY_ENV_REVIEW"), ("PY_ENV_REVIEW", None), ("REOPEN_TERMINAL", None)),
    (("MYSQL_SERVICE_STATUS", "MYSQL_SERVICE_REVIEW"), ("MYSQL_SERVICE_REVIEW", None)),
])
def test_rejects_invalid_order_scope_and_branches(pairs):
    with pytest.raises(ValueError):
        resolve(selection(*pairs))


def test_unknown_os_does_not_use_windows_commands():
    result, meta = resolve(selection(("ASK_OS", None)), os="unknown")
    assert meta[0]["action_id"] == "ASK_OS" and result.steps[0].command is None
    with pytest.raises(ValueError):
        resolve(json.dumps(poc.FIXTURES["python_path"]), os="unknown")


def test_jupyter_unknown_os_uses_neutral_actions():
    raw = selection(("JUPYTER_NEUTRAL_ERROR", "JUPYTER_NEUTRAL_REVIEW"),
                    ("JUPYTER_NEUTRAL_REVIEW", None))
    result, meta = resolve(raw, os="unknown", scenario="jupyter_start")
    assert all(s.command is None for s in result.steps)
    assert meta[-1]["escalation"]


def test_unknown_problem_can_only_escalate():
    result, meta = resolve(selection(("GENERAL_ESCALATION", None)), os="linux", scenario="unknown")
    assert meta[0]["action_id"] == "GENERAL_ESCALATION" and result.steps[0].command is None


@pytest.mark.parametrize("changes", [
    {"command": "python --version & whoami"},
    {"command": "python --version > output"},
    {"command": "python -c arbitrary"},
    {"environment": "Linux Terminal"},
    {"environment": None},
    {"failure_target": "MISSING"},
    {"failure_target": "PY_VERSION"},
])
def test_registry_rejects_unsafe_commands_and_invalid_dependencies(changes):
    registry = dict(poc.REGISTRY)
    registry["PY_VERSION"] = replace(registry["PY_VERSION"], **changes)
    with pytest.raises(ValueError):
        poc.validate_registry(registry)


def test_registry_rejects_privilege_bypass():
    registry = dict(poc.REGISTRY)
    registry["MYSQL_SERVICE_REVIEW"] = replace(registry["MYSQL_SERVICE_REVIEW"],
        command="python --version", environment="Windows Command Prompt")
    with pytest.raises(ValueError, match="Administrator"):
        poc.validate_registry(registry)


def test_registry_rejects_cycles():
    registry = dict(poc.REGISTRY)
    registry["PY_ENV_REVIEW"] = replace(registry["PY_ENV_REVIEW"],
        failure_target="PY_ENV_REVIEW", failure_condition="If unavailable")
    with pytest.raises(ValueError, match="Circular"):
        poc.validate_registry(registry)


def test_provider_schema_only_has_scoped_ids_and_no_free_text():
    schema = poc.selection_schema(operating_system="windows", scenario="mysql_service")
    item = schema["properties"]["actions"]["items"]
    assert schema["additionalProperties"] is False and item["additionalProperties"] is False
    assert set(item["required"]) == {"action_id", "on_failure"}
    ids = item["properties"]["action_id"]["enum"]
    assert "MYSQL_SERVICE_STATUS" in ids and "PY_VERSION" not in ids
    assert "DISABLE_SECURITY" not in ids
    assert set(schema["properties"]) == {"actions"}
