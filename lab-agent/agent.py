"""Run LabNexus read-only diagnostics once or periodically."""

import argparse
import json
import logging
import platform
import random
import socket
import time

from checks import collect_diagnostics
from client import LabNexusClient
from config import load_config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("labnexus-agent")


def main():
    parser = argparse.ArgumentParser(description="Read-only LabNexus PC monitoring agent")
    parser.add_argument("--config", default="config.json")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    config = load_config(args.config)
    client = LabNexusClient(config)
    failures = 0
    while True:
        os_info, diagnostics = collect_diagnostics(config)
        if args.dry_run:
            print("DRY RUN — NOT SENT; sample output is local to this device:")
            print(json.dumps({"computer_code": config.computer_code, "operating_system": os_info, "diagnostics": diagnostics}, indent=2))
            return
        try:
            heartbeat = client.send_heartbeat(os_info, socket.gethostname() if config.report_hostname else None)
            report = client.send_diagnostics(diagnostics)
            logger.info("Sent %s checks for %s (server status: %s)", report["accepted"], heartbeat["pc_code"], report["status"])
            failures = 0
        except Exception as error:
            failures += 1
            logger.warning("Monitoring upload failed (%s); credentials and diagnostic contents are not logged.", type(error).__name__)
        if args.once:
            return
        delay = min(config.check_interval_seconds, 2 ** min(failures, 5)) if failures else config.check_interval_seconds
        time.sleep(delay + random.uniform(0, min(1.0, delay / 20)))


if __name__ == "__main__":
    main()
