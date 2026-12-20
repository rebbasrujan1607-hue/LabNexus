"""Authenticated client for local LabNexus monitoring endpoints."""

from dataclasses import replace
import base64
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import tempfile
import time

import httpx

from config import AgentConfig


class LabNexusClient:
    def __init__(self, config: AgentConfig):
        self.config = config
        self.verify = config.ca_bundle or True
        self._telemetry_warning_sent = False
        self._confirmed_icons = set()
        self._icons_checked_at = 0
        self._icon_signature = None
        self._icon_full_at = 0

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

    def sync_icons(self, blobs):
        """Send only unconfirmed hashes; artwork never travels in recurring diagnostics."""
        if time.monotonic() - self._icons_checked_at >= 900:
            self._confirmed_icons.clear()
            self._icons_checked_at = time.monotonic()
        unknown = sorted(set(blobs) - self._confirmed_icons)
        for start in range(0, len(unknown), 500):
            batch = unknown[start:start + 500]
            missing = self._post("/api/agent/icons/check", {"hashes": batch})["missing"]
            if not isinstance(missing, list) or not set(missing).issubset(batch):
                raise ValueError("Invalid icon cache response.")
            for offset in range(0, len(missing), 16):
                part = missing[offset:offset + 16]
                self._post("/api/agent/icons", {"icons": [
                    {"sha256": digest, "png_base64": base64.b64encode(blobs[digest]).decode("ascii")}
                    for digest in part
                ]})
            self._confirmed_icons.update(batch)
        return self._confirmed_icons.intersection(blobs)

    def send_diagnostics(self, diagnostics, telemetry=None, extended_monitoring_enabled=None):
        payload = {"diagnostics": diagnostics}
        signature = None
        if telemetry is not None:
            # Bundle identifiers are local matching metadata, not telemetry.
            telemetry = {**telemetry, "software": [
                {key: value for key, value in item.items() if key not in {"_application_id", "_windows_executable"}}
                for item in telemetry.get("software", [])
            ]} if "software" in telemetry else telemetry
            payload["telemetry"] = telemetry
            refs = [(group, tuple(item.get(key) for key in keys), item["icon_sha256"])
                    for group, keys in (("software", ("name", "category", "source", "environment", "process_key")),
                                        ("activity", ("name",)))
                    for item in telemetry.get(group, []) if item.get("icon_sha256")]
            if refs:
                signature = sha256(json.dumps(sorted(refs, key=repr), separators=(",", ":")).encode()).digest()
            if signature and signature == self._icon_signature and time.monotonic() - self._icon_full_at < 900:
                payload["telemetry"] = {**telemetry, **{
                    group: [{key: value for key, value in item.items() if key != "icon_sha256"}
                            for item in telemetry[group]] for group in ("software", "activity")}}
                payload["icon_references_unchanged"] = True
        if extended_monitoring_enabled is not None:
            payload["extended_monitoring_enabled"] = extended_monitoring_enabled
        try:
            result = self._post("/api/agent/diagnostics", payload)
            if not payload.get("icon_references_unchanged"):
                self._icon_full_at = time.monotonic()
            self._icon_signature = signature
            return result
        except httpx.HTTPStatusError as error:
            if error.response.status_code != 422 or (extended_monitoring_enabled is None and telemetry is None):
                raise
        # Older servers reject the optional explanation field. Preserve the rest
        # of the extended report when retrying against those servers.
        if payload.get("telemetry") and {"activity_issues", "icon_collection"}.intersection(payload["telemetry"]):
            payload["telemetry"] = {key: value for key, value in payload["telemetry"].items() if key not in {"activity_issues", "icon_collection"}}
            telemetry = {key: value for key, value in telemetry.items() if key not in {"activity_issues", "icon_collection"}}
            try:
                return self._post("/api/agent/diagnostics", payload)
            except httpx.HTTPStatusError as error:
                if error.response.status_code != 422:
                    raise
        # Older servers may reject the capability field before ingestion.
        if payload.pop("icon_references_unchanged", False):
            payload["telemetry"] = telemetry
        self._icon_signature = None
        if extended_monitoring_enabled is not None:
            payload.pop("extended_monitoring_enabled")
            try:
                return self._post("/api/agent/diagnostics", payload)
            except httpx.HTTPStatusError as error:
                if error.response.status_code != 422 or telemetry is None:
                    raise
        if telemetry is not None:
            if not self._telemetry_warning_sent:
                logging.getLogger("labnexus-agent").warning(
                    "Extended telemetry was rejected; continuing with basic diagnostics. Check server compatibility."
                )
                self._telemetry_warning_sent = True
            return self._post("/api/agent/diagnostics", {"diagnostics": diagnostics})
