"""Local configuration for the independent read-only monitoring agent."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class AgentConfig:
    server_url: str
    computer_code: str
    agent_token: str | None = None
    enrollment_token: str | None = None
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
    for key, env in {
        "server_url": "LABNEXUS_SERVER_URL", "computer_code": "LABNEXUS_COMPUTER_CODE",
        "agent_token": "LABNEXUS_AGENT_TOKEN", "academic_python_executable": "LABNEXUS_ACADEMIC_PYTHON",
        "ca_bundle": "LABNEXUS_CA_BUNDLE",
    }.items():
        if os.getenv(env):
            values[key] = os.environ[env]
    if "server_url" not in values or "computer_code" not in values:
        raise ValueError("Configure server_url and computer_code in the local JSON file or environment.")
    if values.get("ca_bundle") and path:
        ca_path = Path(values["ca_bundle"]).expanduser()
        if not ca_path.is_absolute():
            ca_path = Path(path).resolve().parent / ca_path
        values["ca_bundle"] = str(ca_path)
    return AgentConfig(**values)
