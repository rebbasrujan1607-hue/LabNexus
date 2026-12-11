"""Authenticated client for local LabNexus monitoring endpoints."""

from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile

import httpx

from config import AgentConfig


class LabNexusClient:
    def __init__(self, config: AgentConfig):
        self.config = config
        self.verify = config.ca_bundle or True

    def ensure_enrolled(self, config_path):
        """Exchange an expiring one-use enrollment grant once and persist its device credential."""
        if self.config.agent_token:
            return self.config
        if not self.config.enrollment_token:
            raise ValueError("No device credential or enrollment code is configured.")
        with httpx.Client(timeout=self.config.request_timeout_seconds, verify=self.verify) as client:
            response = client.post(
                self.config.server_url.rstrip("/") + "/api/agent/enroll",
                json={"enrollment_token": self.config.enrollment_token},
            )
            response.raise_for_status()
            device_token = response.json().get("agent_token")
        if not isinstance(device_token, str) or len(device_token) < 32:
            raise ValueError("The LabNexus enrollment response was invalid; no credential was saved.")

        destination = Path(config_path).expanduser().resolve()
        values = json.loads(destination.read_text(encoding="utf-8"))
        values.pop("enrollment_token", None)
        values["agent_token"] = device_token
        values["ca_bundle"] = self.config.ca_bundle
        destination.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".labnexus-agent-", dir=destination.parent)
        try:
            if os.name != "nt":
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(values, output, indent=2)
                output.write("\n")
            os.replace(temporary, destination)
            if os.name != "nt":
                os.chmod(destination, 0o600)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise
        self.config = replace(self.config, agent_token=device_token, enrollment_token=None)
        return self.config

    def _post(self, path, payload):
        if not self.config.agent_token:
            raise ValueError("LABNEXUS_AGENT_TOKEN is not configured; no data was sent.")
        with httpx.Client(timeout=self.config.request_timeout_seconds, verify=self.verify) as client:
            response = client.post(self.config.server_url.rstrip("/") + path, json=payload,
                                   headers={"Authorization": f"Bearer {self.config.agent_token}"})
            response.raise_for_status()
            return response.json()

    def send_heartbeat(self, os_info, hostname=None):
        system = f"{os_info['name']} {os_info['version']} ({os_info['architecture']})"
        return self._post("/api/agent/heartbeat", {"operating_system": system, "hostname": hostname})

    def send_diagnostics(self, diagnostics):
        return self._post("/api/agent/diagnostics", {"diagnostics": diagnostics})
