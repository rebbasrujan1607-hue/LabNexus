"""Local-only fixtures. Registry and ACL tests here simulate Windows."""

from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import application_icons as icons
import checks
import cloud_setup as setup
import windows_activity as windows


@pytest.mark.parametrize(
    "code,outcome", [(42, "failed"), (0, "passed"), (1, "unknown"), (None, "unknown")]
)
def test_academic_package(monkeypatch, code, outcome):
    def probe(args):
        assert args[:2] == ["academic", "-I"]
        return None if code is None else SimpleNamespace(returncode=code)

    monkeypatch.setattr(checks, "_run", probe)
    assert (
        checks._package_check("numpy_installed", "numpy", None)["result"] == "unknown"
    )
    assert (
        checks._package_check("numpy_installed", "numpy", "academic")["result"]
        == outcome
    )


def test_all_registry_views_survive_missing_install_location(monkeypatch):
    roots = []

    def opened(*args):
        if len(args) == 4:
            roots.append(args[1])
        return nullcontext("key")

    registry = SimpleNamespace(
        HKEY_LOCAL_MACHINE=1,
        HKEY_CURRENT_USER=2,
        KEY_WOW64_64KEY=1,
        KEY_WOW64_32KEY=2,
        KEY_READ=4,
        OpenKey=opened,
        QueryInfoKey=lambda *_: (1,),
        EnumKey=lambda *_: "product",
        QueryValueEx=lambda _, field: ("Editor" if field == "DisplayName" else None,),
    )
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setattr(windows, "shortcut_targets", lambda: ({}, True))
    assert len(windows.installed_apps()[0]) == 4
    assert len(roots) == 4 and all(
        x == r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall" for x in roots
    )


def test_local_ico(tmp_path):
    file = tmp_path / "editor.ico"
    Image.new("RGBA", (64, 64), "green").save(file, format="ICO")
    assert icons._windows_extract(icons.Source("Editor", None, str(file))).startswith(
        b"\x89PNG"
    )


@pytest.mark.parametrize(
    "resource,success,expected",
    [
        ("app.dll", True, ["app.dll"]),
        ("app.ico", False, ["app.ico", "app.exe"]),
        ("unrelated.exe", True, ["app.exe"]),
    ],
)
def test_prefer_declared_artwork_with_safe_fallback(
    monkeypatch, resource, success, expected
):
    source = icons.Source(
        "Editor", resource if resource.endswith(".exe") else None, resource, 5
    )
    app = icons.Source("Editor", "app.exe", "app.exe")
    monkeypatch.setattr(icons, "_source_time", 0)
    monkeypatch.setattr(icons, "_sources", {})
    monkeypatch.setattr(icons, "_cache", {})
    monkeypatch.setattr(icons, "discover", lambda _: [source])
    monkeypatch.setattr(icons, "_installed_windows_executable", lambda _: app)
    observed = []

    def extract(src):
        observed.append(src.path)
        return b"image" if success or src == app else None

    monkeypatch.setattr(icons, "_windows_extract", extract)
    item = dict(source="installed", name="Editor", _windows_executable="app.exe")
    assert icons.attach_icons([item], [], "Windows")
    assert observed == expected


def test_consent_and_identity(tmp_path, monkeypatch):
    origin = "https://sample.example.org"
    values = dict(
        runtime_mode="cloud",
        expected_computer_id=6,
        server_url=origin,
        installation_id="cloud-"
        + hashlib.sha256(origin.encode()).hexdigest()[:12]
        + "-6",
        computer_code="TEST",
        display_name="Synthetic",
        check_interval_seconds=60,
        enrollment_token="A" * 43,
        extended_monitoring_enabled=True,
        application_icons_enabled=True,
        academic_python_executable="unexpected",
    )
    monkeypatch.setattr(setup, "HERE", tmp_path)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(values))
    choices = iter(["y", "n"])
    monkeypatch.setattr("builtins.input", lambda _: next(choices))
    result = setup.settings()
    assert (
        not result["extended_monitoring_enabled"]
        and not result["application_icons_enabled"]
    )
    assert "academic_python_executable" not in result
    path.write_text(json.dumps(dict(values, expected_computer_id=7)))
    with pytest.raises(ValueError):
        setup.settings()


def test_acl_failure_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "powershell", lambda *_: "unexpected")
    with pytest.raises(ValueError):
        setup.verify_windows(tmp_path)
    with pytest.raises(ValueError):
        setup.location("../local")


def test_lock_conflict_across_processes(tmp_path):
    with setup.acquire(tmp_path):
        p = subprocess.run(
            [
                sys.executable,
                "-I",
                "-c",
                "import sys;sys.path.insert(0,sys.argv[1]);import cloud_setup as c\n"
                "try: c.acquire(c.Path(sys.argv[2]))\nexcept OSError: sys.exit(42)",
                setup.HERE,
                tmp_path,
            ]
        )
        assert p.returncode == 42
    with setup.acquire(tmp_path):
        pass


@pytest.mark.skipif(os.name == "nt", reason="POSIX directories")
def test_owner_permissions_and_scoped_removal(tmp_path, monkeypatch):
    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        setup.verify_directory(tmp_path)
    tmp_path.chmod(0o700)
    dest = tmp_path / "config.json"
    dest.write_text("{}")
    dest.chmod(0o600)
    other = tmp_path / "other"
    other.touch()
    monkeypatch.setattr(setup, "location", lambda _: tmp_path)
    monkeypatch.setattr("builtins.input", lambda _: "REMOVE")
    old = os.umask(0o077)
    try:
        for action in ["status", "uninstall"]:
            monkeypatch.setattr(sys, "argv", ["cloud_setup.py", action])
            assert setup.main() == 0
        assert other.exists() and not dest.exists()
    finally:
        os.umask(old)


def test_cooperative_stop_contacts_only_this_installation(tmp_path):
    script = setup.HERE / "agent.py"
    config = tmp_path / "config.json"
    command = [sys.executable, str(script), "--config", str(config), "--local-control"]
    child = subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-c",
            """
import sys
sys.path.insert(0,sys.argv[1])
import agent
c=agent.Path(sys.argv[2])
assert agent._acquire_instance_lock(c)
print("ready",flush=True)
assert agent._wait_for_stop(c.parent / ".stop-request", 15)
""",
            setup.HERE,
            config,
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout.readline().strip() == "ready"
        assert subprocess.run(command + ["status"]).returncode == 3
        sibling = tmp_path / "sibling"
        sibling.mkdir()
        assert (
            subprocess.run(
                [*command[:3], sibling / "config.json", "--local-control", "stop"]
            ).returncode
            == 0
        )
        assert child.poll() is None
        assert subprocess.run(command + ["stop"], timeout=12).returncode == 0
        assert child.wait(timeout=4) == 0
        assert subprocess.run(command + ["status"]).returncode == 0
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait()


@pytest.mark.skipif(os.name != "nt", reason="Native standard Windows account required")
def test_native_private_directory_and_dpapi(tmp_path):
    import credential_store as store
    import secrets

    directory = tmp_path / "isolated"
    setup.create_windows(directory)
    setup.verify_directory(directory)
    with pytest.raises(OSError):
        setup.create_windows(directory)
    token = secrets.token_urlsafe(32)
    values = {}
    store.save_cloud_token(values, token)
    assert "agent_token" not in values and "agent_token_protected" in values
    cfg = directory / "config.json"
    cfg.write_text(json.dumps(values))
    store.require_private_cloud_config(cfg)
    store.load_cloud_token(values)
    if values.get("agent_token") != token:
        pytest.fail("DPAPI round trip failed")
