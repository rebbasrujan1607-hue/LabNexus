import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from network_profiles import (  # noqa: E402
    NetworkIdentityError,
    approve_profile,
    approve_temporary,
    check_persistent_runtime,
    check_temporary_runtime,
    detect_identity,
    diagnose_network,
    disable_profiles,
    match_profile,
    match_temporary,
)


def identity(address="192.168.4.12", *, ssid="Campus Wi-Fi", gateway="aa:bb:cc:dd:ee:01", mdns="available"):
    return {
        "interface": "en0", "address": address, "gateway": "192.168.4.1", "ssid": ssid, "bssid": "",
        "gateway_mac": gateway, "server_hostname": "lab-mac.local", "mdns_status": mdns,
    }


def test_network_selection_uses_approved_ssid_and_gateway_identity_and_accepts_dhcp_change(tmp_path):
    path = tmp_path / "network.json"
    approve_profile(path, "Hostel Wi-Fi", identity())
    profile, current = match_profile(path, identity("192.168.4.29", gateway="AA:BB:CC:DD:EE:01"))
    assert profile["name"] == "Hostel Wi-Fi"
    assert current["address"] == "192.168.4.29"
    assert json.loads(path.read_text())["profiles"][0]["server_host"] == "lab-mac.local"
    assert path.stat().st_mode & 0o777 == 0o600


def test_same_subnet_or_interface_does_not_approve_a_different_network(tmp_path):
    path = tmp_path / "network.json"
    approve_profile(path, "Hostel Wi-Fi", identity())
    with pytest.raises(NetworkIdentityError, match="does not match"):
        match_profile(path, identity(ssid="Phone Hotspot", gateway="aa:bb:cc:dd:ee:99"))


def test_multiple_operator_approved_networks_are_selected_independently(tmp_path):
    path = tmp_path / "network.json"
    approve_profile(path, "Hostel Wi-Fi", identity())
    approve_profile(path, "Personal Hotspot", identity("172.20.10.4", ssid="Phone Wi-Fi", gateway="aa:bb:cc:dd:ee:55"))
    profile, current = match_profile(path, identity("172.20.10.9", ssid="Phone Wi-Fi", gateway="AA:BB:CC:DD:EE:55"))
    assert profile["name"] == "Personal Hotspot"
    assert current["address"] == "172.20.10.9"


def test_manual_ip_fallback_is_explicit_and_must_be_reapproved_after_dhcp_change(tmp_path):
    path = tmp_path / "network.json"
    approve_profile(path, "Hostel Wi-Fi", identity(mdns="unavailable"), "192.168.4.12")
    profile, _current = match_profile(path, identity(mdns="unavailable"))
    assert profile["server_host"] == "192.168.4.12"
    with pytest.raises(NetworkIdentityError, match="saved agent endpoint is invalid"):
        match_profile(path, identity("192.168.4.29", mdns="unavailable"))
    with pytest.raises(NetworkIdentityError, match="select the explicit current-IP fallback"):
        approve_profile(tmp_path / "bad.json", "Hostel Wi-Fi", identity(mdns="unavailable"))


def test_network_disablement_retains_approved_profiles(tmp_path):
    path = tmp_path / "network.json"
    approve_profile(path, "Phone Hotspot", identity(ssid="Phone", gateway="aa:bb:cc:dd:ee:55"))
    disable_profiles(path)
    assert json.loads(path.read_text())["profiles"][0]["name"] == "Phone Hotspot"
    with pytest.raises(NetworkIdentityError, match="explicitly disabled"):
        match_profile(path, identity(ssid="Phone", gateway="aa:bb:cc:dd:ee:55"))


def test_macos_identity_detection_requires_wifi_route_ssid_gateway_and_hostname():
    outputs = {
        ("/usr/sbin/networksetup", "-listallhardwareports"): "Hardware Port: Wi-Fi\nDevice: en0\n",
        ("/sbin/route", "-n", "get", "default"): "    gateway: 192.168.4.1\n    interface: en0\n",
        ("/usr/sbin/networksetup", "-getairportnetwork", "en0"): "You are not associated with an AirPort network.\n",
        ("/usr/sbin/ipconfig", "getsummary", "en0"): "SSID : Campus Wi-Fi\nBSSID : aa:bb:cc:dd:ee:aa\n",
        ("/usr/sbin/ipconfig", "getifaddr", "en0"): "192.168.4.12\n",
        ("/usr/sbin/arp", "-n", "192.168.4.1"): "? (192.168.4.1) at aa:bb:cc:dd:ee:01 on en0\n",
        ("/usr/sbin/scutil", "--get", "LocalHostName"): "Lab-Mac\n",
        ("/usr/bin/dscacheutil", "-q", "host", "-a", "name", "lab-mac.local"): "name: lab-mac.local\nip_address: 192.168.4.12\n",
        ("/sbin/ifconfig", "-a"): "en0: inet 192.168.4.12 netmask 0xffffff00\n",
    }

    def runner(args, **kwargs):
        key = tuple(args)
        if key not in outputs:
            return subprocess.CompletedProcess(args, 1, "", "")
        return subprocess.CompletedProcess(args, 0, outputs[key], "")

    found = detect_identity(runner=runner, platform="darwin")
    assert found == {**identity(), "bssid": "aa:bb:cc:dd:ee:aa"}


