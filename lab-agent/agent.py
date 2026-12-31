"""Run LabNexus read-only diagnostics once or periodically."""

import argparse
import json
import logging
import platform
import random
import socket
import ssl
import time
import os
import tempfile
from pathlib import Path
import httpx

from checks import collect_diagnostics
from advanced import collect_advanced
from client import LabNexusClient
from config import load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("labnexus-agent")
_AGENT_LOCK_HANDLE = None


def configure_extended_monitoring(config_path):
    """Interactive local opt-in only; never collects or transmits data."""
    if not os.isatty(0):
        raise ValueError("Run this option in an interactive terminal on the device.")
    path = Path(config_path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise ValueError("Select the existing private agent configuration file.")
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict):
        raise ValueError("The agent configuration must be a JSON object.")
    if values.get("runtime_mode") == "cloud":
        from credential_store import require_private_cloud_config
        require_private_cloud_config(path)
    print("Extended monitoring reports installed software and Python package names/versions,")
    print("process names, window presence and focused application when available, plus hardware metadata.")
    print("It does not collect window titles, contents, screenshots or command lines.")
    choice = input("With the device owner's permission, type ENABLE or DISABLE (Enter cancels): ").strip()
    if choice not in {"ENABLE", "DISABLE"}:
        print("No configuration changed.")
        return
    values["extended_monitoring_enabled"] = choice == "ENABLE"
    if values.get("runtime_mode") == "cloud" and choice == "DISABLE":
        values["application_icons_enabled"] = False
    descriptor, temporary = tempfile.mkstemp(prefix=".agent-config-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(values, output, indent=2)
            output.write("\n")
        os.replace(temporary, path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise
    print("Configuration saved. Restart the existing agent to apply it.")


def configure_application_icons(config_path):
    """Separate device-owner consent for transmitting application artwork."""
    if not os.isatty(0):
        raise ValueError("Run this option in an interactive terminal on the device.")
    path = Path(config_path).expanduser()
    if path.is_symlink() or not path.is_file():
        raise ValueError("Select the existing private agent configuration file.")
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, dict):
        raise ValueError("Invalid agent configuration.")
    if values.get("runtime_mode") == "cloud":
        from credential_store import require_private_cloud_config
        require_private_cloud_config(path)
    print("Application icons will be sent to your LabNexus server with installed software names.")
    print("Confirm device-owner permission and permission to use the application artwork first.")
    choice = input("Type ENABLE or DISABLE (Enter cancels): ").strip()
    if choice not in {"ENABLE", "DISABLE"}:
        print("No configuration changed.")
        return
    if values.get("runtime_mode") == "cloud" and choice == "ENABLE" and not values.get("extended_monitoring_enabled"):
        raise ValueError("Enable extended monitoring first with device-owner permission.")
    values["application_icons_enabled"] = choice == "ENABLE"
    descriptor, temporary = tempfile.mkstemp(prefix=".agent-config-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            json.dump(values, output, indent=2)
            output.write("\n")
        os.replace(temporary, path)
    except Exception:
        Path(temporary).unlink(missing_ok=True)
        raise
    print("Configuration saved. Restart the existing agent to apply it.")


def connection_failure_category(error):
    """Classify failures without logging URLs, credentials, or response bodies."""
    current = error
    seen = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ssl.SSLError):
            return "TLS identity or trust verification failed; credentials were not sent to an unverified server"
        current = current.__cause__ or current.__context__
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status in {401, 403}:
            return "server rejected the saved device credential or agent access"
        if status >= 500:
            return "LabNexus server is temporarily unavailable"
        return "LabNexus rejected the agent request"
    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return "connection timed out while LabNexus or the network was unavailable"
    if isinstance(error, (httpx.ConnectError, httpx.NetworkError, socket.gaierror)):
        return "server name could not be resolved or the network/server is unavailable"
    return f"agent operation failed ({type(error).__name__})"


def retry_delay(failures, check_interval_seconds):
    """Bounded exponential retry delay; normal cadence resumes on success."""
    exponent = min(max(int(failures), 1), 5)
    return min(check_interval_seconds, 2 ** exponent)


def cloud_failure_is_permanent(error):
    """Stop rather than repeatedly sending credentials to an invalid endpoint."""
    current, seen = error, set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ssl.SSLError):
            return True
        current = current.__cause__ or current.__context__
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code not in {408, 425, 429, 500, 502, 503, 504}
    return not isinstance(error, (httpx.TransportError, TimeoutError, socket.gaierror))


