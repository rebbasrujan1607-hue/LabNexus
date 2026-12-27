"""Local configuration for the independent read-only monitoring agent."""

from dataclasses import dataclass, field
import json
import os
import re
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class AgentConfig:
    server_url: str
    computer_code: str
    agent_token: str | None = field(default=None, repr=False)
    enrollment_token: str | None = field(default=None, repr=False)
    ca_bundle: str | None = None
    display_name: str | None = None
    check_interval_seconds: int = 60
    request_timeout_seconds: float = 10
    cpu_warning_percent: float = 85
    memory_warning_percent: float = 85
    disk_warning_percent: float = 90
    academic_python_executable: str | None = None
    network_test_host: str = "1.1.1.1"
    network_test_port: int = 53
    report_hostname: bool = False
    # Extended inventory and activity require explicit authorization on the device.
    extended_monitoring_enabled: bool = False
    application_icons_enabled: bool = False
    runtime_mode: str = "local"
    expected_computer_id: int | None = None
    installation_id: str | None = None
    credential_origin: str | None = None
    cloud_isolated_test: bool = False
    cloud_test_ca_bundle: str | None = None

    def __post_init__(self):
        if not isinstance(self.extended_monitoring_enabled, bool):
            raise ValueError("extended_monitoring_enabled must be an explicit boolean.")
        if not isinstance(self.application_icons_enabled, bool):
            raise ValueError("application_icons_enabled must be an explicit boolean.")
        parsed = urlsplit(self.server_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("server_url must be an absolute http(s) URL")
        if parsed.scheme == "http" and parsed.hostname.lower() not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Use HTTPS for an agent server outside localhost.")
        if self.runtime_mode not in {"local", "cloud"} or not isinstance(self.cloud_isolated_test, bool):
            raise ValueError("Invalid agent runtime mode.")
        if self.runtime_mode == "cloud":
            if (parsed.scheme != "https" or parsed.username or parsed.password or parsed.query or parsed.fragment
                    or parsed.path not in {"", "/"} or self.ca_bundle):
                raise ValueError("Cloud agents require a plain verified HTTPS origin, separate from local LAN TLS.")
            try:
                address = ip_address(parsed.hostname)
            except ValueError:
                address = None
            loopback = parsed.hostname == "localhost" or (address is not None and address.is_loopback)
            if loopback:
                if not self.cloud_isolated_test:
                    raise ValueError("Loopback cloud endpoints require explicit isolated test mode.")
            elif address is not None or "." not in parsed.hostname or parsed.hostname.endswith(".local"):
                raise ValueError("Cloud agents require a DNS endpoint, not a LAN address.")
            if self.cloud_test_ca_bundle and not (loopback and self.cloud_isolated_test):
                raise ValueError("Test CA trust is allowed only for isolated loopback HTTPS.")
            if not isinstance(self.expected_computer_id, int) or isinstance(self.expected_computer_id, bool) or self.expected_computer_id < 1:
                raise ValueError("Use a staff-issued cloud device setup package.")
            if self.installation_id and not re.fullmatch(r"cloud-[a-f0-9]{12}-[1-9][0-9]*", self.installation_id):
                raise ValueError("Invalid cloud installation identity.")
            if self.application_icons_enabled and not self.extended_monitoring_enabled:
                raise ValueError("Application icons require separate extended monitoring consent.")
            if not isinstance(self.report_hostname, bool):
                raise ValueError("Hostname reporting requires explicit consent.")
            if self.agent_token and self.enrollment_token:
                raise ValueError("A cloud configuration cannot contain both kinds of credential.")
            for token in (self.agent_token, self.enrollment_token):
                if token is not None and not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                    raise ValueError("Invalid cloud device credential.")
            if self.agent_token and self.credential_origin != self.server_url.rstrip("/"):
                raise ValueError("Cloud credentials cannot be reused with a different server; request a new setup.")
            # Preserve the reachability check without an unrelated static address.
            object.__setattr__(self, "network_test_host", parsed.hostname)
            object.__setattr__(self, "network_test_port", parsed.port or 443)
        elif self.cloud_isolated_test or self.cloud_test_ca_bundle or self.credential_origin:
            raise ValueError("Cloud-only settings are not valid for a local agent.")
        if not self.computer_code.strip() or len(self.computer_code) > 32:
            raise ValueError("computer_code must contain 1 to 32 characters")
        if self.check_interval_seconds < 10:
            raise ValueError("check_interval_seconds must be at least 10")
        if not 1 <= self.request_timeout_seconds <= 60:
            raise ValueError("request_timeout_seconds must be between 1 and 60")
        for value in (self.cpu_warning_percent, self.memory_warning_percent, self.disk_warning_percent):
            if not 0 <= value <= 100:
                raise ValueError("warning thresholds must be between 0 and 100")
        if not 1 <= self.network_test_port <= 65535:
            raise ValueError("network_test_port must be between 1 and 65535")


def load_config(path: str | Path | None = None) -> AgentConfig:
    values = {}
    if path and Path(path).exists():
        values = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(values, dict):
        raise ValueError("Agent configuration must be a JSON object.")
    cloud = values.get("runtime_mode") == "cloud"
    if cloud:
        from credential_store import require_private_cloud_config, load_cloud_token
        require_private_cloud_config(path)
        load_cloud_token(values)
        # Never accept ambient endpoint/token/CA overrides for a provisioned cloud agent.
        if any(os.getenv(key) for key in ("LABNEXUS_SERVER_URL", "LABNEXUS_AGENT_TOKEN", "LABNEXUS_CA_BUNDLE")):
            raise ValueError("Remove local endpoint, credential and CA environment overrides before starting a cloud agent.")
    for key, env in {
        "server_url": "LABNEXUS_SERVER_URL", "computer_code": "LABNEXUS_COMPUTER_CODE",
        "agent_token": "LABNEXUS_AGENT_TOKEN", "academic_python_executable": "LABNEXUS_ACADEMIC_PYTHON",
        "ca_bundle": "LABNEXUS_CA_BUNDLE",
    }.items():
        if not cloud and os.getenv(env):
            values[key] = os.environ[env]
    if "server_url" not in values or "computer_code" not in values:
        raise ValueError("Configure server_url and computer_code in the local JSON file or environment.")
    for field_name in ("ca_bundle", "cloud_test_ca_bundle"):
        if values.get(field_name) and path:
            ca_path = Path(values[field_name]).expanduser()
            if not ca_path.is_absolute():
                ca_path = Path(path).resolve().parent / ca_path
            values[field_name] = str(ca_path)
    return AgentConfig(**values)
