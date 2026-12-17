"""Integration & unit tests for pre-deploy production security and readiness hardening."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from sre.adapters.storage.r2 import PresignedUpload, R2StorageClient, StoredObjectInfo
from sre.core.config import (
    DEFAULT_DEV_TOKEN_ENCRYPTION_KEY,
    Settings,
    validate_production_settings,
)
from sre.db.session import uses_transaction_pooler
from sre.main import create_app


class _ProbeableStorage:
    """Minimal storage double that records whether /readyz invoked bucket accessibility."""

    def __init__(self, *, accessible: bool = True) -> None:
        self.accessible = accessible
        self.probe_count = 0

    def create_presigned_upload(
        self,
        *,
        workspace_id: str,
        filename: str,
        mime_type: str,
        byte_size: int,
    ) -> PresignedUpload:
        raise NotImplementedError

    def head_object(self, object_key: str) -> StoredObjectInfo | None:
        return None

    def get_object_bytes(self, object_key: str) -> bytes:
        return b""

    def put_object_bytes(self, object_key: str, *, data: bytes, content_type: str) -> str:
        return f"https://cdn.studio.example/{object_key}"

    def delete_object(self, object_key: str) -> None:
        return None

    def build_public_url(self, object_key: str) -> str:
        return f"https://cdn.studio.example/{object_key}"

    def check_bucket_accessible(self) -> bool:
        self.probe_count += 1
        return self.accessible


def _valid_prod_settings(**overrides: Any) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    defaults: dict[str, Any] = {
        "app_env": "production",
        "database_url": "postgresql+asyncpg://user:pass@aws-0-us-east-1.pooler.supabase.com:5432/postgres",
        "token_encryption_key": SecretStr(key_b64),
        "storage_backend": "s3",
        "s3_endpoint_url": "https://s3.us-west-004.backblazeb2.com",
        "r2_public_base_url": "https://cdn.studio.example",
        "allowed_media_hosts": ["cdn.studio.example"],
        "frontend_url": "https://studio.example.com",
        "cors_allowed_origins": ["https://www.studio.example.com"],
        "auth_require_login": True,
        "auth_secret_key": SecretStr("prod-auth-secret-high-entropy"),
        "cron_secret": SecretStr("prod-cron-secret-high-entropy"),
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)  # type: ignore[call-arg]


def test_validate_production_settings_enforces_fail_closed_guards() -> None:
    # Fully configured production settings pass cleanly
    validate_production_settings(_valid_prod_settings())

    # 1. Local storage forbidden
    with pytest.raises(RuntimeError, match="STORAGE_BACKEND=local is forbidden in production"):
        validate_production_settings(_valid_prod_settings(storage_backend="local"))

    # 2. All-zero default dev encryption key forbidden
    with pytest.raises(RuntimeError, match="TOKEN_ENCRYPTION_KEY must be set"):
        validate_production_settings(
            _valid_prod_settings(token_encryption_key=SecretStr(DEFAULT_DEV_TOKEN_ENCRYPTION_KEY))
        )

    # 3. SQLite database forbidden
    with pytest.raises(RuntimeError, match="SQLite DATABASE_URL is forbidden in production"):
        validate_production_settings(
            _valid_prod_settings(database_url="sqlite+aiosqlite:///./prod.db")
        )

    # 4. Login disabled forbidden
    with pytest.raises(RuntimeError, match="AUTH_REQUIRE_LOGIN must be true in production"):
        validate_production_settings(_valid_prod_settings(auth_require_login=False))

    # 5. Missing AUTH_SECRET_KEY forbidden
    with pytest.raises(RuntimeError, match="AUTH_SECRET_KEY must be configured in production"):
        validate_production_settings(_valid_prod_settings(auth_secret_key=SecretStr("")))

    # 6. Missing CRON_SECRET forbidden
    with pytest.raises(RuntimeError, match="CRON_SECRET must be configured in production"):
        validate_production_settings(_valid_prod_settings(cron_secret=SecretStr("")))

    # 7. Placeholder media.example.invalid host forbidden
    with pytest.raises(RuntimeError, match=r"media\.example\.invalid"):
        validate_production_settings(
            _valid_prod_settings(r2_public_base_url="https://media.example.invalid")
        )
    with pytest.raises(RuntimeError, match=r"media\.example\.invalid"):
        validate_production_settings(
            _valid_prod_settings(allowed_media_hosts=["media.example.invalid"])
        )


@pytest.mark.asyncio
async def test_create_app_lifespan_fails_closed_for_insecure_production_config(
    tmp_path: Path,
) -> None:
    insecure_prod = _valid_prod_settings(
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'fail_closed.db').as_posix()}",
    )
    app = create_app(settings=insecure_prod)
    with pytest.raises(RuntimeError, match="SQLite DATABASE_URL is forbidden in production"):
        async with app.router.lifespan_context(app):
            pass


@pytest.mark.asyncio
async def test_production_disables_openapi_strips_loopback_cors_and_sets_security_headers(
    tmp_path: Path,
) -> None:
    prod_settings = _valid_prod_settings(
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'prod_headers.db').as_posix()}",
    )
    prod_storage = _ProbeableStorage(accessible=True)
    prod_app = create_app(settings=prod_settings, storage_override=prod_storage)

    async with prod_app.router.lifespan_context(prod_app):
        async with AsyncClient(
            transport=ASGITransport(app=prod_app), base_url="https://api.studio.example.com"
        ) as client:
            # OpenAPI/Swagger endpoints are disabled in production
            assert (await client.get("/docs")).status_code == 404
            assert (await client.get("/redoc")).status_code == 404
            assert (await client.get("/openapi.json")).status_code == 404

            # Baseline security headers present on API responses
            health_res = await client.get("/healthz")
            assert health_res.status_code == 200
            assert health_res.headers["X-Content-Type-Options"] == "nosniff"
            assert health_res.headers["X-Frame-Options"] == "DENY"
            assert health_res.headers["Referrer-Policy"] == "no-referrer"
            assert health_res.headers.get("X-Request-Id")

            # Production CORS strips localhost & 127.0.0.1 while permitting configured origins
            localhost_preflight = await client.options(
                "/healthz",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert "access-control-allow-origin" not in localhost_preflight.headers

            loopback_preflight = await client.options(
                "/healthz",
                headers={
                    "Origin": "http://127.0.0.1:3000",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert "access-control-allow-origin" not in loopback_preflight.headers

            prod_origin_preflight = await client.options(
                "/healthz",
                headers={
                    "Origin": "https://studio.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert (
                prod_origin_preflight.headers.get("access-control-allow-origin")
                == "https://studio.example.com"
            )

            extra_origin_preflight = await client.options(
                "/healthz",
                headers={
                    "Origin": "https://www.studio.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert (
                extra_origin_preflight.headers.get("access-control-allow-origin")
                == "https://www.studio.example.com"
            )

            # /readyz actively probes S3 storage when s3_endpoint_url is set (Backblaze B2)
            # even when r2_account_id is blank
            ready_res = await client.get("/readyz")
            assert ready_res.status_code == 200
            assert ready_res.json()["checks"]["r2"] == "ok"
            assert prod_storage.probe_count == 1

    # Development keeps OpenAPI enabled
    dev_settings = Settings(
        _env_file=None,
        app_env="development",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'dev_docs.db').as_posix()}",
    )  # type: ignore[call-arg]
    dev_app = create_app(settings=dev_settings, storage_override=_ProbeableStorage())
    async with dev_app.router.lifespan_context(dev_app):
        async with AsyncClient(
            transport=ASGITransport(app=dev_app), base_url="http://127.0.0.1:8000"
        ) as client:
            assert (await client.get("/openapi.json")).status_code == 200


def test_uses_transaction_pooler_detection() -> None:
    assert (
        uses_transaction_pooler(
            "postgresql+asyncpg://postgres.proj:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
        )
        is True
    )
    assert (
        uses_transaction_pooler(
            "postgresql+asyncpg://postgres.proj:pw@aws-0-us-east-1.pooler.supabase.com:5432/postgres"
        )
        is False
    )
    assert uses_transaction_pooler("sqlite+aiosqlite:///./sre_dev.db") is False


def test_s3_client_uses_path_style_addressing_for_supabase_storage_and_b2() -> None:
    client = R2StorageClient(
        account_id="",
        access_key_id="test-key-id",
        secret_access_key="test-secret-key",
        bucket_name="sre-media-prod",
        public_base_url="https://mmegehevpvlnebnulbzm.supabase.co/storage/v1/object/public/sre-media-prod",
        allowed_media_hosts=["mmegehevpvlnebnulbzm.supabase.co"],
        endpoint_url="https://mmegehevpvlnebnulbzm.storage.supabase.co/storage/v1/s3",
        region_name="us-west-1",
    )
    assert client._s3 is not None
    s3_config = client._s3.meta.config.s3
    assert isinstance(s3_config, dict)
    assert s3_config.get("addressing_style") == "path"
