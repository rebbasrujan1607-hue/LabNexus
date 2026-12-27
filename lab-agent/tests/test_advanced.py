from types import SimpleNamespace
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
import pytest
import advanced
from client import LabNexusClient
from config import AgentConfig


def config(enabled=False):
    return AgentConfig(server_url="http://localhost:8000", computer_code="TEST", extended_monitoring_enabled=enabled)


def test_extended_collection_is_opt_in(monkeypatch):
    monkeypatch.setattr(advanced, "_inventory", lambda _: pytest.fail("inventory must remain disabled"))
    assert advanced.collect_advanced(config()) is None
    with pytest.raises(ValueError):
        config("false")


def test_inventory_distinguishes_executable_installed_and_environment(monkeypatch):
    monkeypatch.setattr(advanced, "_INVENTORY_CACHE", None)
    monkeypatch.setattr(advanced.platform, "system", lambda: "Windows")
    monkeypatch.setattr(advanced, "_desktop_apps", lambda _: ([("Test Editor", "1.2", "editor")], "available"))
    monkeypatch.setattr(advanced, "_packages", lambda _: ([["numpy", "2.0"]], "available"))
    monkeypatch.setattr(advanced.shutil, "which", lambda name: None)
    monkeypatch.setattr(advanced.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(stdout="Python 3.12.1", stderr=""))
    items, desktop, packages = advanced._inventory(config(True))
    assert desktop == packages == "available"
    assert items[0]["source"] == "installed"
    package = next(item for item in items if item["category"] == "libraries")
    assert package["environment"] == "agent_python"
    assert advanced._inventory(config(True))[0] is items


def test_window_processes_are_deduplicated_and_unknown_is_not_background(monkeypatch):
    processes = [SimpleNamespace(info={"pid": pid, "name": name}) for pid, name in
                 [(1, "editor.exe"), (2, "editor.exe"), (3, "worker.exe")]]
    monkeypatch.setattr(advanced.psutil, "process_iter", lambda _: iter(processes))
    monkeypatch.setattr(advanced, "_window_activity", lambda: ({1}, {1}, "available"))
    entries, state = advanced._activity()
    assert state == "available"
    assert entries[0] == {"name": "editor.exe", "state": "window", "count": 2, "focused": True}
    assert entries[1]["state"] == "background"
    monkeypatch.setattr(advanced, "_window_activity", lambda: (set(), set(), "unsupported"))
    assert all(item["state"] == "unknown" for item in advanced._activity()[0])


def test_installed_state_uses_full_process_map_before_display_limit(monkeypatch):
    processes = [SimpleNamespace(info={"pid": i + 1, "name": f"worker{i}"}) for i in range(310)]
    monkeypatch.setattr(advanced.psutil, "process_iter", lambda _: iter(processes))
    monkeypatch.setattr(advanced, "_window_activity", lambda: ({1}, {1}, "available"))
    software = [{"source": "installed", "process_key": name} for name in ("worker309", "missing")]
    entries, state = advanced._activity(software)
    assert len(entries) == 300 and state == "partial"
    assert [item["running_state"] for item in software] == ["running", "not_running"]
    processes.append(SimpleNamespace(info={"pid": 500, "name": None}))
    advanced._activity(software)
    assert software[1]["running_state"] == "unknown"


def test_macos_bundle_metadata_and_linux_desktop_entries(tmp_path, monkeypatch):
    import plistlib
    apps = tmp_path / "Applications"
    bundle = apps / "Test.app" / "Contents"
    bundle.mkdir(parents=True)
    (bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleName": "Test Editor",
        "CFBundleShortVersionString": "1.2", "CFBundleExecutable": "editor"}))
    desktop = tmp_path / "desktop"
    desktop.mkdir()
    (desktop / "editor.desktop").write_text("[Desktop Entry]\nName=Test Editor\nExec=never-run %U\n")
    def redirected(path):
        return {"/Applications": apps, "/System/Applications": tmp_path / "missing",
                "/System/Applications/Utilities": tmp_path / "missing",
                "/usr/share/applications": desktop, "/usr/local/share/applications": tmp_path / "missing"}[path]
    redirected.home = lambda: tmp_path / "home"
    monkeypatch.setattr(advanced, "Path", redirected)
    assert advanced._desktop_apps("Darwin")[0] == [("Test Editor", "1.2", "editor")]
    assert advanced._desktop_apps("Linux")[0] == [("Test Editor", None, None)]


