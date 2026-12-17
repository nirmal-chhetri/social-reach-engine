"""Application configuration loaded from environment variables."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_API_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"
DEFAULT_DEV_TOKEN_ENCRYPTION_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="


class Settings(BaseSettings):
    """Typed runtime settings with strict defaults for zero-cost Phase 1."""

    model_config = SettingsConfigDict(
        env_file=(_API_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "social-reach-engine"
    app_env: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Database (Neon Postgres + pgvector in prod; sqlite+aiosqlite supported in tests)
    database_url: str = "sqlite+aiosqlite:///./sre_dev.db"

    # Ephemeral cache / rate limit store (Upstash Redis)
    redis_url: str | None = None

    # Token Vault (base64-encoded 32-byte key for AES-256-GCM)
    token_encryption_key_id: str = "k1"
    token_encryption_key: SecretStr = Field(
        default=SecretStr(DEFAULT_DEV_TOKEN_ENCRYPTION_KEY),
    )
    token_encryption_legacy_keys: dict[str, str] = Field(default_factory=dict)

    # Object Storage (S3-compatible R2 / Backblaze B2, or 'local' in development)
    storage_backend: Literal["s3", "local"] = "s3"
    s3_endpoint_url: str = ""
    s3_region: str = "auto"
    local_storage_dir: str = ".sre_media"
    api_public_base_url: str = "http://127.0.0.1:8000"
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: SecretStr = Field(default=SecretStr(""))
    r2_bucket_name: str = "sre-media-dev"
    r2_public_base_url: str = "https://media.example.invalid"
    allowed_media_hosts: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["media.example.invalid"]
    )
    presign_expiry_seconds: int = Field(default=600, ge=60, le=3600)
    max_upload_bytes: int = Field(default=100 * 1024 * 1024, gt=0)

    # AI / Transcription / Trends (Free-tier APIs)
    gemini_api_key: SecretStr = Field(default=SecretStr(""))
    gemini_chat_model: str = "gemini-3.5-flash-lite"
    gemini_embed_model: str = "gemini-embedding-001"
    groq_api_key: SecretStr = Field(default=SecretStr(""))
    groq_chat_model: str = "openai/gpt-oss-120b"
    groq_whisper_model: str = "whisper-large-v3-turbo"
    youtube_api_key: SecretStr = Field(default=SecretStr(""))

    # OAuth Client Credentials & Public Origins
    frontend_url: str = "http://localhost:3000"
    cors_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)
    linkedin_client_id: str = ""
    linkedin_client_secret: SecretStr = Field(default=SecretStr(""))
    meta_app_id: str = ""
    meta_app_secret: SecretStr = Field(default=SecretStr(""))
    google_client_id: str = ""
    google_client_secret: SecretStr = Field(default=SecretStr(""))
    youtube_force_private_draft: bool = True
    tiktok_client_key: str = ""
    tiktok_client_secret: SecretStr = Field(default=SecretStr(""))

    # Dependency probe timeout in seconds
    readiness_timeout_seconds: float = Field(default=3.0, gt=0.1, le=15.0)
    cron_secret: SecretStr = Field(default=SecretStr(""))

    # Signed Session / JWT Auth (Built-in HS256 or Supabase Auth 50k MAU free)
    auth_secret_key: SecretStr = Field(default=SecretStr(""))
    auth_require_login: bool = False
    auth_passcode: SecretStr = Field(default=SecretStr(""))
    auth_token_ttl_seconds: int = Field(default=86400 * 7, ge=300, le=86400 * 30)
    supabase_url: str = ""
    supabase_jwt_secret: SecretStr = Field(default=SecretStr(""))

    # MCP Server Security & Rate Limiting
    mcp_rate_limit_daily: int = Field(default=2000, gt=0)
    mcp_allowed_hosts: Annotated[list[str], NoDecode] = Field(default_factory=list)
    mcp_allowed_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    @field_validator("allowed_media_hosts", "mcp_allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(h).strip().lower() for h in parsed if str(h).strip()]
            return [h.strip().lower() for h in stripped.split(",") if h.strip()]
        return [h.strip().lower() for h in value if h.strip()]

    @field_validator("mcp_allowed_origins", "cors_allowed_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("["):
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return [str(o).strip().rstrip("/").lower() for o in parsed if str(o).strip()]
            return [o.strip().rstrip("/").lower() for o in stripped.split(",") if o.strip()]
        return [o.strip().rstrip("/").lower() for o in value if o.strip()]


def validate_production_settings(settings: Settings, *, allow_test_overrides: bool = False) -> None:
    """Fail closed at startup when production runs with insecure dev defaults."""
    if settings.app_env != "production":
        return

    if not allow_test_overrides and settings.storage_backend == "local":
        raise RuntimeError("STORAGE_BACKEND=local is forbidden in production")

    if settings.token_encryption_key.get_secret_value().strip() in (
        "",
        DEFAULT_DEV_TOKEN_ENCRYPTION_KEY,
    ):
        raise RuntimeError(
            "TOKEN_ENCRYPTION_KEY must be set to a unique 32-byte base64 key in production"
        )

    if allow_test_overrides:
        return

    if settings.database_url.strip().lower().startswith("sqlite"):
        raise RuntimeError("SQLite DATABASE_URL is forbidden in production; configure PostgreSQL")

    if not settings.auth_require_login:
        raise RuntimeError("AUTH_REQUIRE_LOGIN must be true in production")

    if not settings.auth_secret_key.get_secret_value().strip():
        raise RuntimeError("AUTH_SECRET_KEY must be configured in production")

    if not settings.cron_secret.get_secret_value().strip():
        raise RuntimeError("CRON_SECRET must be configured in production")

    if "media.example.invalid" in settings.r2_public_base_url.lower() or any(
        "media.example.invalid" in host.lower() for host in settings.allowed_media_hosts
    ):
        raise RuntimeError(
            "R2_PUBLIC_BASE_URL and ALLOWED_MEDIA_HOSTS must not use "
            "media.example.invalid in production"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
