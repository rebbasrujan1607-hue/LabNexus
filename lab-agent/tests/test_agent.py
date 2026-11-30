import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks import _check_executable, collect_diagnostics
from config import AgentConfig


def test_config_validation():
    with pytest.raises(ValueError):
        AgentConfig(server_url="ftp://bad", computer_code="DEV-1")
    with pytest.raises(ValueError):
        AgentConfig(server_url="http://labnexus.example", computer_code="DEV-1")
    with pytest.raises(ValueError):
        AgentConfig(server_url="http://localhost", computer_code="DEV-1", check_interval_seconds=1)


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
