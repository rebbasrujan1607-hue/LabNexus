import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks import _check_executable, collect_diagnostics
from config import AgentConfig
from agent import connection_failure_category, retry_delay


def test_config_validation():
    with pytest.raises(ValueError):
        AgentConfig(server_url="ftp://bad", computer_code="DEV-1")
    with pytest.raises(ValueError):
        AgentConfig(server_url="http://labnexus.example", computer_code="DEV-1")
    with pytest.raises(ValueError):
        AgentConfig(server_url="http://localhost", computer_code="DEV-1", check_interval_seconds=1)


def test_agent_reconnect_backoff_is_bounded_and_recovers_to_normal_interval():
    assert [retry_delay(attempt, 60) for attempt in range(1, 7)] == [2, 4, 8, 16, 32, 32]
    assert retry_delay(5, 10) == 10


def test_agent_reports_network_tls_authorization_and_server_failures_without_details():
    import httpx
    import ssl

    assert "network/server is unavailable" in connection_failure_category(httpx.ConnectError("secret-url-token"))
    assert "timed out" in connection_failure_category(httpx.ConnectTimeout("hidden"))
    certificate_error = httpx.ConnectError("private path")
    certificate_error.__cause__ = ssl.SSLCertVerificationError("certificate detail")
    message = connection_failure_category(certificate_error)
    assert "TLS identity or trust" in message
    assert "private path" not in message and "certificate detail" not in message
    response = httpx.Response(401, request=httpx.Request("POST", "https://lab-mac.local"))
    unauthorized = httpx.HTTPStatusError("bearer token text", request=response.request, response=response)
    assert "rejected the saved device credential" in connection_failure_category(unauthorized)


def test_missing_executable_is_unknown(monkeypatch):
    monkeypatch.setattr("checks.shutil.which", lambda _name: None)
    item = _check_executable("mysql_installed", "mysql", "software")
    assert item["result"] == "unknown"
    assert "does not prove" in item["details"]


def test_unsupported_service_check_is_explicit(monkeypatch):
    monkeypatch.setattr("checks.platform.system", lambda: "FreeBSD")
    from checks import _mysql_service_check
    assert _mysql_service_check()["result"] == "unsupported"


def test_collection_emits_supported_names_and_explicit_unsupported_checks(monkeypatch):
    import checks
    monkeypatch.setattr(checks.socket, "create_connection", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("offline")))
    config = AgentConfig(server_url="http://localhost:8000", computer_code="DEV-TEST", network_test_host="invalid")
    os_info, results = collect_diagnostics(config)
    assert os_info["name"]
    assert {item["check_name"] for item in results} >= {"cpu_usage", "ram_usage", "disk_space", "network_connected", "mysql_service_running"}
    assert next(item for item in results if item["check_name"] == "mysql_connection")["result"] == "unsupported"
    assert next(item for item in results if item["check_name"] == "network_connected")["result"] == "failed"


def test_report_fields_include_timestamp():
    from checks import _item
    item = _item("cpu_usage", "system", "passed", 2.0)
    assert item["checked_at"].endswith("+00:00")


def test_resource_checks_include_raw_bytes_and_configured_visual_thresholds(monkeypatch):
    from types import SimpleNamespace
    import checks

    monkeypatch.setattr(checks.psutil, "virtual_memory", lambda: SimpleNamespace(total=16_000, used=12_000, available=4_000, percent=75.0))
    monkeypatch.setattr(checks.psutil, "disk_usage", lambda _path: SimpleNamespace(total=100_000, used=54_000, free=46_000, percent=54.0))
    monkeypatch.setattr(checks.psutil, "cpu_percent", lambda interval: 41.0)
    monkeypatch.setattr(checks.socket, "create_connection", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("isolated test")))
    config = AgentConfig(
        server_url="http://localhost:8000", computer_code="DEV-TEST-METRICS",
        cpu_warning_percent=82, memory_warning_percent=83, disk_warning_percent=91,
    )

    _os_info, diagnostics = collect_diagnostics(config)
    by_name = {item["check_name"]: item for item in diagnostics}

    assert by_name["cpu_usage"]["metric_data"] == {"utilization_percent": 41.0, "warning_threshold": 82}
    assert by_name["ram_usage"]["metric_data"] == {
        "utilization_percent": 75.0, "warning_threshold": 83,
        "total_bytes": 16_000, "used_bytes": 12_000, "available_bytes": 4_000,
    }
    assert by_name["disk_space"]["metric_data"] == {
        "utilization_percent": 54.0, "warning_threshold": 91,
        "total_bytes": 100_000, "used_bytes": 54_000, "free_bytes": 46_000, "scope": "root_volume",
    }


def test_subprocess_timeout_is_contained(monkeypatch):
    import subprocess
    import checks
    def timeout(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="fixed-check", timeout=4)
    monkeypatch.setattr(checks.subprocess, "run", timeout)
    assert checks._run(["fixed-check"], timeout=4) is None


def test_one_use_enrollment_exchange_replaces_code_with_private_device_credential(monkeypatch, tmp_path):
    import json
    import os
    import client as agent_client
    from client import LabNexusClient
    from config import load_config

    ca = tmp_path / "labnexus-ca.pem"
    ca.write_text("test ca")
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps({
        "server_url": "https://192.168.1.20:8000", "computer_code": "PILOT-02",
        "display_name": "Pilot two", "enrollment_token": "single-use-enrollment-token",
        "ca_bundle": "labnexus-ca.pem", "check_interval_seconds": 60,
    }))

    class Response:
        def raise_for_status(self):
            return None
        def json(self):
            return {"agent_token": "device-token-created-only-for-this-agent"}

    class HttpClient:
        def __init__(self, **kwargs):
            assert kwargs["verify"] == str(ca.resolve())
        def __enter__(self):
            return self
        def __exit__(self, *_args):
            return False
        def post(self, url, **kwargs):
            assert url == "https://192.168.1.20:8000/api/agent/enroll"
            assert kwargs["json"] == {"enrollment_token": "single-use-enrollment-token"}
            return Response()

    monkeypatch.setattr(agent_client.httpx, "Client", HttpClient)
    config = load_config(config_path)
    enrolled = LabNexusClient(config).ensure_enrolled(config_path)
    saved = json.loads(config_path.read_text())
    assert enrolled.agent_token == "device-token-created-only-for-this-agent"
    assert enrolled.enrollment_token is None
    assert "enrollment_token" not in saved
    assert saved["agent_token"] == enrolled.agent_token
    assert saved["ca_bundle"] == str(ca.resolve())
    if os.name != "nt":
        assert config_path.stat().st_mode & 0o777 == 0o600


def test_agent_configuration_allows_only_one_concurrent_process(tmp_path):
    import agent

    config_path = tmp_path / "config.json"
    assert agent._acquire_instance_lock(config_path) is True
    held = agent._AGENT_LOCK_HANDLE
    try:
        assert agent._acquire_instance_lock(config_path) is False
    finally:
        held.close()
        agent._AGENT_LOCK_HANDLE = None