def test_redacted_macos_wifi_summary_keeps_route_identity_for_temporary_approval():
    outputs = {
        ("/usr/sbin/networksetup", "-listallhardwareports"): "Hardware Port: Wi-Fi\nDevice: en0\n",
        ("/sbin/route", "-n", "get", "default"): "gateway: 192.168.0.1\ninterface: en0\n",
        ("/usr/sbin/networksetup", "-getairportnetwork", "en0"): "You are not associated with an AirPort network.\n",
        ("/usr/sbin/ipconfig", "getsummary", "en0"): "SSID : <redacted>\nBSSID : <redacted>\n",
        ("/usr/sbin/ipconfig", "getifaddr", "en0"): "192.168.0.8\n",
        ("/usr/sbin/arp", "-n", "192.168.0.1"): "? (192.168.0.1) at bc:7:1d:99:1f:fe on en0 ifscope [ethernet]\n",
        ("/usr/sbin/scutil", "--get", "LocalHostName"): "Srujan-Mac\n",
        ("/usr/bin/dscacheutil", "-q", "host", "-a", "name", "srujan-mac.local"): "name: srujan-mac.local\nip_address: 192.168.0.8\n",
        ("/sbin/ifconfig", "-a"): "en0: flags=8863\n\tinet 192.168.0.8 netmask 0xffffff00\n",
    }

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, outputs.get(tuple(args), ""), "")

    found = detect_identity(runner=runner, platform="darwin")
    assert found["interface"] == "en0"
    assert found["address"] == "192.168.0.8"
    assert found["gateway"] == "192.168.0.1"
    assert found["gateway_mac"] == "bc:07:1d:99:1f:fe"
    assert found["ssid"] == ""
    assert found["bssid"] == ""
    assert found["mdns_status"] == "available"


def test_mac_parser_accepts_scoped_native_arp_row_and_rejects_incomplete_or_wrong_scope():
    from network_profiles import _parse_gateway_arp

    exact = "? (192.168.0.1) at bc:7:1d:99:1f:fe on en0 ifscope [ethernet]"
    assert _parse_gateway_arp(exact, "192.168.0.1", "en0") == (
        "bc:07:1d:99:1f:fe", "parsed complete gateway entry"
    )
    assert _parse_gateway_arp("? (192.168.0.1) at (incomplete) on en0", "192.168.0.1", "en0")[0] == ""
    assert _parse_gateway_arp("? (192.168.0.1) at bc:7:1d:99:1f:fe on en7", "192.168.0.1", "en0")[0] == ""


def test_arp_cache_incomplete_is_retried_then_valid_entry_is_normalized():
    from network_profiles import _read_gateway_mac

    results = ["? (192.168.0.1) at (incomplete) on en0 ifscope [ethernet]\n",
               "? (192.168.0.1) at bc:7:1d:99:1f:fe on en0 ifscope [ethernet]\n"]
    calls = []
    delays = []

    def runner(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, results.pop(0), "")

    mac, detail = _read_gateway_mac("192.168.0.1", "en0", runner, sleeper=delays.append)
    assert mac == "bc:07:1d:99:1f:fe"
    assert detail["attempts"] == 2
    assert len(calls) == 2
    assert delays == [0.3]


def test_arp_failure_reports_command_exit_and_stderr_without_accepting_partial_mac():
    from network_profiles import _read_gateway_mac

    calls = []

    def runner(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 65, "? (192.168.0.1) at (incomplete) on en0\n", "network is unreachable\n")

    with pytest.raises(NetworkIdentityError, match="exit=65; ARP command returned a nonzero exit status; ARP gateway entry is incomplete"):
        _read_gateway_mac("192.168.0.1", "en0", runner, attempts=2, sleeper=lambda _delay: None)
    assert len(calls) == 2


def test_arp_timeout_is_bounded_and_reported_without_falling_back_to_unverified_identity():
    from network_profiles import _read_gateway_mac

    calls = []

    def runner(args, **kwargs):
        calls.append((args, kwargs.get("timeout")))
        raise subprocess.TimeoutExpired(args, kwargs.get("timeout"))

    with pytest.raises(NetworkIdentityError, match="exit=timeout; ARP command timed out"):
        _read_gateway_mac("192.168.0.1", "en0", runner, attempts=2, sleeper=lambda _delay: None)
    assert calls == [(["/usr/sbin/arp", "-n", "192.168.0.1"], 4)] * 2