def cloud_retry_delay(failures, check_interval_seconds, error=None):
    # Exponential bound with jitter; a rate-limit response is honored
    # without an uncontrolled sleep or a rapid retry storm.
    base = min(240, max(2, 2 ** min(max(int(failures), 1), 8)))
    floor = 0
    if isinstance(error, httpx.HTTPStatusError) and error.response.status_code == 429:
        try:
            floor = min(300, max(0, int(error.response.headers.get("Retry-After", "60"))))
        except ValueError:
            floor = 60
    return min(300, max(floor, base + random.uniform(0, base / 4)))


def _acquire_instance_lock(config_path):
    """Prevent duplicate reporting processes for one local device configuration."""
    global _AGENT_LOCK_HANDLE
    lock_path = Path(config_path).expanduser().resolve().parent / ".labnexus-agent.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0, 2)
            if handle.tell() == 0:
                handle.write(b"\0"); handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (OSError, BlockingIOError):
        handle.close()
        return False
    _AGENT_LOCK_HANDLE = handle
    return True


def collect_application_icons(advanced, enabled, client, system):
    """Attach only confirmed uploads; report bounded, non-sensitive Windows outcomes."""
    if not advanced:
        return
    state = "disabled"
    if enabled:
        state = "extraction_failed"
        try:
            from application_icons import attach_icons
            stats = {}
            blobs = attach_icons(advanced["software"], advanced["activity"], system, stats=stats)
            if system == "Windows":
                logger.info("Icon sources unresolved=%d ambiguous=%d conflicts=%d unsupported=%d extraction_failures=%d",
                            stats.get("unresolved", 0), stats.get("ambiguous", 0), stats.get("conflicts", 0),
                            stats.get("unsupported", 0), stats.get("extraction_failures", 0))
            state = "upload_failed"
            confirmed = client.sync_icons(blobs)
            for item in advanced["software"] + advanced["activity"]:
                if item.get("icon_sha256") not in confirmed:
                    item.pop("icon_sha256", None)
            desktops = [item for item in advanced["software"] if item["category"] == "desktop"]
            count = sum(bool(item.get("icon_sha256")) for item in desktops)
            state = ("extraction_failed" if stats.get("matched") and not blobs else
                     "available" if desktops and count == len(desktops) else
                     "partial" if any(item.get("icon_sha256") for item in advanced["software"] + advanced["activity"]) else "no_icons")
        except Exception as error:
            for item in advanced["software"] + advanced["activity"]:
                item.pop("icon_sha256", None)
            logger.warning("Optional application icons unavailable (%s); basic reporting continues.", type(error).__name__)
    if system == "Windows":
        desktops = [item for item in advanced["software"] if item["category"] == "desktop"]
        advanced["icon_collection"] = {
            "state": state, "desktop_total": len(desktops),
            "desktop_with_icons": sum(bool(item.get("icon_sha256")) for item in desktops),
            "activity_with_icons": sum(bool(item.get("icon_sha256")) for item in advanced["activity"]),
        }


def _local_control(config_path, action):
    """Ask only the lock holder in this installation to exit. Never signal a PID."""
    if _acquire_instance_lock(config_path):
        print("Agent stopped.")
        return 0
    if action == "status":
        print("Agent lock held.")
        return 3
    request = Path(config_path).resolve().parent / ".stop-request"
    try:
        with request.open("xb"):
            pass
    except FileExistsError:
        pass
    for _ in range(180):
        time.sleep(0.5)
        if _acquire_instance_lock(config_path):
            request.unlink(missing_ok=True)
            print("Agent stopped.")
            return 0
    print("Stop not confirmed. Leave the installation in place.")
    return 1


