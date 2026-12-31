from hashlib import sha256
from io import BytesIO
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
import plistlib
import json
import sys

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import application_icons as icons
from client import LabNexusClient
from config import AgentConfig


def test_unknown_bundle_icon_and_safe_resource_resolution(tmp_path):
    bundle = tmp_path / "Unregistered.app" / "Contents"
    resources = bundle / "Resources"
    resources.mkdir(parents=True)
    (bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIconFile": "Artwork"}))
    Image.new("RGBA", (256, 256), (50, 180, 90, 180)).save(resources / "Artwork.icns", "ICNS")
    raw = icons._mac_bundle_icon(str(bundle.parent))
    with Image.open(BytesIO(raw)) as image:
        assert image.size == (64, 64) and image.mode == "RGBA"
    (bundle / "Info.plist").write_bytes(plistlib.dumps({"CFBundleIconFile": "../private"}))
    assert icons._mac_bundle_icon(str(bundle.parent)) is None


def test_dynamic_discovery_exact_association_and_incremental_cache(tmp_path, monkeypatch):
    source = icons.Source("Unregistered Editor", "editor", str(tmp_path / "editor.app"))
    Path(source.path).mkdir()
    raw = icons._png(Image.new("RGBA", (40, 20), (50, 90, 210, 255)))
    monkeypatch.setattr(icons, "_sources", {})
    monkeypatch.setattr(icons, "_source_time", 0)
    monkeypatch.setattr(icons, "_cache", {})
    monkeypatch.setattr(icons, "discover", lambda _: [source])
    calls = []
    monkeypatch.setattr(icons, "_mac_extract", lambda paths: calls.append(paths) or {source.path: raw})
    monkeypatch.setattr(icons, "_associated_processes", lambda: {"editor": {"/different/executable"}})
    software = [{"name": source.name, "source": "installed"}]
    activity = [{"name": "editor"}, {"name": "editor-helper"}]
    blobs = icons.attach_icons(software, activity, "Darwin")
    assert software[0]["icon_sha256"] == sha256(raw).hexdigest()
    assert not any("icon_sha256" in item for item in activity)
    assert icons.attach_icons(software, activity, "Darwin") == blobs
    assert len(calls) == 1
    monkeypatch.setattr(icons, "_source_time", -1000)
    icons.attach_icons(software, activity, "Darwin")
    assert len(calls) == 1  # unchanged resources survive refresh
    assert not icons._matches_process(source, {"/different/executable"}, "Darwin")


def test_upload_only_missing_hashes_and_preserve_fallback(monkeypatch):
    client = LabNexusClient(AgentConfig(server_url="http://localhost:8000", computer_code="TEST"))
    raw = icons._png(Image.new("RGBA", (64, 64), "blue"))
    digest = sha256(raw).hexdigest()
    calls = []
    def post(path, payload):
        calls.append((path, payload))
        return {"missing": payload["hashes"]} if path.endswith("/check") else {"accepted": 1}
    monkeypatch.setattr(client, "_post", post)
    assert client.sync_icons({digest: raw}) == {digest}
    assert client.sync_icons({digest: raw}) == {digest}
    assert [path for path, _ in calls] == ["/api/agent/icons/check", "/api/agent/icons"]


def test_linux_local_artwork_and_unsafe_svg_fall_back(tmp_path):
    path = tmp_path / "custom.png"
    Image.new("RGBA", (40, 20), (20, 80, 200, 255)).save(path)
    raw = icons._linux_extract(icons.Source("Custom", None, str(path)))
    with Image.open(BytesIO(raw)) as image:
        assert image.size == (64, 64)
        assert image.getpixel((0, 0))[3] == 0
    svg = tmp_path / "unsafe.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><image href="file:///private/file"/></svg>')
    assert icons._linux_extract(icons.Source("Custom", None, str(svg))) is None


def test_running_custom_bundle_requires_matching_executable(tmp_path):
    contents = tmp_path / "Custom.app" / "Contents"
    executable = contents / "MacOS" / "custom"
    executable.parent.mkdir(parents=True)
    executable.touch()
    (contents / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "Custom", "CFBundleExecutable": "custom", "CFBundleIdentifier": "test.custom"}))
    source = icons._running_mac_bundle("custom", {str(executable.resolve())})
    assert source.identity == "test.custom"
    assert icons._running_mac_bundle("helper", {str(executable.resolve())}) is None
    assert icons._running_mac_bundle("custom", {str(executable), "/other"}) is None