def test_fixture_diagnostic_covers_full_redacted_mac_wizard_pipeline_and_is_read_only(tmp_path):
    outputs = {
        ("/usr/sbin/networksetup", "-listallhardwareports"): "Hardware Port: Wi-Fi\nDevice: en0\n",
        ("/sbin/route", "-n", "get", "default"): "gateway: 192.168.0.1\ninterface: en0\n",
        ("/usr/sbin/networksetup", "-getairportnetwork", "en0"): "You are not associated with an AirPort network.\n",
        ("/usr/sbin/ipconfig", "getsummary", "en0"): "SSID : <redacted>\nBSSID : <redacted>\n",
        ("/usr/sbin/ipconfig", "getifaddr", "en0"): "192.168.0.8\n",
        ("/usr/sbin/arp", "-n", "192.168.0.1"): "? (192.168.0.1) at bc:7:1d:99:1f:fe on en0 ifscope [ethernet]\n",
        ("/usr/sbin/scutil", "--get", "LocalHostName"): "Srujan-Mac\n",
        ("/usr/bin/dscacheutil", "-q", "host", "-a", "name", "srujan-mac.local"): "name: srujan-mac.local\nip_address: 192.168.0.8\n",
        ("/sbin/ifconfig", "-a"): "en0: flags=8863\n\tinet 192.168.0.8 netmask 0xffffff00\n",
    }

    def runner(args, **kwargs):
        key = tuple(args)
        if key not in outputs:
            return subprocess.CompletedProcess(args, 1, "", "")
        return subprocess.CompletedProcess(args, 0, outputs[key], "")

    report = diagnose_network(runner=runner, platform="darwin", profiles_path=tmp_path / "absent.json",
                              temporary_path=tmp_path / "absent-session.json")
    assert report["ok"] is True
    assert report["identity"]["gateway_mac"] == "bc:07:1d:99:1f:fe"
    assert report["identity"]["ssid"] == ""
    assert {stage["name"]: stage["status"] for stage in report["stages"]}["Temporary approval eligibility"] == "YES"
    assert "redacted" in next(stage["detail"] for stage in report["stages"] if stage["name"] == "SSID/BSSID")
    assert not (tmp_path / "absent.json").exists()
    assert not (tmp_path / "absent-session.json").exists()

    lease = tmp_path / "session-network.json"
    approval = report["identity"]
    approve_temporary(lease, "Current Wi-Fi session", approval, "srujan-mac.local", now=1000,
                      expected={key: approval[key] for key in ("interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname")})
    assert match_temporary(lease, approval, now=1001)[0]["approval_type"] == "temporary"
    with pytest.raises(NetworkIdentityError, match="connection changed"):
        match_temporary(lease, {**approval, "address": "192.168.0.9"}, now=1001)


def test_redacted_identity_cannot_become_permanent_but_can_be_explicitly_temporary(tmp_path):
    path = tmp_path / "session-network.json"
    current = identity("192.168.0.8", ssid="", gateway="00:11:22:33:44:55", mdns="available")
    current["gateway"] = "192.168.0.1"
    current["server_hostname"] = "srujan-mac.local"
    expected = {key: current[key] for key in ("interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname")}
    with pytest.raises(NetworkIdentityError, match="temporary approval"):
        approve_profile(tmp_path / "permanent.json", "Current Wi-Fi", current, "srujan-mac.local")
    approve_temporary(path, "Current Wi-Fi session", current, "srujan-mac.local", now=1000, expected=expected)
    approval, matched = match_temporary(path, current, now=1001)
    assert approval["approval_type"] == "temporary"
    assert matched["address"] == "192.168.0.8"
    assert path.stat().st_mode & 0o777 == 0o600


def test_temporary_approval_expires_on_network_change_and_runtime_guard_stops_only_verified_backend(tmp_path):
    path = tmp_path / "session-network.json"
    current = identity("192.168.0.8", ssid="", gateway="00:11:22:33:44:55", mdns="available")
    current["gateway"] = "192.168.0.1"
    current["server_hostname"] = "srujan-mac.local"
    approve_temporary(path, "Temporary", current, "srujan-mac.local", now=1000)
    changed = {**current, "gateway": "192.168.0.254"}
    killed = []

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "/venv/bin/python -m uvicorn app.main:app --app-dir /project/backend", "")

    assert not check_temporary_runtime(path, 1234, "/project", identity=changed, now=1001,
                                      runner=runner, killer=lambda pid, sig: killed.append((pid, sig)))
    assert killed == [(1234, 15)]
    assert not path.exists()
    assert (tmp_path / "session-network.json.invalidated").exists()


