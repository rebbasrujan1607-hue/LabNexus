#!/usr/bin/env python3
"""Detect and manage explicitly approved macOS Wi-Fi LAN profiles.

The SSID plus gateway hardware address is only a profile selector, never an
authentication decision. Agent identity remains protected by verified TLS and
the existing per-device credential.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time


_MAC = re.compile(r"\bat\s+((?:[0-9a-fA-F]{1,2}:){5}[0-9a-fA-F]{1,2})(?=\s|$)", re.I)
_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")


class NetworkIdentityError(RuntimeError):
    pass


def _run(args: list[str], runner=subprocess.run) -> str:
    try:
        result = runner(args, capture_output=True, text=True, check=False, timeout=5)
    except subprocess.TimeoutExpired:
        raise NetworkIdentityError(f"{Path(args[0]).name} command timed out after 5 seconds") from None
    except OSError as error:
        raise NetworkIdentityError(f"{Path(args[0]).name} could not be executed ({type(error).__name__})") from None
    if result.returncode:
        stderr = re.sub(r"[\x00-\x1f\x7f]+", " ", (result.stderr or "")).strip()[:180]
        suffix = f"; stderr: {stderr}" if stderr else ""
        raise NetworkIdentityError(f"{Path(args[0]).name} exited {result.returncode}{suffix}")
    return result.stdout.strip()


def _optional_run(args: list[str], runner=subprocess.run) -> str:
    """Return empty for privacy-restricted/unsupported macOS queries."""
    try:
        result = runner(args, capture_output=True, text=True, check=False, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _field(output: str, name: str) -> str:
    match = re.search(rf"^\s*{re.escape(name)}\s*:\s*(.*?)\s*$", output, re.M | re.I)
    return match.group(1).strip() if match else ""


def _wifi_interfaces(ports: str) -> list[str]:
    interfaces: list[str] = []
    for block in re.split(r"\n\s*\n", ports):
        port = re.search(r"^\s*Hardware Port:\s*(.+?)\s*$", block, re.M)
        device = re.search(r"^\s*Device:\s*(\S+)\s*$", block, re.M)
        if port and device and "wi-fi" in port.group(1).lower():
            interfaces.append(device.group(1))
    return interfaces


def _normalize_mac(value: str) -> str:
    return ":".join(part.lower().zfill(2) for part in value.split(":"))


def _parse_gateway_arp(output: str, gateway: str, interface: str) -> tuple[str, str]:
    """Parse one complete ARP row for the requested address/interface."""
    gateway_rows = [line for line in output.splitlines() if re.search(
        rf"(?<![0-9.]){re.escape(gateway)}(?![0-9.])", line
    )]
    if not gateway_rows:
        return "", "ARP output did not contain an entry for the selected gateway"

    candidates: set[str] = set()
    saw_incomplete = False
    saw_wrong_interface = False
    for line in gateway_rows:
        if re.search(r"\bat\s+(?:\(incomplete\)|incomplete|<incomplete>)", line, re.I):
            saw_incomplete = True
            continue
        match = _MAC.search(line)
        if not match:
            continue
        on_interface = re.search(r"\bon\s+(\S+)", line, re.I)
        if on_interface and on_interface.group(1) != interface:
            saw_wrong_interface = True
            continue
        candidates.add(_normalize_mac(match.group(1)))

    if len(candidates) > 1:
        return "", "ARP returned conflicting complete gateway MAC entries"
    if candidates:
        return next(iter(candidates)), "parsed complete gateway entry"
    if saw_wrong_interface:
        return "", "ARP entry belongs to a different interface"
    if saw_incomplete:
        return "", "ARP gateway entry is incomplete"
    return "", "ARP gateway row has no valid six-octet hardware address"


def _read_gateway_mac(gateway: str, interface: str, runner=subprocess.run,
                      *, attempts: int = 3, delay: float = 0.3, sleeper=time.sleep,
                      diagnostics: dict | None = None) -> tuple[str, dict]:
    """Read the OS neighbor cache a few times to tolerate transient ARP state."""
    last_reason = "ARP did not return a gateway entry"
    last_exit: int | str = "not-run"
    last_stderr = ""
    for attempt in range(1, attempts + 1):
        try:
            result = runner(["/usr/sbin/arp", "-n", gateway], capture_output=True,
                            text=True, check=False, timeout=4)
        except subprocess.TimeoutExpired:
            last_exit = "timeout"
            last_reason = "ARP command timed out"
            last_stderr = ""
        except OSError as error:
            last_exit = "execution-error"
            last_reason = f"ARP executable could not be run ({type(error).__name__})"
            last_stderr = ""
        else:
            last_exit = result.returncode
            last_stderr = re.sub(r"[\x00-\x1f\x7f]+", " ", (result.stderr or "")).strip()[:180]
            if result.returncode == 0:
                mac, last_reason = _parse_gateway_arp(result.stdout or "", gateway, interface)
                if mac:
                    detail = {"attempts": attempt, "exit_code": 0, "parse": last_reason, "stderr": last_stderr}
                    if diagnostics is not None:
                        diagnostics.update(detail)
                    return mac, detail
            else:
                _untrusted_mac, parse_reason = _parse_gateway_arp(result.stdout or "", gateway, interface)
                last_reason = "ARP command returned a nonzero exit status"
                if parse_reason != "ARP output did not contain an entry for the selected gateway":
                    last_reason += f"; {parse_reason}"
        if attempt < attempts:
            sleeper(delay)
    detail = {"attempts": attempts, "exit_code": last_exit, "parse": last_reason, "stderr": last_stderr}
    if diagnostics is not None:
        diagnostics.update(detail)
    suffix = f"; stderr: {last_stderr}" if last_stderr else ""
    raise NetworkIdentityError(
        f"the Wi-Fi gateway hardware address could not be identified after {attempts} ARP reads "
        f"(exit={last_exit}; {last_reason}{suffix})"
    )


def _usable_network_label(value: str) -> str:
    normalized = value.strip().strip('"').strip("'")
    if not normalized or normalized.lower() in {
        "(none)", "none", "null", "(null)", "unknown", "unavailable",
        "not associated", "not associated with an airport network", "<redacted>",
        "redacted", "<private>", "private", "(redacted)",
    }:
        return ""
    if normalized.startswith("<") and normalized.endswith(">"):
        return ""
    return normalized


def detect_identity(runner=subprocess.run, platform=sys.platform) -> dict[str, str]:
    if platform != "darwin":
        raise NetworkIdentityError("approved Wi-Fi profile detection is supported on macOS only")
    ports = _run(["/usr/sbin/networksetup", "-listallhardwareports"], runner)
    wifi_interfaces = _wifi_interfaces(ports)
    if not wifi_interfaces:
        raise NetworkIdentityError("macOS did not report a Wi-Fi interface")

    route = _run(["/sbin/route", "-n", "get", "default"], runner)
    route_interface = _field(route, "interface")
    gateway = _field(route, "gateway")
    if not route_interface or not gateway or route_interface not in wifi_interfaces:
        raise NetworkIdentityError("the active default route is not on an identified Wi-Fi interface")
    interface = route_interface

    # On current macOS releases this legacy query can claim there is no AirPort
    # association even while en0 carries the default route. Try it, then use
    # ipconfig's supported interface summary. A redacted value remains unknown.
    wifi = _optional_run(["/usr/sbin/networksetup", "-getairportnetwork", interface], runner)
    ssid = _usable_network_label(_field(wifi, "Current Wi-Fi Network"))
    summary = _optional_run(["/usr/sbin/ipconfig", "getsummary", interface], runner)
    if not ssid:
        ssid = _usable_network_label(_field(summary, "SSID"))
    bssid = _usable_network_label(_field(summary, "BSSID"))
    if any(char in ssid for char in "\t\r\n"):
        raise NetworkIdentityError("the active network name cannot be safely represented")
    if "\x1c" in ssid:
        raise NetworkIdentityError("the active network name cannot be safely represented")

    raw_address = _run(["/usr/sbin/ipconfig", "getifaddr", interface], runner)
    try:
        address = ipaddress.ip_address(raw_address)
    except ValueError:
        raise NetworkIdentityError("the Wi-Fi interface has no usable IPv4 address") from None
    if address.version != 4 or not address.is_private or address.is_loopback or address.is_link_local:
        raise NetworkIdentityError("the Wi-Fi interface does not have an eligible private IPv4 address")

    try:
        gateway_address = ipaddress.ip_address(gateway)
    except ValueError:
        raise NetworkIdentityError("the default route gateway is not a valid IP address") from None
    if gateway_address.version != 4 or not gateway_address.is_private:
        raise NetworkIdentityError("the default route gateway is not a private IPv4 address")
    gateway_mac, _arp_details = _read_gateway_mac(gateway, interface, runner)

    local_name = _run(["/usr/sbin/scutil", "--get", "LocalHostName"], runner)
    if not _HOST.fullmatch(local_name):
        raise NetworkIdentityError("the macOS local hostname is unavailable or invalid")
    server_hostname = f"{local_name.lower()}.local"
    mdns_status = "unavailable"
    try:
        resolved = _run(["/usr/bin/dscacheutil", "-q", "host", "-a", "name", server_hostname], runner)
        addresses = re.findall(r"^ip_address:\s*(\S+)", resolved, re.M)
        local_config = _run(["/sbin/ifconfig", "-a"], runner)
        local_addresses = set(re.findall(r"\binet\s+([0-9]+(?:\.[0-9]+){3})\b", local_config))
        if str(address) in addresses:
            mdns_status = "available" if set(addresses) <= local_addresses else "conflict"
    except NetworkIdentityError:
        pass

    return {
        "interface": interface,
        "address": str(address),
        "gateway": str(ipaddress.ip_address(gateway)),
        "ssid": ssid,
        "bssid": bssid,
        "gateway_mac": gateway_mac,
        "server_hostname": server_hostname,
        "mdns_status": mdns_status,
    }


def diagnose_network(runner=subprocess.run, platform=sys.platform,
                     profiles_path: str | Path | None = None,
                     temporary_path: str | Path | None = None) -> dict:
    """Collect read-only, stage-by-stage diagnostics without exposing SSIDs."""
    stages: list[dict[str, str]] = []
    identity: dict[str, str] = {}

    def add(name: str, status: str, detail: str) -> None:
        stages.append({"name": name, "status": status, "detail": detail})

    if platform != "darwin":
        for name in ("Hardware interface", "Default route", "Private IPv4", "Gateway address",
                     "ARP command", "Gateway MAC parsing", "SSID/BSSID", "Bonjour resolution"):
            add(name, "SKIP", "macOS network tools are not available on this platform")
        add("Permanent approval eligibility", "NO", "macOS Wi-Fi detection is unavailable")
        add("Temporary approval eligibility", "NO", "macOS Wi-Fi detection is unavailable")
        return {"stages": stages, "identity": identity, "ok": False}

    try:
        ports = _run(["/usr/sbin/networksetup", "-listallhardwareports"], runner)
        interfaces = _wifi_interfaces(ports)
        if interfaces:
            add("Hardware interface", "PASS", "Wi-Fi interface(s): " + ", ".join(interfaces))
        else:
            add("Hardware interface", "FAIL", "networksetup returned no Wi-Fi hardware port")
    except NetworkIdentityError as error:
        interfaces = []
        add("Hardware interface", "FAIL", str(error))

    try:
        route = _run(["/sbin/route", "-n", "get", "default"], runner)
        route_interface = _field(route, "interface")
        gateway = _field(route, "gateway")
        if route_interface and gateway:
            identity["interface"] = route_interface
            identity["gateway"] = gateway
            route_ok = route_interface in interfaces
            add("Default route", "PASS" if route_ok else "FAIL",
                f"route interface {route_interface}; gateway address present; " +
                ("route uses an identified Wi-Fi interface" if route_ok else "route is not on an identified Wi-Fi interface"))
        else:
            route_interface, gateway, route_ok = "", "", False
            add("Default route", "FAIL", "route output is missing the interface or gateway field")
    except NetworkIdentityError as error:
        route_interface, gateway, route_ok = "", "", False
        add("Default route", "FAIL", str(error))

    address_ok = False
    if route_interface:
        try:
            raw_address = _run(["/usr/sbin/ipconfig", "getifaddr", route_interface], runner)
            address = ipaddress.ip_address(raw_address)
            address_ok = address.version == 4 and address.is_private and not address.is_loopback and not address.is_link_local
            if address_ok:
                identity["address"] = str(address)
            add("Private IPv4", "PASS" if address_ok else "FAIL",
                f"valid private IPv4 on {route_interface}" if address_ok else "interface address is not an eligible private IPv4")
        except (NetworkIdentityError, ValueError) as error:
            add("Private IPv4", "FAIL", str(error) if isinstance(error, NetworkIdentityError) else "interface address is invalid")
    else:
        add("Private IPv4", "SKIP", "default-route interface is unavailable")

    gateway_ok = False
    try:
        gateway_address = ipaddress.ip_address(gateway) if gateway else None
        gateway_ok = bool(gateway_address and gateway_address.version == 4 and gateway_address.is_private)
        if gateway_ok:
            identity["gateway"] = str(gateway_address)
        add("Gateway address", "PASS" if gateway_ok else ("FAIL" if gateway else "SKIP"),
            "private IPv4 gateway parsed" if gateway_ok else ("default route gateway is not a private IPv4 address" if gateway else "route gateway is unavailable"))
    except ValueError:
        add("Gateway address", "FAIL", "default route gateway is not a valid IP address")

    ssid = bssid = ""
    if route_interface:
        wifi_result = _optional_run(["/usr/sbin/networksetup", "-getairportnetwork", route_interface], runner)
        summary = _optional_run(["/usr/sbin/ipconfig", "getsummary", route_interface], runner)
        ssid = _usable_network_label(_field(wifi_result, "Current Wi-Fi Network")) or _usable_network_label(_field(summary, "SSID"))
        bssid = _usable_network_label(_field(summary, "BSSID"))
        add("SSID/BSSID", "PASS" if ssid else "WARN",
            f"SSID {'available' if ssid else 'unavailable or redacted'}; BSSID {'available' if bssid else 'unavailable or redacted'}; raw values suppressed")
        identity["ssid"], identity["bssid"] = ssid, bssid
    else:
        add("SSID/BSSID", "SKIP", "Wi-Fi interface is unavailable")

    arp_detail: dict = {}
    mac = ""
    if route_ok and gateway_ok:
        try:
            mac, arp_detail = _read_gateway_mac(gateway, route_interface, runner, diagnostics=arp_detail)
            identity["gateway_mac"] = mac
            add("ARP command", "PASS", f"/usr/sbin/arp -n <gateway> exited 0 after {arp_detail['attempts']} attempt(s)")
            add("Gateway MAC parsing", "PASS", f"complete six-octet entry on {route_interface}; normalized address {mac}; ifscope suffix accepted")
        except NetworkIdentityError as error:
            command_status = "PASS" if isinstance(arp_detail.get("exit_code"), int) and arp_detail.get("exit_code") == 0 else "FAIL"
            add("ARP command", command_status,
                f"/usr/sbin/arp -n <gateway>; exit={arp_detail.get('exit_code', 'unknown')}; attempts={arp_detail.get('attempts', 0)}" +
                (f"; stderr={arp_detail['stderr']}" if arp_detail.get("stderr") else ""))
            add("Gateway MAC parsing", "FAIL", arp_detail.get("parse", str(error)))
    else:
        add("ARP command", "SKIP", "valid Wi-Fi default route and private gateway are required")
        add("Gateway MAC parsing", "SKIP", "ARP was not queried")

    mdns_status = "unavailable"
    hostname = ""
    if route_interface:
        try:
            local_name = _run(["/usr/sbin/scutil", "--get", "LocalHostName"], runner)
            if not _HOST.fullmatch(local_name):
                raise NetworkIdentityError("LocalHostName is invalid")
            hostname = f"{local_name.lower()}.local"
            resolved = _optional_run(["/usr/bin/dscacheutil", "-q", "host", "-a", "name", hostname], runner)
            resolved_addresses = re.findall(r"^ip_address:\s*(\S+)", resolved, re.M)
            local_config = _optional_run(["/sbin/ifconfig", "-a"], runner)
            local_addresses = set(re.findall(r"\binet\s+([0-9]+(?:\.[0-9]+){3})\b", local_config))
            if identity.get("address") in resolved_addresses:
                mdns_status = "available" if set(resolved_addresses) <= local_addresses else "conflict"
            detail = f"{hostname} resolves to this Mac" if mdns_status == "available" else (
                "hostname resolves to a conflicting address" if mdns_status == "conflict" else "hostname is unavailable or not verified")
            add("Bonjour resolution", "PASS" if mdns_status == "available" else "WARN", detail)
        except NetworkIdentityError as error:
            add("Bonjour resolution", "WARN", str(error))
    else:
        add("Bonjour resolution", "SKIP", "Wi-Fi interface is unavailable")
    identity["server_hostname"] = hostname
    identity["mdns_status"] = mdns_status

    base_ready = bool(route_ok and address_ok and gateway_ok and mac and hostname)
    permanent_eligible = base_ready and bool(ssid)
    temporary_eligible = base_ready and not ssid
    add("Permanent approval eligibility", "YES" if permanent_eligible else "NO",
        "SSID plus validated route/gateway identity are available; operator confirmation is still required" if permanent_eligible else
        ("SSID is unavailable/redacted; permanent approval is intentionally refused" if base_ready else "one or more required network identity stages failed"))
    add("Temporary approval eligibility", "YES" if temporary_eligible else "NO",
        "current interface/address/gateway tuple is valid; explicit operator confirmation and endpoint validation are still required" if temporary_eligible else
        ("SSID is visible; use a persistent profile" if base_ready else "one or more required network identity stages failed"))

    if profiles_path and identity.get("gateway_mac"):
        try:
            data = json.loads(Path(profiles_path).read_text(encoding="utf-8"))
            matched = any(item.get("ssid") == ssid and item.get("gateway_mac", "").lower() == mac.lower()
                          and item.get("server_hostname") == hostname for item in data.get("profiles", []))
            add("Saved persistent profile", "MATCH" if matched and data.get("enabled", True) else "NO MATCH",
                "a saved network selector matches" if matched and data.get("enabled", True) else "no enabled saved profile matches this connection")
        except (OSError, json.JSONDecodeError, AttributeError):
            add("Saved persistent profile", "UNAVAILABLE", "profile file is absent or cannot be safely read")
    if temporary_path:
        try:
            temporary = json.loads(Path(temporary_path).read_text(encoding="utf-8"))
            same = all(temporary.get(key) == identity.get(key) for key in ("interface", "address", "gateway", "server_hostname"))
            same = same and temporary.get("gateway_mac", "").lower() == mac.lower()
            unexpired = float(temporary.get("expires_at", 0)) > time.time()
            add("Saved temporary approval", "MATCH" if same and unexpired else "NO MATCH",
                "temporary lease matches and is unexpired" if same and unexpired else "no current temporary lease matches this connection")
        except (OSError, json.JSONDecodeError, TypeError, ValueError, AttributeError):
            add("Saved temporary approval", "NO MATCH", "no readable temporary lease matches this connection")

    ok = base_ready
    return {"stages": stages, "identity": identity, "ok": ok}


def read_profiles(path: str | Path) -> dict:
    file_path = Path(path)
    if not file_path.exists():
        return {"schema_version": 2, "enabled": True, "profiles": []}
    if file_path.is_symlink():
        raise NetworkIdentityError("saved network profiles are a symbolic link")
    try:
        metadata = file_path.stat()
        if metadata.st_uid != os.getuid():
            raise NetworkIdentityError("saved network profiles are owned by another user")
        if metadata.st_mode & 0o077:
            os.chmod(file_path, 0o600)
    except OSError:
        raise NetworkIdentityError("saved network profile permissions could not be secured") from None
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise NetworkIdentityError("saved network profiles could not be read") from None
    if data.get("schema_version") != 2 or not isinstance(data.get("profiles"), list):
        raise NetworkIdentityError("saved LAN configuration uses the legacy single-address format; approve each network again")
    return data


def _atomic_private_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".network-profile-", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        os.replace(temporary, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def approve_profile(path: str | Path, name: str, identity: dict | None = None,
                    server_host: str | None = None, runner=subprocess.run,
                    expected: dict | None = None) -> dict:
    name = name.strip()
    if not name or len(name) > 64 or any(char in name for char in "\t\r\n"):
        raise NetworkIdentityError("profile name must contain 1 to 64 printable characters")
    current = identity or detect_identity(runner=runner)
    _ensure_same_observed_connection(current, expected)
    if not current.get("ssid"):
        raise NetworkIdentityError("macOS did not expose the Wi-Fi name; use explicit temporary approval instead of saving a permanent profile")
    selected_host = (server_host or current["server_hostname"]).strip().lower().rstrip(".")
    if selected_host not in {current["server_hostname"], current["address"]}:
        raise NetworkIdentityError("agent endpoint must be the detected Bonjour hostname or the current private IP fallback")
    if selected_host == current["server_hostname"] and current.get("mdns_status") != "available":
        raise NetworkIdentityError("the Bonjour hostname does not resolve to this Mac; select the explicit current-IP fallback")
    target = Path(path)
    try:
        data = read_profiles(target)
    except NetworkIdentityError as error:
        if "legacy single-address format" not in str(error):
            raise
        data = {"schema_version": 2, "enabled": True, "profiles": []}
    profile = {
        "name": name,
        "ssid": current["ssid"],
        "gateway_mac": current["gateway_mac"].lower(),
        "server_hostname": current["server_hostname"],
        "server_host": selected_host,
    }
    data["enabled"] = True
    profiles = data["profiles"]
    for index, existing in enumerate(profiles):
        if existing.get("ssid") == profile["ssid"] and existing.get("gateway_mac", "").lower() == profile["gateway_mac"]:
            profiles[index] = profile
            break
    else:
        profiles.append(profile)
    _atomic_private_json(target, data)
    return profile


def match_profile(path: str | Path, identity: dict | None = None, runner=subprocess.run,
                  *, validate_endpoint: bool = True) -> tuple[dict, dict]:
    current = identity or detect_identity(runner=runner)
    data = read_profiles(path)
    if data.get("enabled") is False:
        raise NetworkIdentityError("secure LAN monitoring was explicitly disabled")
    for profile in data["profiles"]:
        if (profile.get("ssid") == current["ssid"]
                and profile.get("gateway_mac", "").lower() == current["gateway_mac"].lower()):
            if profile.get("server_hostname") != current["server_hostname"]:
                raise NetworkIdentityError("the Mac local hostname changed since this network profile was approved")
            if validate_endpoint and profile.get("server_host") == current["server_hostname"] and current.get("mdns_status") != "available":
                raise NetworkIdentityError("the approved Bonjour endpoint cannot currently be resolved; approve the network with the current-IP fallback")
            if profile.get("server_host") not in {current["server_hostname"], current["address"]}:
                raise NetworkIdentityError("the saved agent endpoint is invalid; approve this network again")
            return profile, current
    raise NetworkIdentityError("the current Wi-Fi identity does not match an explicitly approved profile")


def _ensure_same_observed_connection(current: dict, expected: dict | None) -> None:
    if expected is None:
        return
    for key in ("interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname"):
        left = str(current.get(key, "")).lower() if key == "gateway_mac" else str(current.get(key, ""))
        right = str(expected.get(key, "")).lower() if key == "gateway_mac" else str(expected.get(key, ""))
        if left != right:
            raise NetworkIdentityError("the network changed after it was displayed; no approval was saved")


def _read_temporary_approval(path: str | Path) -> dict:
    file_path = Path(path)
    if file_path.is_symlink() or not file_path.is_file():
        raise NetworkIdentityError("there is no temporary network approval")
    try:
        metadata = file_path.stat()
        if metadata.st_uid != os.getuid():
            raise NetworkIdentityError("temporary network approval is owned by another user")
        if metadata.st_mode & 0o077:
            os.chmod(file_path, 0o600)
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except NetworkIdentityError:
        raise
    except (OSError, json.JSONDecodeError):
        raise NetworkIdentityError("temporary network approval could not be read securely") from None
    if data.get("schema_version") != 1 or data.get("approval_type") != "temporary":
        raise NetworkIdentityError("temporary network approval has an unsupported format")
    return data


def approve_temporary(path: str | Path, name: str, identity: dict | None = None,
                      server_host: str | None = None, *, now: float | None = None,
                      expected: dict | None = None) -> dict:
    """Create a short-lived, exact-connection operator approval.

    It is not a permanent profile. Interface, local IPv4, gateway address and
    gateway MAC all have to remain the same, and the launcher removes this
    lease when services stop or the runtime watcher observes a change.
    """
    current = identity or detect_identity()
    _ensure_same_observed_connection(current, expected)
    name = name.strip()
    if not name or len(name) > 64 or any(char in name for char in "\t\r\n"):
        raise NetworkIdentityError("temporary approval label must contain 1 to 64 printable characters")
    if current.get("ssid"):
        raise NetworkIdentityError("a visible SSID is available; use the persistent approved-profile workflow")
    for key in ("interface", "address", "gateway", "gateway_mac", "server_hostname"):
        if not current.get(key):
            raise NetworkIdentityError(f"temporary approval requires the current {key.replace('_', ' ')}")
    try:
        ipaddress.IPv4Address(current["address"])
        ipaddress.IPv4Address(current["gateway"])
    except ipaddress.AddressValueError:
        raise NetworkIdentityError("temporary approval requires a valid current private IPv4 and gateway") from None
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", current["gateway_mac"].lower()):
        raise NetworkIdentityError("temporary approval requires a valid gateway hardware address")
    selected_host = (server_host or current["server_hostname"]).strip().lower().rstrip(".")
    if selected_host not in {current["server_hostname"], current["address"]}:
        raise NetworkIdentityError("agent endpoint must be the detected Bonjour hostname or current private IP")
    if selected_host == current["server_hostname"] and current.get("mdns_status") != "available":
        raise NetworkIdentityError("the Bonjour hostname is not verified; choose the explicit current-IP fallback")
    created = time.time() if now is None else now
    approval = {
        "schema_version": 1,
        "approval_type": "temporary",
        "name": name,
        "interface": current["interface"],
        "address": current["address"],
        "gateway": current["gateway"],
        "gateway_mac": current["gateway_mac"].lower(),
        "server_hostname": current["server_hostname"],
        "server_host": selected_host,
        "created_at": created,
        "expires_at": created + 12 * 60 * 60,
    }
    _atomic_private_json(Path(path), approval)
    marker = Path(str(path) + ".invalidated")
    try:
        marker.unlink()
    except FileNotFoundError:
        pass
    return approval


def match_temporary(path: str | Path, identity: dict | None = None,
                    *, now: float | None = None, invalidate: bool = True,
                    validate_endpoint: bool = True) -> tuple[dict, dict]:
    current = identity or detect_identity()
    approval = _read_temporary_approval(path)
    current_time = time.time() if now is None else now
    try:
        expires_at = float(approval.get("expires_at", 0))
    except (TypeError, ValueError):
        raise NetworkIdentityError("temporary network approval has an invalid expiration") from None
    matches = all(approval.get(key) == current.get(key) for key in (
        "interface", "address", "gateway", "server_hostname"
    )) and approval.get("gateway_mac", "").lower() == current.get("gateway_mac", "").lower()
    if current_time >= expires_at:
        if invalidate:
            Path(path).unlink(missing_ok=True)
        raise NetworkIdentityError("temporary network approval expired; approve this connection again")
    if not matches:
        if invalidate:
            Path(path).unlink(missing_ok=True)
        raise NetworkIdentityError("the network connection changed since temporary approval; remote listening was denied")
    if validate_endpoint:
        host = approval.get("server_host")
        if host == approval.get("server_hostname") and current.get("mdns_status") != "available":
            raise NetworkIdentityError("the approved Bonjour endpoint is unavailable; reapprove using the current-IP fallback")
        if host != approval.get("server_hostname") and host != current.get("address"):
            raise NetworkIdentityError("the saved temporary agent endpoint is invalid")
    return approval, current


def _backend_command_matches(pid: int, root: str, runner=subprocess.run) -> bool:
    try:
        result = runner(["/bin/ps", "-p", str(pid), "-o", "command="], capture_output=True,
                        text=True, check=False, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return False
    command = result.stdout.strip() if result.returncode == 0 else ""
    return bool("uvicorn" in command and "app.main:app" in command
                and "--app-dir" in command and str(Path(root) / "backend") in command)


def check_temporary_runtime(path: str | Path, pid: int, root: str,
                            *, identity: dict | None = None, now: float | None = None,
                            runner=subprocess.run, killer=os.kill) -> bool:
    """Keep a temporary LAN lease bound to one live interface/address tuple."""
    try:
        match_temporary(path, identity=identity, now=now, validate_endpoint=False)
    except NetworkIdentityError as error:
        approval_path = Path(path)
        try:
            approval_path.unlink(missing_ok=True)
        except OSError:
            pass
        marker = Path(str(path) + ".invalidated")
        try:
            marker.write_text("Temporary network approval expired or the active network changed.\n", encoding="utf-8")
            os.chmod(marker, 0o600)
        except OSError:
            pass
        if _backend_command_matches(pid, root, runner=runner):
            try:
                killer(pid, 15)
            except OSError:
                pass
        print(f"Temporary LAN approval invalidated: {error}", file=sys.stderr)
        return False
    return True


def check_persistent_runtime(path: str | Path, pid: int, root: str, baseline: dict,
                             *, identity: dict | None = None, runner=subprocess.run,
                             killer=os.kill) -> bool:
    try:
        profile, current = match_profile(path, identity=identity, validate_endpoint=False)
        expected = {
            "interface": baseline["interface"],
            "address": baseline["address"],
            "gateway": baseline["gateway"],
            "gateway_mac": baseline["gateway_mac"].lower(),
            "ssid": baseline["ssid"],
            "server_hostname": baseline["server_hostname"],
        }
        actual = {key: current.get(key, "") for key in expected}
        actual["gateway_mac"] = actual["gateway_mac"].lower()
        if profile.get("name") == baseline["profile_name"] and actual == expected:
            return True
        raise NetworkIdentityError("the active persistent Wi-Fi connection or bound DHCP address changed")
    except (NetworkIdentityError, KeyError) as error:
        marker = Path(str(path) + ".invalidated")
        try:
            marker.write_text("The approved network or bound address changed; the TLS listener was stopped. Restart LabNexus to revalidate the profile.\n", encoding="utf-8")
            os.chmod(marker, 0o600)
        except OSError:
            pass
        if _backend_command_matches(pid, root, runner=runner):
            try:
                killer(pid, 15)
            except OSError:
                pass
        print(f"Persistent LAN listener invalidated: {error}", file=sys.stderr)
        return False


def watch_persistent(path: str | Path, pid: int, root: str, baseline: dict,
                     *, interval: float = 3.0) -> int:
    if not _backend_command_matches(pid, root):
        print("LAN network guard refused to monitor an unverified LabNexus backend process.", file=sys.stderr)
        return 2
    def close_backend(_signum, _frame):
        if _backend_command_matches(pid, root):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, close_backend)
    signal.signal(signal.SIGINT, close_backend)
    while True:
        try:
            if not check_persistent_runtime(path, pid, root, baseline):
                return 1
            time.sleep(interval)
        except Exception as error:
            print(f"Persistent LAN guard failed closed ({type(error).__name__}).", file=sys.stderr)
            close_backend(signal.SIGTERM, None)


def watch_temporary(path: str | Path, pid: int, root: str, *, interval: float = 3.0) -> int:
    if not _backend_command_matches(pid, root):
        print("Temporary LAN guard refused to monitor an unverified LabNexus backend process.", file=sys.stderr)
        return 2
    def close_backend(_signum, _frame):
        if _backend_command_matches(pid, root):
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, close_backend)
    signal.signal(signal.SIGINT, close_backend)
    while True:
        try:
            if not check_temporary_runtime(path, pid, root):
                return 1
            time.sleep(interval)
        except Exception as error:
            print(f"Temporary LAN guard failed closed ({type(error).__name__}).", file=sys.stderr)
            close_backend(signal.SIGTERM, None)


def disable_profiles(path: str | Path) -> None:
    target = Path(path)
    data = read_profiles(target)
    data["enabled"] = False
    _atomic_private_json(target, data)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("detect")
    diagnostic = subparsers.add_parser("diagnose", help="read-only network detection diagnostics")
    diagnostic.add_argument("--profiles")
    diagnostic.add_argument("--temporary")
    match = subparsers.add_parser("match")
    match.add_argument("profiles")
    approve = subparsers.add_parser("approve")
    approve.add_argument("profiles")
    approve.add_argument("name")
    approve.add_argument("server_host", nargs="?")
    approve.add_argument("--expected", nargs=6, metavar=("INTERFACE", "ADDRESS", "GATEWAY", "GATEWAY_MAC", "SSID", "HOSTNAME"))
    temporary = subparsers.add_parser("approve-temporary")
    temporary.add_argument("path")
    temporary.add_argument("name")
    temporary.add_argument("server_host")
    temporary.add_argument("--expected", nargs=6, metavar=("INTERFACE", "ADDRESS", "GATEWAY", "GATEWAY_MAC", "SSID", "HOSTNAME"), required=True)
    temporary_match = subparsers.add_parser("match-temporary")
    temporary_match.add_argument("path")
    watch = subparsers.add_parser("watch-temporary")
    watch.add_argument("path")
    watch.add_argument("pid", type=int)
    watch.add_argument("root")
    watch_profile = subparsers.add_parser("watch-profile")
    watch_profile.add_argument("path")
    watch_profile.add_argument("pid", type=int)
    watch_profile.add_argument("root")
    watch_profile.add_argument("interface")
    watch_profile.add_argument("address")
    watch_profile.add_argument("gateway")
    watch_profile.add_argument("gateway_mac")
    watch_profile.add_argument("ssid")
    watch_profile.add_argument("server_hostname")
    watch_profile.add_argument("profile_name")
    disable = subparsers.add_parser("disable")
    disable.add_argument("profiles")
    listing = subparsers.add_parser("list")
    listing.add_argument("profiles")
    args = parser.parse_args(argv)
    try:
        if args.command == "detect":
            value = detect_identity()
            print("\x1c".join(value.get(key, "") for key in ("interface", "address", "gateway", "gateway_mac", "ssid", "bssid", "server_hostname", "mdns_status")))
        elif args.command == "diagnose":
            report = diagnose_network(profiles_path=args.profiles, temporary_path=args.temporary)
            print("LabNexus macOS LAN detection (read-only; SSID/BSSID values suppressed)")
            for stage in report["stages"]:
                print(f"{stage['status']}: {stage['name']} — {stage['detail']}")
            if not report["ok"]:
                print("Overall: network identity is incomplete; LAN approval is unavailable and startup must remain local-only.")
                return 1
            print("Overall: network identity is sufficient to offer the appropriate explicit approval flow; no approval or configuration was changed.")
        elif args.command == "match":
            profile, current = match_profile(args.profiles)
            print("\x1c".join((profile["name"], current["interface"], current["address"], current["gateway"], current["gateway_mac"], current["ssid"], profile["server_host"], current["server_hostname"], current["mdns_status"])))
        elif args.command == "approve":
            keys = ("interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname")
            expected = dict(zip(keys, args.expected)) if args.expected else None
            profile = approve_profile(args.profiles, args.name, server_host=args.server_host, expected=expected)
            print(f"Approved profile '{profile['name']}' for the currently connected Wi-Fi identity.")
        elif args.command == "approve-temporary":
            keys = ("interface", "address", "gateway", "gateway_mac", "ssid", "server_hostname")
            profile = approve_temporary(args.path, args.name, server_host=args.server_host,
                                        expected=dict(zip(keys, args.expected)))
            print(f"Created a temporary approval for '{profile['name']}'. It expires after 12 hours or when the connection changes.")
        elif args.command == "match-temporary":
            approval, current = match_temporary(args.path)
            print("\x1c".join((approval["name"], current["interface"], current["address"], current["gateway"], current["gateway_mac"], "", approval["server_host"], current["server_hostname"], current["mdns_status"])))
        elif args.command == "watch-temporary":
            return watch_temporary(args.path, args.pid, args.root)
        elif args.command == "watch-profile":
            baseline = {"interface": args.interface, "address": args.address, "gateway": args.gateway,
                        "gateway_mac": args.gateway_mac, "ssid": args.ssid,
                        "server_hostname": args.server_hostname, "profile_name": args.profile_name}
            return watch_persistent(args.path, args.pid, args.root, baseline)
        elif args.command == "disable":
            disable_profiles(args.profiles)
            print("Secure LAN monitoring disabled; approved profiles and TLS trust material were retained.")
        else:
            data = read_profiles(args.profiles)
            print("enabled" if data.get("enabled", True) else "disabled")
            for profile in data["profiles"]:
                print(profile.get("name", "Unnamed"))
    except NetworkIdentityError as error:
        print(f"Network profile unavailable: {error}.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