def test_new_agent_can_retry_legacy_server_without_telemetry(monkeypatch):
    client = LabNexusClient(config(True))
    calls = []
    def post(_path, payload):
        calls.append(payload)
        if "telemetry" in payload:
            response = httpx.Response(422, request=httpx.Request("POST", "http://localhost"))
            response.raise_for_status()
        return {"accepted": 1}
    monkeypatch.setattr(client, "_post", post)
    assert client.send_diagnostics([{}], {"test": True})["accepted"] == 1
    assert len(calls) == 2 and "telemetry" not in calls[-1]


def test_authentication_failure_does_not_retry_without_telemetry(monkeypatch):
    client = LabNexusClient(config(True))
    calls = []
    def post(_path, payload):
        calls.append(payload)
        httpx.Response(401, request=httpx.Request("POST", "http://localhost")).raise_for_status()
    monkeypatch.setattr(client, "_post", post)
    with pytest.raises(httpx.HTTPStatusError):
        client.send_diagnostics([{}], {"test": True})
    assert len(calls) == 1


def test_capability_report_falls_back_to_legacy_server(monkeypatch):
    client = LabNexusClient(config(True))
    calls = []
    def post(_path, payload):
        calls.append(dict(payload))
        if "extended_monitoring_enabled" in payload:
            httpx.Response(422, request=httpx.Request("POST", "http://localhost")).raise_for_status()
        return {"accepted": 1}
    monkeypatch.setattr(client, "_post", post)
    assert client.send_diagnostics([{}], {"software": []}, True)["accepted"] == 1
    assert len(calls) == 2
    assert calls[0]["extended_monitoring_enabled"] is True
    assert "extended_monitoring_enabled" not in calls[1] and "telemetry" in calls[1]


def test_local_opt_in_requires_explicit_confirmation(tmp_path, monkeypatch):
    import agent
    import json
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"computer_code": "TEST", "agent_token": "test-only"}))
    monkeypatch.setattr(agent.os, "isatty", lambda _: True)
    monkeypatch.setattr("builtins.input", lambda _: "")
    agent.configure_extended_monitoring(path)
    assert "extended_monitoring_enabled" not in json.loads(path.read_text())
    monkeypatch.setattr("builtins.input", lambda _: "ENABLE")
    agent.configure_extended_monitoring(path)
    values = json.loads(path.read_text())
    assert values["extended_monitoring_enabled"] is True and values["agent_token"] == "test-only"
    assert path.stat().st_mode & 0o077 == 0
    monkeypatch.setattr("builtins.input", lambda _: "DISABLE")
    agent.configure_extended_monitoring(path)
    assert json.loads(path.read_text())["extended_monitoring_enabled"] is False


def test_cloud_inventory_interval_adapts_and_keeps_existing_bound(monkeypatch):
    from dataclasses import replace
    c=replace(config(True), runtime_mode="cloud", server_url="https://monitor.example.test",
              expected_computer_id=1)
    monkeypatch.setattr(advanced,"_INVENTORY_CACHE",None)
    monkeypatch.setattr(advanced,"_INVENTORY_AT",0)
    monkeypatch.setattr(advanced,"_CLOUD_INVENTORY_INTERVAL",60)
    clock=[100.0]
    monkeypatch.setattr(advanced.time,"monotonic",lambda:clock[0])
    monkeypatch.setattr(advanced.platform,"system",lambda:"Linux")
    monkeypatch.setattr(advanced,"_TOOLS",[])
    monkeypatch.setattr(advanced,"_packages",lambda _: ([], "available"))
    version=["1.0"]
    monkeypatch.setattr(advanced,"_desktop_apps",lambda _: ([("Editor",version[0],None)],"available"))
    advanced._inventory(c)
    assert advanced._CLOUD_INVENTORY_INTERVAL==60
    for _ in range(6):
        clock[0]+=advanced._CLOUD_INVENTORY_INTERVAL+1
        advanced._inventory(c)
    assert advanced._CLOUD_INVENTORY_INTERVAL==900
    version[0]="2.0"; clock[0]+=901
    advanced._inventory(c)
    assert advanced._CLOUD_INVENTORY_INTERVAL==60
