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
from pathlib import Path
import httpx

from checks import collect_diagnostics
from client import LabNexusClient
from config import load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("labnexus-agent")
_AGENT_LOCK_HANDLE = None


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


def main():
    parser = argparse.ArgumentParser(description="Read-only LabNexus PC monitoring agent")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    config = load_config(args.config)
    if not args.dry_run and not _acquire_instance_lock(args.config):
        logger.info("An agent is already running for this device configuration; no duplicate was started.")
        return
    client = LabNexusClient(config)
    failures = 0
    while True:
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
            heartbeat = client.send_heartbeat(os_info, socket.gethostname() if config.report_hostname else None)
            report = client.send_diagnostics(diagnostics)
            logger.info("Sent %s checks for %s (server status: %s)", report["accepted"], heartbeat["pc_code"], report["status"])
            failures = 0
        except Exception as error:
            failures += 1
            category = connection_failure_category(error)
            logger.warning("Monitoring connection issue: %s. Credential and diagnostic contents are not logged.", category)
        if args.once:
            return
        delay = retry_delay(failures, config.check_interval_seconds) if failures else config.check_interval_seconds
        time.sleep(delay + random.uniform(0, min(1.0, delay / 20)))


if __name__ == "__main__":
    main()
