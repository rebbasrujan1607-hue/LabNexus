"""Central application configuration."""

from functools import lru_cache
from ipaddress import ip_address, AddressValueError
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _default_public_base_url() -> str:
    vercel_host = os.environ.get("VERCEL_URL")
    if vercel_host:
        return f"https://{vercel_host}"
    return os.environ.get("RENDER_EXTERNAL_URL") or "http://127.0.0.1:5173"


class Settings(BaseSettings):
    app_name: str = "LabNexus"
    app_version: str = "0.1.0"
    app_env: str = "development"
    demo_mode: bool = True
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'labnexus.db').as_posix()}"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    ai_provider: str = "disabled"
    ai_api_key: str | None = None
    ai_model: str = ""
    ai_base_url: str = "https://api.openai.com/v1"
    ai_timeout_seconds: float = 15.0
    ai_fallback_enabled: bool = True
    gemini_api_key: SecretStr | None = None
    gemini_model: str = "gemini-3.6-flash"
    ai_troubleshooting_enabled: bool = False
    gemini_free_tier_confirmed: bool = False
    gemini_staff_eligibility_confirmed: bool = False
    gemini_timeout_seconds: float = Field(default=20, gt=0, le=60)
    gemini_max_output_tokens: int = Field(default=2048, ge=256, le=8192)
    gemini_requests_per_minute: int = Field(default=6, ge=1, le=60)
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_troubleshooting_enabled: bool = False
    groq_free_tier_confirmed: bool = False
    groq_staff_eligibility_confirmed: bool = False
    groq_institutional_approval_confirmed: bool = False
    groq_developer_demo_enabled: bool = False
    groq_developer_eligibility_confirmed: bool = False
    groq_local_development_enabled: bool = False
    groq_local_development_authorized: bool = False
    groq_timeout_seconds: float = Field(default=20, gt=0, le=60)
    groq_max_output_tokens: int = Field(default=8192, ge=256, le=32768)
    groq_requests_per_minute: int = Field(default=6, ge=1, le=60)
    monitoring_operator_token: str | None = None
    monitoring_session_ttl_seconds: int = Field(default=604800, gt=0, le=2592000)
    monitoring_heartbeat_timeout_seconds: int = 180
    monitoring_diagnostic_stale_seconds: int = 900
    common_fault_cpu_percent: float = Field(default=90, gt=0, le=100)
    common_fault_ram_percent: float = Field(default=90, gt=0, le=100)
    common_fault_storage_free_gib: float = Field(default=2, gt=0, le=1024)
    common_fault_sustain_seconds: int = Field(default=300, ge=60, le=3600)
    common_fault_recovery_seconds: int = Field(default=120, ge=60, le=3600)
    common_fault_sample_gap_seconds: int = Field(default=180, ge=30, le=900)
    common_fault_startup_grace_seconds: int = Field(default=300, ge=60, le=3600)
    local_trusted_proxy: str | None = None
    monitoring_lan_enabled: bool = False
    monitoring_lan_address: str | None = None
    monitoring_lan_server_hostname: str | None = None
    monitoring_lan_certificate_path: str | None = None
    monitoring_lan_private_key_path: str | None = None
    monitoring_lan_ca_certificate_path: str | None = None
    preview_auth_enabled: bool = False
    preview_auth_username: str | None = None
    preview_auth_password: SecretStr | None = None
    frontend_dist_dir: str = "/app/frontend-dist"
    demo_readiness_stale_seconds: int = Field(default=86400, gt=0, le=604800)
    public_demo_enabled: bool = False
    app_public_base_url: str = Field(default_factory=_default_public_base_url)
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR.parent / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("app_public_base_url")
    @classmethod
    def validate_public_base_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("APP_PUBLIC_BASE_URL must be an absolute HTTP(S) base URL without credentials, query, or fragment.")
        return value.rstrip("/")

    @model_validator(mode="after")
    def require_preview_credentials(self):
        if self.monitoring_lan_enabled:
            if self.app_env.lower() not in {"development", "dev", "test"}:
                raise ValueError("LAN agent monitoring is available only in local development and test environments.")
            if not all((self.monitoring_lan_address, self.monitoring_lan_certificate_path, self.monitoring_lan_private_key_path, self.monitoring_lan_ca_certificate_path)):
                raise ValueError("LAN monitoring requires a selected interface address and TLS certificate, key, and CA paths.")
            try:
                lan_ip = ip_address(self.monitoring_lan_address)
            except (AddressValueError, ValueError) as error:
                raise ValueError("MONITORING_LAN_ADDRESS must be the selected private IPv4 interface address.") from error
            if lan_ip.version != 4 or not lan_ip.is_private or lan_ip.is_loopback or lan_ip.is_link_local:
                raise ValueError("MONITORING_LAN_ADDRESS must be one selected private IPv4 interface address.")
            if self.monitoring_lan_server_hostname:
                hostname = self.monitoring_lan_server_hostname.strip().rstrip(".").lower()
                try:
                    endpoint_ip = ip_address(hostname)
                except ValueError:
                    labels = hostname.split(".")
                    if (len(labels) < 2 or any(not label or len(label) > 63 or label.startswith("-") or label.endswith("-") or not label.replace("-", "").isalnum() for label in labels)):
                        raise ValueError("MONITORING_LAN_SERVER_HOSTNAME must be a valid DNS name or current private IPv4 fallback used by verified agent TLS.")
                else:
                    if endpoint_ip.version != 4 or not endpoint_ip.is_private or endpoint_ip.is_loopback or endpoint_ip.is_link_local:
                        raise ValueError("MONITORING_LAN_SERVER_HOSTNAME IP fallback must be a private IPv4 address.")
            for certificate_path in (self.monitoring_lan_certificate_path, self.monitoring_lan_private_key_path, self.monitoring_lan_ca_certificate_path):
                if not Path(certificate_path).is_file():
                    raise ValueError("LAN monitoring TLS files are missing; run ./configure-labnexus-lan.sh again.")
        is_vercel = os.environ.get("VERCEL", "").lower() not in {"", "0", "false"} or bool(os.environ.get("VERCEL_URL"))
        if self.public_demo_enabled and not is_vercel:
            raise ValueError("PUBLIC_DEMO_ENABLED=true is allowed only on Vercel.")
        if self.public_demo_enabled:
            if self.app_env.lower() not in {"production", "prod"}:
                raise ValueError("APP_ENV=production is required for the public Vercel demonstration.")
            if not self.demo_mode:
                raise ValueError("DEMO_MODE=true is required for the public Vercel demonstration.")
            if self.preview_auth_enabled:
                raise ValueError("PREVIEW_AUTH_ENABLED must be false when PUBLIC_DEMO_ENABLED=true.")
            if self.ai_provider.lower() != "disabled":
                raise ValueError("AI_PROVIDER=disabled is required for the public Vercel demonstration.")
        if is_vercel:
            if self.app_env.lower() not in {"production", "prod"}:
                raise ValueError("APP_ENV=production is required on Vercel.")
            if not self.demo_mode:
                raise ValueError("DEMO_MODE=true is required for the fictional Vercel preview database.")
            raw_database_path = urlsplit(self.database_url).path
            # SQLAlchemy's absolute SQLite URL (sqlite:////tmp/file.db) parses
            # with a leading double slash. Normalize it to the filesystem's
            # ordinary absolute path without resolving macOS /tmp symlinks.
            database_path = Path(os.path.abspath("/" + raw_database_path.lstrip("/")))
            if not self.database_url.startswith("sqlite:") or not database_path.is_relative_to(Path("/tmp")):
                raise ValueError("Vercel preview DATABASE_URL must use a SQLite file under /tmp.")
            if not self.public_demo_enabled and not self.preview_auth_enabled:
                raise ValueError("Set PREVIEW_AUTH_ENABLED=true for a protected Vercel preview, or explicitly enable the safe public demo mode.")
        if self.preview_auth_enabled:
            if not self.preview_auth_username or not self.preview_auth_username.strip():
                raise ValueError("PREVIEW_AUTH_USERNAME is required when PREVIEW_AUTH_ENABLED=true.")
            if self.preview_auth_password is None or not self.preview_auth_password.get_secret_value().strip():
                raise ValueError("PREVIEW_AUTH_PASSWORD is required when PREVIEW_AUTH_ENABLED=true.")
        return self

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