def test_temporary_approval_rejects_network_change_between_display_and_confirmation(tmp_path):
    shown = identity("192.168.0.8", ssid="", gateway="00:11:22:33:44:55", mdns="available")
    shown["gateway"] = "192.168.0.1"
    current = {**shown, "address": "192.168.0.9"}
    expected = {key: shown[key] for key in ("interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname")}
    with pytest.raises(NetworkIdentityError, match="network changed"):
        approve_temporary(tmp_path / "session.json", "Temporary", current, "lab-mac.local", expected=expected)


def test_temporary_approval_expires_and_unverified_backend_pid_is_never_signalled(tmp_path):
    path = tmp_path / "session-network.json"
    current = identity("192.168.0.8", ssid="", gateway="00:11:22:33:44:55", mdns="available")
    current["gateway"] = "192.168.0.1"
    approve_temporary(path, "Temporary", current, "lab-mac.local", now=1000)
    with pytest.raises(NetworkIdentityError, match="expired"):
        match_temporary(path, current, now=1000 + 12 * 60 * 60)
    assert not path.exists()

    approve_temporary(path, "Temporary", current, "lab-mac.local", now=2000)
    signalled = []

    def unrelated_process(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "python some-other-service.py", "")

    assert not check_temporary_runtime(path, 4321, "/project", identity={**current, "address": "192.168.0.9"},
                                      now=2001, runner=unrelated_process,
                                      killer=lambda pid, sig: signalled.append((pid, sig)))
    assert signalled == []


def test_persistent_runtime_guard_stops_listener_if_the_bound_network_or_ip_changes(tmp_path):
    path = tmp_path / "network.json"
    baseline = identity()
    approve_profile(path, "Hostel", baseline)
    guard_baseline = {key: baseline[key] for key in (
        "interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname"
    )}
    guard_baseline["profile_name"] = "Hostel"
    changed = {**baseline, "address": "192.168.4.29"}
    signalled = []

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, "/venv/bin/python -m uvicorn app.main:app --app-dir /project/backend", "")

    assert not check_persistent_runtime(path, 5555, "/project", guard_baseline,
                                        identity=changed, runner=runner,
                                        killer=lambda pid, sig: signalled.append((pid, sig)))
    assert signalled == [(5555, 15)]
    assert path.exists(), "persistent approval remains available for a safe restart"
    assert (tmp_path / "network.json.invalidated").exists()


def test_detection_fails_closed_when_wifi_route_cannot_be_identified():
    def runner(args, **kwargs):
        if args[:2] == ["/usr/sbin/networksetup", "-listallhardwareports"]:
            return subprocess.CompletedProcess(args, 0, "Hardware Port: Wi-Fi\nDevice: en0\n", "")
        if args[:4] == ["/sbin/route", "-n", "get", "default"]:
            return subprocess.CompletedProcess(args, 0, "gateway: 192.168.4.1\ninterface: en7\n", "")
        raise AssertionError(f"unexpected system command {args}")

    with pytest.raises(NetworkIdentityError, match="default route is not"):
        detect_identity(runner=runner, platform="darwin")


def test_hostname_collision_or_mismatched_resolution_does_not_enable_mdns():
    outputs = {
        ("/usr/sbin/networksetup", "-listallhardwareports"): "Hardware Port: Wi-Fi\nDevice: en0\n",
        ("/sbin/route", "-n", "get", "default"): "gateway: 192.168.4.1\ninterface: en0\n",
        ("/usr/sbin/networksetup", "-getairportnetwork", "en0"): "Current Wi-Fi Network: Campus Wi-Fi\n",
        ("/usr/sbin/ipconfig", "getsummary", "en0"): "",
        ("/usr/sbin/ipconfig", "getifaddr", "en0"): "192.168.4.12\n",
        ("/usr/sbin/arp", "-n", "192.168.4.1"): "? (192.168.4.1) at aa:bb:cc:dd:ee:01 on en0\n",
        ("/usr/sbin/scutil", "--get", "LocalHostName"): "Lab-Mac\n",
        ("/usr/bin/dscacheutil", "-q", "host", "-a", "name", "lab-mac.local"): "name: lab-mac.local\nip_address: 192.168.4.12\nip_address: 192.168.4.77\n",
        ("/sbin/ifconfig", "-a"): "en0: inet 192.168.4.12 netmask 0xffffff00\n",
    }

    def runner(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, outputs[tuple(args)], "")

    assert detect_identity(runner=runner, platform="darwin")["mdns_status"] == "conflict"
