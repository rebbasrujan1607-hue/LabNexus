"""Central application configuration."""

from functools import lru_cache
from decimal import Decimal
import json
import logging
import time
import re
from ipaddress import ip_address, ip_network, AddressValueError
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit, parse_qs

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
PILOT_HOST = "labnexus-cloud-pilot.onrender.com"
PILOT_ORIGIN = f"https://{PILOT_HOST}"
RuntimeMode = Literal["local", "cloud", "demo"]


def _default_public_base_url() -> str:
    vercel_host = os.environ.get("VERCEL_URL")
    if vercel_host:
        return f"https://{vercel_host}"
    return os.environ.get("RENDER_EXTERNAL_URL") or "http://127.0.0.1:5173"


class Settings(BaseSettings):
    app_name: str = "LabNexus"
    app_version: str = "0.1.0"
    app_env: str = "development"
    # Unset preserves existing installations: preview flags select demo;
    # otherwise the default is local. Never infer institutional cloud mode.
    app_mode: RuntimeMode | None = None
    demo_mode: bool = True
    # Hosted activation is independent of the disposable integration profile.
    cloud_hosted_enabled: bool = False
    cloud_trusted_proxy_cidrs: str = ""
    # Operator confirms Free service isolation before opening a bounded window.
    cloud_render_direct_pilot: bool = False
    cloud_pilot_until: int = Field(default=0, ge=0)
    # Authenticated HTTPS gateway is an independent hosted ingress profile.
    cloud_signed_gateway_enabled: bool = False
    cloud_signed_gateway_upstream: str = ""
    cloud_signed_gateway_secret: SecretStr | None = None
    # Select the Render Free metadata profile, not a topology attestation.
    cloud_render_free_ingress: bool = False
    # Legacy-named explicit inactive quarantine; probe is independently optional.
    cloud_render_unverified_plan_diagnostic: bool = False
    cloud_connectivity_diagnostic: bool = False
    cloud_connectivity_expected_database: str = "labnexus"
    cloud_connectivity_expected_role: str = "labnexus_runtime"
    cloud_isolated_test: bool = False
    cloud_agent_enabled: bool = False
    cloud_rate_limit_secret: SecretStr | None = None
    cloud_student_enabled: bool = False
    cloud_session_seconds: int = Field(default=28800, ge=300, le=28800)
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
    groq_cloud_enabled: bool = False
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
    # Read horizon only: Phase 6 never expires persistent cloud history.
    cloud_resource_history_hours: int = Field(default=24, ge=1, le=168)
    cloud_resource_history_points: int = Field(default=1440, ge=120, le=10080)
    # Aggregate incoming observations without changing the agent's collection cadence.
    cloud_resource_bucket_seconds: int = Field(default=300, ge=60, le=3600)
    cloud_diagnostic_checkpoint_hours: int = Field(default=24, ge=1, le=720)
    # Optional age thresholds for the read-only retention assessment. None
    # means retain indefinitely; they never authorize DELETE or archival.
    cloud_retention_diagnostic_days: int | None = Field(default=None, ge=1, le=3650)
    cloud_retention_resource_days: int | None = Field(default=None, ge=7, le=3650)
    cloud_retention_receipt_days: int | None = Field(default=None, ge=7, le=3650)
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
        hide_input_in_errors=True,
    )

    @field_validator("app_public_base_url")
    @classmethod
    def validate_public_base_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("APP_PUBLIC_BASE_URL must be an absolute HTTP(S) base URL without credentials, query, or fragment.")
        return value.rstrip("/")

    @model_validator(mode="after")
    def validate_runtime_profile(self):
        if self.cloud_pilot_until and not self.cloud_render_direct_pilot:
            raise ValueError("A pilot deadline requires the direct Render profile.")
        if self.cloud_render_direct_pilot and not self.direct_pilot_matches():
            raise ValueError("Direct pilot requires exclusive production ingress on the canonical Render service.")
        if self.app_mode is None:
            self.app_mode = "demo" if self.public_demo_enabled or self.preview_auth_enabled else "local"
        if self.app_mode != "cloud" and (self.cloud_hosted_enabled or self.cloud_trusted_proxy_cidrs or self.cloud_isolated_test
                                         or self.cloud_render_free_ingress or self.cloud_connectivity_diagnostic
                                         or self.cloud_render_unverified_plan_diagnostic or self.cloud_signed_gateway_enabled
                                         or self.cloud_signed_gateway_upstream or self.cloud_signed_gateway_secret):
            raise ValueError("Cloud activation and proxy settings require APP_MODE=cloud.")
        if self.cloud_agent_enabled and self.app_mode != "cloud":
            raise ValueError("CLOUD_AGENT_ENABLED requires Cloud Mode.")
        if self.app_mode == "cloud":
            self._validate_cloud()
            return self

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
        is_render = os.environ.get("RENDER", "").lower() not in {"", "0", "false"} or bool(os.environ.get("RENDER_EXTERNAL_URL"))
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

        if is_render and self.app_env.lower() not in {"production", "prod"}:
            raise ValueError("APP_ENV=production is required on Render.")
        if self.app_mode == "local":
            if is_vercel or is_render or self.public_demo_enabled or self.preview_auth_enabled:
                raise ValueError("APP_MODE=local cannot be combined with hosted deployment or preview settings.")
            if not self.is_local_runtime:
                raise ValueError("APP_MODE=local requires APP_ENV=development, dev, or test; production must select a safe preview or Cloud Mode.")
        elif self.app_mode == "demo":
            if not self.is_hosted_demo:
                raise ValueError("APP_MODE=demo requires APP_ENV=production and exactly one of PUBLIC_DEMO_ENABLED or PREVIEW_AUTH_ENABLED.")
            if not self.demo_mode:
                raise ValueError("DEMO_MODE=true is required for hosted fictional previews.")
            if self.monitoring_lan_enabled or self.local_trusted_proxy:
                raise ValueError("Local LAN monitoring and trusted proxy settings are not allowed in hosted previews.")

        database_scheme = urlsplit(self.database_url).scheme
        if database_scheme != "sqlite" and not database_scheme.startswith("sqlite+"):
            raise ValueError("Local and demo profiles require SQLite; PostgreSQL is available only for Cloud Mode.")
        return self

    def _validate_cloud(self) -> None:
        """Require explicit, disjoint isolated and hosted Cloud Mode profiles."""
        if self.cloud_render_direct_pilot:
            if self.cloud_hosted_enabled:
                if not self.pilot_window_open():
                    raise ValueError("Set an absolute pilot deadline within the next seven days.")
            elif self.cloud_pilot_until:
                raise ValueError("Clear the pilot deadline when disabling hosted access.")
        # Emit only the fixed-schema report, before any subsequent validator can
        # abort startup. Never print Settings, the environment, or raw values.
        render_checks = None
        quarantine_candidate = False
        if self.cloud_render_free_ingress:
            render_checks, metadata = self._render_free_environment_report()
            matches = all(render_checks.values())
            quarantine_candidate = self._unverified_render_quarantine_allowed(render_checks, metadata)
            logging.getLogger("uvicorn.error").log(
                logging.WARNING,
                "LabNexus Phase 8B.2 ingress: %s",
                json.dumps({"matches": False, "metadata_matches": all(status == "match" for status in metadata.values()),
                            "profile_checks_match": matches,
                            "active_ingress_verified": False, "checks": render_checks, "metadata": metadata,
                            "inactive_quarantine_candidate": quarantine_candidate,
                            "diagnostic_only_candidate": quarantine_candidate and self.cloud_connectivity_diagnostic},
                           sort_keys=True),
            )
        if self.cloud_render_unverified_plan_diagnostic and not (
            self.cloud_render_free_ingress and self.is_hosted_cloud and not self.cloud_hosted_enabled
            and not self.cloud_agent_enabled and not self.cloud_student_enabled
        ):
            raise ValueError("Unverified Render plan quarantine requires the explicitly inactive hosted profile.")
        if self.cloud_signed_gateway_enabled:
            if (not self.is_hosted_cloud or self.cloud_render_free_ingress
                    or self.cloud_render_unverified_plan_diagnostic or self.cloud_connectivity_diagnostic
                    or self.cloud_trusted_proxy_cidrs):
                raise ValueError("Signed gateway requires an exclusive hosted ingress profile.")
            # Canonical provider origins; no path, credentials, port, IP,
            # wildcard, preview alias or user-controlled upstream.
            if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.workers\.dev", self.app_public_base_url):
                raise ValueError("Signed gateway requires a canonical Workers HTTPS origin.")
            if not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.onrender\.com", self.cloud_signed_gateway_upstream):
                raise ValueError("Signed gateway requires a canonical Render HTTPS upstream.")
            key = self.cloud_signed_gateway_secret
            if not key or not re.fullmatch(r"[0-9a-f]{64}", key.get_secret_value()) or key.get_secret_value() == "0" * 64:
                raise ValueError("Signed gateway requires an independently generated 32-byte hex secret.")
            if self.cloud_rate_limit_secret and key.get_secret_value() == self.cloud_rate_limit_secret.get_secret_value():
                raise ValueError("Signed gateway and rate-limit secrets must be independent.")
        elif self.cloud_signed_gateway_upstream or self.cloud_signed_gateway_secret:
            raise ValueError("Signed gateway settings require explicit gateway opt-in.")
        if self.app_env.lower() not in {"production", "prod"}:
            raise ValueError("APP_MODE=cloud requires APP_ENV=production.")
        if self.demo_mode or self.public_demo_enabled or self.preview_auth_enabled:
            raise ValueError("APP_MODE=cloud requires DEMO_MODE=false and both preview flags disabled.")
        if any((self.monitoring_lan_enabled, self.monitoring_lan_address, self.monitoring_lan_server_hostname,
                self.monitoring_lan_certificate_path, self.monitoring_lan_private_key_path,
                self.monitoring_lan_ca_certificate_path, self.local_trusted_proxy, self.monitoring_operator_token)):
            raise ValueError("APP_MODE=cloud cannot reuse local LAN, proxy, TLS or monitoring operator configuration.")
        if (self.ai_provider.lower() != "disabled" or self.ai_troubleshooting_enabled
                or self.groq_troubleshooting_enabled or self.groq_developer_demo_enabled
                or self.groq_local_development_enabled or self.ai_api_key or self.gemini_api_key
                or (self.groq_api_key and not self.groq_cloud_enabled)):
            raise ValueError("External AI and provider keys must be disabled in APP_MODE=cloud.")
        if self.groq_cloud_enabled:
            if (self.cloud_isolated_test
                    or not self.groq_api_key
                    or not self.groq_api_key.get_secret_value().strip()
                    or not self.groq_free_tier_confirmed
                    or self.groq_model != "openai/gpt-oss-120b"):
                raise ValueError("Hosted Groq requires a configured key, supported model and confirmed free tier.")

        database = urlsplit(self.database_url)
        if database.scheme not in {"postgresql", "postgresql+psycopg"} or not database.hostname or not database.path.strip("/"):
            raise ValueError("APP_MODE=cloud requires a PostgreSQL DATABASE_URL for cloud integration.")
        if self.cloud_isolated_test:
            if (self.cloud_hosted_enabled or self.cloud_trusted_proxy_cidrs or
                    self.cloud_render_free_ingress or self.cloud_connectivity_diagnostic or
                    any(os.environ.get(k) for k in ("VERCEL", "VERCEL_URL", "RENDER", "RENDER_EXTERNAL_URL"))
                    or database.hostname not in {"127.0.0.1", "::1", "localhost"}
                    or not database.path.startswith("/labnexus_test_")):
                raise ValueError("Hosted Cloud Mode is unavailable in the isolated test profile.")
        else:
            if any(os.environ.get(k) for k in ("VERCEL", "VERCEL_URL")):
                raise ValueError("Hosted Cloud Mode cannot run in the public-demo Vercel deployment.")
            if not self.cloud_hosted_enabled and (self.cloud_agent_enabled or self.cloud_student_enabled):
                raise ValueError("Cloud agent and student activation require explicit hosted activation.")
            if self.cloud_connectivity_diagnostic and (self.cloud_hosted_enabled or not self.cloud_render_free_ingress):
                raise ValueError("Connectivity diagnostics require an inactive hosted Render Free profile.")
            if self.cloud_connectivity_diagnostic and not all(
                re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", name) for name in
                (self.cloud_connectivity_expected_database, self.cloud_connectivity_expected_role)
            ):
                raise ValueError("Connectivity diagnostics require explicit valid target identifiers.")
            if self.cloud_render_free_ingress and self.cloud_trusted_proxy_cidrs:
                raise ValueError("Render Free ingress cannot be combined with trusted proxy CIDRs.")
            # Even preparation commands must target a different remote PostgreSQL
            # database, never the laptop or an implicit/default local database.
            params = parse_qs(database.query, keep_blank_values=True)
            if (not database.username or not database.password or
                    database.hostname in {"localhost", "127.0.0.1", "::1"} or
                    params.get("sslmode") != ["verify-full"] or
                    len(params.get("sslrootcert", [])) != 1 or not params["sslrootcert"][0]):
                raise ValueError("Hosted Cloud Mode is unavailable without an explicit remote PostgreSQL URL and verified TLS trust root.")
            try:
                address = ip_address(database.hostname)
            except ValueError:
                if "." not in database.hostname or database.hostname.endswith((".local", ".localhost")):
                    raise ValueError("Hosted PostgreSQL requires an explicit remote DNS endpoint.")
            else:
                if not address.is_global:
                    raise ValueError("Hosted PostgreSQL cannot target local or private addresses.")
            if "-pooler." in database.hostname:
                raise ValueError("Phase 7 uses direct PostgreSQL connections; pooled endpoints require separate validation.")
            if self.cloud_render_direct_pilot and (
                any(os.getenv(k) for k in ("PGHOSTADDR", "PGSERVICE", "PGSERVICEFILE", "PGPORT", "PGOPTIONS"))
                or database.port not in (None, 5432)
                or database.username != "labnexus_runtime" or database.path != "/labnexus"
                or not database.hostname.startswith("ep-falling-hill-brrpx5ui.")
                or not database.hostname.endswith(".neon.tech")
                or params.get("channel_binding") != ["require"]
                or params.get("sslrootcert") != ["system"]
                or set(params) - {"sslmode", "sslrootcert", "channel_binding"}
            ):
                raise ValueError("Direct pilot requires the restricted Neon runtime target and channel binding.")
            if (self.cloud_hosted_enabled and not self.cloud_render_free_ingress
                    and not self.cloud_render_direct_pilot and not self.cloud_signed_gateway_enabled
                    and not self.trusted_cloud_proxies):
                raise ValueError("Hosted activation requires a verified trusted ingress profile.")
            if self.cloud_trusted_proxy_cidrs:
                _ = self.trusted_cloud_proxies
        origin = urlsplit(self.app_public_base_url)
        if (origin.scheme != "https" or origin.path not in {"", "/"} or
                self.allowed_origins != [self.app_public_base_url.rstrip("/")]):
            raise ValueError("Cloud Mode requires one explicit HTTPS application origin and matching CORS_ORIGINS.")
        if not self.cloud_isolated_test:
            if (origin.port not in (None, 443) or "." not in origin.hostname or
                    origin.hostname.endswith((".local", ".localhost"))):
                raise ValueError("Hosted Cloud Mode requires a public HTTPS DNS origin.")
            try:
                ip_address(origin.hostname)
            except ValueError:
                pass
            else:
                raise ValueError("Hosted Cloud Mode requires a DNS origin, not an IP address.")
        # CPU count is resource metadata, not a verified plan identity or proof
        # of absence of a private inbound route. No documented effective-instance
        # attestation is available. Even a matching CPU cannot authorize ingress.
        if self.cloud_render_free_ingress and self.cloud_hosted_enabled:
            raise ValueError("Render Free active ingress requires authoritative effective-plan or topology verification; hosted activation is blocked.")
        if render_checks is not None and not all(render_checks.values()) and not quarantine_candidate:
            raise ValueError("Render Free ingress requires consistent provider metadata and matching canonical Render HTTPS origin.")
        if not self.cloud_rate_limit_secret or len(self.cloud_rate_limit_secret.get_secret_value()) < 32:
            raise ValueError("Cloud Mode requires an independently generated rate-limit secret of at least 32 characters.")
        if not self.ai_fallback_enabled:
            raise ValueError("Cloud Mode requires local rule-based voice fallback.")
        if self.preview_auth_username or self.preview_auth_password:
            raise ValueError("Cloud Mode cannot reuse preview credentials.")

    @property
    def is_cloud_runtime(self) -> bool:
        return self.app_mode == "cloud"

    @property
    def is_hosted_cloud(self) -> bool:
        return self.is_cloud_runtime and not self.cloud_isolated_test

    def direct_pilot_matches(self) -> bool:
        # Deployment consistency checks only. Free tier and absence of alternate
        # inbound routes must be confirmed in the control plane before opt-in.
        return (
            self.cloud_render_direct_pilot and self.is_hosted_cloud
            and self.app_env == "production" and not self.demo_mode
            and not self.cloud_signed_gateway_enabled and not self.cloud_render_free_ingress
            and not self.cloud_connectivity_diagnostic and not self.cloud_render_unverified_plan_diagnostic
            and not self.cloud_trusted_proxy_cidrs
            and self.app_public_base_url == PILOT_ORIGIN and self.cors_origins == PILOT_ORIGIN
            and os.getenv("RENDER") == "true" and os.getenv("RENDER_SERVICE_TYPE") == "web"
            and os.getenv("IS_PULL_REQUEST") == "false"
            and os.getenv("RENDER_EXTERNAL_HOSTNAME") == PILOT_HOST
            and os.getenv("RENDER_EXTERNAL_URL") == PILOT_ORIGIN
        )

    def pilot_window_open(self) -> bool:
        return self.cloud_hosted_enabled and 0 < self.cloud_pilot_until - time.time() <= 604800

    def _render_free_environment_report(self) -> tuple[dict[str, bool], dict[str, str]]:
        """Evaluate provider metadata and inactive profile consistency at startup.

        Render documents the six fields for all runtimes (including Docker).
        Only fixed labels and booleans may escape this function: arbitrary
        environment values, even well-formed hostnames, can contain secrets.
        """
        origin = urlsplit(self.app_public_base_url)
        host = origin.hostname or ""
        hostname_pattern = r"[a-z0-9][a-z0-9-]*\.onrender\.com"

        def presence(value: str | None) -> str | None:
            if value is None:
                return "missing"
            if value == "":
                return "empty"
            return None

        def enum_status(name: str, expected: str, documented: tuple[str, ...]) -> str:
            value = os.environ.get(name)
            absent = presence(value)
            if absent:
                return absent
            if value == expected:
                return "match"
            # Only explicitly documented constant values may be reported.
            for option in documented:
                if value == option:
                    return f"unexpected:{option}"
            return "malformed_or_undocumented"

        def origin_status(name: str, expected: str, pattern: str) -> str:
            value = os.environ.get(name)
            absent = presence(value)
            if absent:
                return absent
            if not re.fullmatch(pattern, value):
                return "malformed_or_noncanonical"
            return "match" if value == expected else "unexpected"

        cpu = os.environ.get("RENDER_CPU_COUNT")
        cpu_status = presence(cpu)
        if cpu_status is None:
            # Render describes decimal string CPU counts. Do not accept NaN,
            # signs, whitespace, scientific notation or arbitrarily long input.
            if len(cpu) > 32 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", cpu):
                cpu_status = "malformed"
            else:
                allocation = Decimal(cpu)
                cpu_status = "unexpected_numeric"
                if allocation <= 0:
                    cpu_status = "malformed"
                elif allocation == Decimal("0.1"):
                    cpu_status = "match"
                else:
                    # Record only known, documented web compute allocations.
                    for option in ("0.5", "1", "2", "4", "8", "16", "32"):
                        if allocation == Decimal(option):
                            cpu_status = f"unexpected:{option}"
                            break

        metadata = {
            "RENDER": enum_status("RENDER", "true", ("true", "false")),
            "RENDER_SERVICE_TYPE": enum_status(
                "RENDER_SERVICE_TYPE", "web", ("web", "pserv", "cron", "worker", "static")),
            "IS_PULL_REQUEST": enum_status("IS_PULL_REQUEST", "false", ("true", "false")),
            "RENDER_CPU_COUNT": cpu_status,
            "RENDER_EXTERNAL_HOSTNAME": origin_status(
                "RENDER_EXTERNAL_HOSTNAME", host, hostname_pattern),
            "RENDER_EXTERNAL_URL": origin_status(
                "RENDER_EXTERNAL_URL", self.app_public_base_url, f"https://{hostname_pattern}"),
        }
        checks = {
            "explicit_opt_in": self.cloud_render_free_ingress,
            # A diagnostic quarantine may never satisfy ingress validation,
            # even if provider CPU metadata later becomes the expected value.
            "not_unverified_plan_diagnostic": not self.cloud_render_unverified_plan_diagnostic,
            "hosted_cloud_profile": self.is_hosted_cloud,
            "no_trusted_proxy_cidrs": not self.cloud_trusted_proxy_cidrs,
            "canonical_render_hostname": re.fullmatch(hostname_pattern, host) is not None,
            "canonical_https_origin": self.app_public_base_url == f"https://{host}",
            "matching_cors_origin": self.allowed_origins == [self.app_public_base_url.rstrip("/")],
        }
        checks.update({name: status == "match" for name, status in metadata.items()})
        return checks, metadata

    def _unverified_render_quarantine_allowed(
        self, checks: dict[str, bool], metadata: dict[str, str]
    ) -> bool:
        """Permit inactive quarantine, optionally with the outbound read-only probe.

        A positive unexpected numeric CPU allocation or corrected nominal CPU
        metadata is admitted only for the inactive profile. Other mismatches,
        missing/malformed metadata and recognized paid allocations still reject.
        CPU metadata can never authorize active ingress, even if it matches.
        """
        failed = {name for name, passed in checks.items() if not passed}
        return (
            self.cloud_render_unverified_plan_diagnostic
            and not self.cloud_hosted_enabled
            and not self.cloud_agent_enabled
            and not self.cloud_student_enabled
            and metadata["RENDER_CPU_COUNT"] in {"unexpected_numeric", "match"}
            and failed in (
                {"RENDER_CPU_COUNT", "not_unverified_plan_diagnostic"},
                {"not_unverified_plan_diagnostic"},
            )
        )

    @property
    def render_free_metadata_matches(self) -> bool:
        """Metadata consistency only; this is never active ingress attestation."""
        checks, _ = self._render_free_environment_report()
        return all(checks.values())

    @property
    def trusted_cloud_proxies(self):
        networks = []
        for value in self.cloud_trusted_proxy_cidrs.split(","):
            if not value.strip():
                continue
            try:
                network = ip_network(value.strip(), strict=True)
            except ValueError:
                raise ValueError("Invalid CLOUD_TRUSTED_PROXY_CIDRS.") from None
            # Require narrow, explicitly verified ingress ranges, not all
            # Internet or all RFC1918 peers. No implicit provider trust.
            if network.prefixlen < (24 if network.version == 4 else 64):
                raise ValueError("Cloud proxy CIDRs must be narrowly scoped.")
            networks.append(network)
        return tuple(networks)

    @property
    def is_local_runtime(self) -> bool:
        return self.app_mode == "local" and self.app_env.lower() in {"development", "dev", "test"}

    @property
    def is_hosted_demo(self) -> bool:
        return (self.app_mode == "demo" and self.app_env.lower() in {"production", "prod"}
                and self.public_demo_enabled != self.preview_auth_enabled)

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
