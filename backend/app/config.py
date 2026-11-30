"""Central application configuration."""

from functools import lru_cache
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _default_public_base_url() -> str:
    return os.environ.get("RENDER_EXTERNAL_URL") or "http://localhost:5173"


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
    monitoring_operator_token: str | None = None
    monitoring_heartbeat_timeout_seconds: int = 180
    monitoring_diagnostic_stale_seconds: int = 900
    preview_auth_enabled: bool = False
    preview_auth_username: str | None = None
    preview_auth_password: SecretStr | None = None
    frontend_dist_dir: str = "/app/frontend-dist"
    demo_readiness_stale_seconds: int = Field(default=86400, gt=0, le=604800)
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
