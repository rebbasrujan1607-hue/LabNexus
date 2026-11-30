"""Authenticated client for local LabNexus monitoring endpoints."""

import httpx

from config import AgentConfig


class LabNexusClient:
    def __init__(self, config: AgentConfig):
        self.config = config

    def _post(self, path, payload):
        if not self.config.agent_token:
            raise ValueError("LABNEXUS_AGENT_TOKEN is not configured; no data was sent.")
        with httpx.Client(timeout=self.config.request_timeout_seconds) as client:
            response = client.post(self.config.server_url.rstrip("/") + path, json=payload,
                                   headers={"Authorization": f"Bearer {self.config.agent_token}"})
            response.raise_for_status()
            return response.json()

    def send_heartbeat(self, os_info, hostname=None):
        system = f"{os_info['name']} {os_info['version']} ({os_info['architecture']})"
        return self._post("/api/agent/heartbeat", {"operating_system": system, "hostname": hostname})

    def send_diagnostics(self, diagnostics):
        return self._post("/api/agent/diagnostics", {"diagnostics": diagnostics})