def test_unchanged_icon_references_are_not_repeated(monkeypatch):
    client = LabNexusClient(AgentConfig(server_url="http://localhost:8000", computer_code="TEST"))
    calls = []
    monkeypatch.setattr(client, "_post", lambda path, data: calls.append(data) or {"accepted": 1})
    software = [{"name": f"App {i}", "category": "desktop", "source": "installed",
                 "icon_sha256": sha256(str(i).encode()).hexdigest()} for i in range(280)]
    data = {"software": software, "activity": []}
    client.send_diagnostics([{}], data, True)
    client.send_diagnostics([{}], data, True)
    assert "icon_sha256" in calls[0]["telemetry"]["software"][0]
    assert calls[1]["icon_references_unchanged"] is True
    assert "icon_sha256" not in calls[1]["telemetry"]["software"][0]
    assert len(json.dumps(calls[1])) < len(json.dumps(calls[0])) * .65
    baseline = {"diagnostics": [{}], "extended_monitoring_enabled": True,
                "telemetry": {"software": [{k: v for k, v in item.items() if k != "icon_sha256"}
                                            for item in software], "activity": []}}
    assert len(json.dumps(calls[1])) - len(json.dumps(baseline)) < 50
    software[0]["icon_sha256"] = "f" * 64
    client.send_diagnostics([{}], data, True)
    assert "icon_references_unchanged" not in calls[2]
    assert calls[2]["telemetry"]["software"][0]["icon_sha256"] == "f" * 64


def test_windows_resource_paths_exclude_network_and_relative_locations(monkeypatch):
    def drive_type(root):
        return 3 if root == "C:\\" else 4
    monkeypatch.setattr(icons.ctypes, "windll", SimpleNamespace(
        kernel32=SimpleNamespace(GetDriveTypeW=drive_type)), raising=False)
    import stat
    monkeypatch.setattr(PureWindowsPath, "lstat", lambda entry: SimpleNamespace(
        st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT if entry.name == "junction" else 0), raising=False)
    assert icons._fixed_windows_path(PureWindowsPath("C:/Apps/editor.exe"))
    assert not icons._fixed_windows_path(PureWindowsPath("C:/junction/editor.exe"))
    assert not icons._fixed_windows_path(PureWindowsPath("C:/Apps/editor.exe:secret"))
    assert not icons._fixed_windows_path(PureWindowsPath("Z:/Apps/editor.exe"))
    assert not icons._fixed_windows_path(PureWindowsPath("//server/share/editor.exe"))
    assert not icons._fixed_windows_path(PureWindowsPath("editor.exe"))


def test_duplicate_display_names_use_bundle_identity_and_extract_in_first_pass(monkeypatch):
    sources = [icons.Source("Shared Name", "shared", "/apps/first.app", identity="org.first"),
               icons.Source("Shared Name", "shared", "/apps/second.app", identity="org.second")]
    sources += [icons.Source(f"App {i}", f"app{i}", f"/apps/{i}.app", identity=f"org.app{i}") for i in range(40)]
    raw = icons._png(Image.new("RGBA", (64, 64), "blue"))
    monkeypatch.setattr(icons, "_sources", {})
    monkeypatch.setattr(icons, "_source_time", 0)
    monkeypatch.setattr(icons, "_cache", {})
    monkeypatch.setattr(icons, "discover", lambda _: sources)
    monkeypatch.setattr(icons, "_mac_extract", lambda paths: {path: raw for path in paths})
    software = [{"name": "Shared Name", "source": "installed", "_application_id": "org.first"}]
    software += [{"name": s.name, "source": "installed", "_application_id": s.identity} for s in sources[2:]]
    icons.attach_icons(software, [], "Darwin")
    assert all(item.get("icon_sha256") for item in software)
    assert icons._sources["\1org.first"].path == "/apps/first.app"


def test_bundle_identity_never_leaves_agent(monkeypatch):
    client = LabNexusClient(AgentConfig(server_url="http://localhost:8000", computer_code="TEST"))
    sent = []
    monkeypatch.setattr(client, "_post", lambda path, payload: sent.append(payload) or {"accepted": 1})
    client.send_diagnostics([{}], {"software": [{"name": "Editor", "_application_id": "org.private"}], "activity": []})
    assert "_application_id" not in sent[0]["telemetry"]["software"][0]


@pytest.mark.skipif(sys.platform != "darwin" or not Path("/System/Applications/Calculator.app").exists(),
                    reason="requires a macOS system bundle")
def test_native_macos_system_bundle():
    path = "/System/Applications/Calculator.app"
    raw = icons._mac_extract([path]).get(path)
    assert raw
    with Image.open(BytesIO(raw)) as image:
        assert image.size == (64, 64)
        assert image.getchannel("A").getextrema()[1] >= 128