def _wait_for_stop(request, seconds):
    deadline = time.monotonic() + seconds
    while True:
        if request.exists():
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(remaining, 1))


def main():
    parser = argparse.ArgumentParser(description="Read-only LabNexus PC monitoring agent")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--configure-extended-monitoring", action="store_true")
    parser.add_argument("--configure-application-icons", action="store_true")
    parser.add_argument("--local-control", choices=["status", "stop"])
    args = parser.parse_args()
    if args.local_control:
        raise SystemExit(_local_control(args.config, args.local_control))
    if args.configure_application_icons:
        try:
            configure_application_icons(args.config)
        except (OSError, ValueError, EOFError):
            parser.error("Could not update the existing private configuration. Check the file and terminal.")
        return
    if args.configure_extended_monitoring:
        try:
            configure_extended_monitoring(args.config)
        except (OSError, ValueError, EOFError):
            parser.error("Could not update the existing private configuration. Check the file and terminal.")
        return
    try:
        config = load_config(args.config)
        client = LabNexusClient(config)
    except (OSError, ValueError, TypeError):
        logger.error("Agent configuration or TLS trust is invalid. No monitoring data was sent.")
        return
    if not args.dry_run and not _acquire_instance_lock(args.config):
        logger.info("An agent is already running for this device configuration; no duplicate was started.")
        return
    request = Path(args.config).resolve().parent / ".stop-request"
    if config.runtime_mode == "local" and not args.dry_run:
        request.unlink(missing_ok=True)
    failures = 0
    while True:
        failure = None
        os_info, diagnostics = collect_diagnostics(config)
        if args.dry_run:
            print("DRY RUN — NOT SENT; sample output is local to this device:")
            print(json.dumps({"computer_code": config.computer_code, "operating_system": os_info, "diagnostics": diagnostics}, indent=2))
            return
        try:
            if not config.agent_token:
                # Enrollment itself is retried after transient transport errors.
                # The one-use grant is not replaced or automatically reissued.
                config = client.ensure_enrolled(args.config)
                client = LabNexusClient(config)
            hostname = socket.gethostname() if config.report_hostname else None
            if config.runtime_mode == "cloud":
                client.prepare_cloud_icons(os_info, hostname)
            else:
                heartbeat = client.send_heartbeat(os_info, hostname)
            advanced = None
            try:
                advanced = collect_advanced(config)
                collect_application_icons(advanced, config.application_icons_enabled, client, platform.system())
            except Exception as error:
                logger.warning("Extended monitoring unavailable (%s); basic diagnostics will continue.", type(error).__name__)
            if config.runtime_mode == "cloud":
                report = client.send_cloud_report(os_info, diagnostics, advanced, hostname)
                logger.info("Cloud monitoring report acknowledged.")
            else:
                report = client.send_diagnostics(diagnostics, advanced, config.extended_monitoring_enabled)
                logger.info("Sent %s checks for %s (server status: %s)", report["accepted"], heartbeat["pc_code"], report["status"])
            failures = 0
        except Exception as error:
            failures += 1
            category = connection_failure_category(error)
            logger.warning("Monitoring connection issue: %s. Credential and diagnostic contents are not logged.", category)
            if config.runtime_mode == "cloud":
                if cloud_failure_is_permanent(error):
                    logger.error("Cloud agent stopped; verify the authorized endpoint or request a fresh setup from staff.")
                    return  # Do not trigger endless service restart-on-failure.
                failure = error
        if args.once:
            return
        if config.runtime_mode == "cloud" and failures:
            time.sleep(cloud_retry_delay(failures, config.check_interval_seconds, failure))
        else:
            delay = retry_delay(failures, config.check_interval_seconds) if failures else config.check_interval_seconds
            wait = delay + random.uniform(0, min(1.0, delay / 20))
            if config.runtime_mode == "local":
                if _wait_for_stop(request, wait):
                    return
            else:
                time.sleep(wait)


if __name__ == "__main__":
    main()
