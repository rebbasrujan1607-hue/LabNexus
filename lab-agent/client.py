"""Authenticated client for local LabNexus monitoring endpoints."""

from dataclasses import replace
import base64
from hashlib import sha256
import json
import re
import logging
import os
from pathlib import Path
import tempfile
import time
import ssl
from uuid import uuid4
import certifi

import httpx

from config import AgentConfig


class LabNexusClient:
    def __init__(self, config: AgentConfig):
        self.config = config
        self.cloud = config.runtime_mode == "cloud"
        self.verify = (ssl.create_default_context(cafile=config.cloud_test_ca_bundle or certifi.where())
                       if self.cloud else config.ca_bundle or True)
        if self.cloud:
            self.verify.minimum_version = ssl.TLSVersion.TLSv1_2
        self._pending_combined = None
        self._pending_combined_started = 0
        self._inventory_digest = None
        self._cloud_consent_confirmed = False
        self._pending_diagnostics = None
        self._pending_started = 0
        self._telemetry_warning_sent = False
        self._confirmed_icons = set()
        self._icons_checked_at = 0
        self._icon_signature = None
        self._icon_full_at = 0

    def _http_client(self):
        options = {"timeout": self.config.request_timeout_seconds, "verify": self.verify}
        if self.cloud:
            # Do not accept environment proxy/CA overrides or follow redirects
            # (even same-origin redirects must not replay credentials).
            options.update(trust_env=False, follow_redirects=False)
        return httpx.Client(**options)

    def ensure_enrolled(self, config_path):
        """Exchange an expiring one-use enrollment grant once and persist its device credential."""
        if self.config.agent_token:
            return self.config
        if not self.config.enrollment_token:
            raise ValueError("No device credential or enrollment code is configured.")
        if self.cloud:
            from credential_store import require_private_cloud_config
            require_private_cloud_config(config_path)
        with self._http_client() as client:
            response = client.post(
                self.config.server_url.rstrip("/") + "/api/agent/enroll",
                json={"enrollment_token": self.config.enrollment_token},
            )
            response.raise_for_status()
            enrolled = response.json()
            device_token = enrolled.get("agent_token")
            if self.cloud and (enrolled.get("computer_id") != self.config.expected_computer_id
                               or enrolled.get("pc_code") != self.config.computer_code):
                raise ValueError("Enrollment did not match the authorized device.")
        if not isinstance(device_token, str) or len(device_token) < 32 or (self.cloud and not re.fullmatch(r"[A-Za-z0-9_-]{43}", device_token)):
            raise ValueError("The LabNexus enrollment response was invalid; no credential was saved.")

        destination = Path(config_path).expanduser().resolve()
        values = json.loads(destination.read_text(encoding="utf-8"))
        values.pop("enrollment_token", None)
        if self.cloud:
            from credential_store import require_private_cloud_config, save_cloud_token
            require_private_cloud_config(config_path)
            save_cloud_token(values, device_token)
            values["credential_origin"] = self.config.server_url.rstrip("/")
        else:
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
        self.config = replace(self.config, agent_token=device_token, enrollment_token=None,
                              credential_origin=self.config.server_url.rstrip("/") if self.cloud else None)
        return self.config

    def _post(self, path, payload):
        if not self.config.agent_token:
            raise ValueError("LABNEXUS_AGENT_TOKEN is not configured; no data was sent.")
        with self._http_client() as client:
            response = client.post(self.config.server_url.rstrip("/") + path, json=payload,
                                   headers={"Authorization": f"Bearer {self.config.agent_token}"})
            response.raise_for_status()
            return response.json()

    def _heartbeat_payload(self, os_info, hostname):
        system = f"{os_info['name']} {os_info['version']} ({os_info['architecture']})"
        return {"operating_system": system, "hostname": hostname,
                "extended_monitoring_enabled": self.config.extended_monitoring_enabled,
                "application_icons_enabled": self.config.application_icons_enabled,
                "hostname_reporting_enabled": self.config.report_hostname}

    def prepare_cloud_icons(self, os_info, hostname=None):
        # The existing icon endpoints require prior explicit consent. One
        # initial heartbeat (only for icon-enabled devices) establishes it.
        if self.config.application_icons_enabled and not self._cloud_consent_confirmed:
            self.send_heartbeat(os_info, hostname)
            self._cloud_consent_confirmed = True

    def send_cloud_report(self, os_info, diagnostics, telemetry=None, hostname=None):
        """One authenticated, idempotent transaction for the heartbeat and diagnostics."""
        if not self.cloud:
            raise ValueError("Combined reports are available only for cloud agents.")
        if self._pending_combined is None or time.monotonic() - self._pending_combined_started > 12 * 3600:
            payload = {"report_id": str(uuid4()), "heartbeat": self._heartbeat_payload(os_info, hostname),
                       "diagnostics": diagnostics}
            software = None
            if telemetry is not None:
                software = [{k: v for k, v in item.items() if k not in {"_application_id", "_windows_executable"} and v is not None}
                            for item in telemetry.get("software", [])]
                digest = sha256(json.dumps(software, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                payload["inventory_digest"] = digest
                payload["telemetry"] = {**telemetry, "software": software}
                if digest == self._inventory_digest:
                    payload["telemetry"].pop("software")
            self._pending_combined = (payload, software)
            self._pending_combined_started = time.monotonic()
        payload, software = self._pending_combined
        try:
            result = self._post("/api/agent/report", payload)
        except httpx.HTTPStatusError as error:
            # Only the explicit rolled-back inventory mismatch allows a new
            # report ID. All ordinary retries replay exactly the original body.
            try:
                refresh = (error.response.status_code == 409 and
                           error.response.json().get("error", {}).get("code") == "inventory_refresh_required")
            except (ValueError, AttributeError):
                refresh = False
            if not refresh or software is None or "software" in payload.get("telemetry", {}):
                raise
            payload = {**payload, "report_id": str(uuid4()), "telemetry": {**payload["telemetry"], "software": software}}
            self._pending_combined = (payload, software)
            self._inventory_digest = None
            result = self._post("/api/agent/report", payload)
        self._pending_combined = None
        self._inventory_digest = result.get("inventory_digest")
        self._cloud_consent_confirmed = True
        return result

    def send_heartbeat(self, os_info, hostname=None):
        system = f"{os_info['name']} {os_info['version']} ({os_info['architecture']})"
        payload = {"operating_system": system, "hostname": hostname}
        if self.cloud:
            payload.update(extended_monitoring_enabled=self.config.extended_monitoring_enabled,
                           application_icons_enabled=self.config.application_icons_enabled,
                           hostname_reporting_enabled=self.config.report_hostname)
        return self._post("/api/agent/heartbeat", payload)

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
            if not self.cloud and signature and signature == self._icon_signature and time.monotonic() - self._icon_full_at < 900:
                payload["telemetry"] = {**telemetry, **{
                    group: [{key: value for key, value in item.items() if key != "icon_sha256"}
                            for item in telemetry[group]] for group in ("software", "activity")}}
                payload["icon_references_unchanged"] = True
        if extended_monitoring_enabled is not None:
            payload["extended_monitoring_enabled"] = extended_monitoring_enabled
        if self.cloud:
            # A single pending in-memory report is retried verbatim after a
            # lost response. Never persist a telemetry spool or retry with
            # altered consent/schema; discard very old pending observations.
            if self._pending_diagnostics is None or time.monotonic() - self._pending_started > 12 * 3600:
                payload["report_id"] = str(uuid4())
                self._pending_diagnostics = payload
                self._pending_started = time.monotonic()
            pending = self._pending_diagnostics
            result = self._post("/api/agent/diagnostics", pending)
            self._pending_diagnostics = None
            # Cloud reports always carry full icon references. This avoids
            # reconstructing references across reconnects; batching is Phase 6.
            return result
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
