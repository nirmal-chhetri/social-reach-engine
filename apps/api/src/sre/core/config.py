"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings with strict defaults for zero-cost Phase 1."""

    model_config = SettingsConfigDict(
        env_file=".env",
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
        default=SecretStr("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="),
    )
    token_encryption_legacy_keys: dict[str, str] = Field(default_factory=dict)

    # Cloudflare R2 (S3-compatible)
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: SecretStr = Field(default=SecretStr(""))
    r2_bucket_name: str = "sre-media-dev"
    r2_public_base_url: str = "https://media.example.invalid"
    allowed_media_hosts: list[str] = Field(default_factory=lambda: ["media.example.invalid"])
    presign_expiry_seconds: int = Field(default=600, ge=60, le=3600)
    max_upload_bytes: int = Field(default=100 * 1024 * 1024, gt=0)

    # Dependency probe timeout in seconds
    readiness_timeout_seconds: float = Field(default=3.0, gt=0.1, le=15.0)

    @field_validator("allowed_media_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [h.strip().lower() for h in value.split(",") if h.strip()]
        return [h.strip().lower() for h in value if h.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
