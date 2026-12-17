"""Integration & unit tests for pre-deploy production security and readiness hardening."""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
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


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign_es256_jwt(
    private_key: ec.EllipticCurvePrivateKey,
    *,
    kid: str,
    claims: dict[str, Any],
) -> str:
    header_b64 = _b64url(
        json.dumps({"alg": "ES256", "typ": "JWT", "kid": kid}, separators=(",", ":")).encode()
    )
    payload_b64 = _b64url(json.dumps(claims, separators=(",", ":")).encode())
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    der_sig = private_key.sign(signing_input, ec.ECDSA(hashes.SHA256()))
    r_int, s_int = decode_dss_signature(der_sig)
    raw_sig = r_int.to_bytes(32, "big") + s_int.to_bytes(32, "big")
    return f"{header_b64}.{payload_b64}.{_b64url(raw_sig)}"


@pytest.mark.asyncio
async def test_supabase_es256_jwks_bootstrap_and_authenticated_routes(tmp_path: Path) -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    pub_nums = private_key.public_key().public_numbers()
    kid = "sb-es256-test-kid"
    jwks_payload = {
        "keys": [
            {
                "alg": "ES256",
                "crv": "P-256",
                "kty": "EC",
                "use": "sig",
                "kid": kid,
                "x": _b64url(pub_nums.x.to_bytes(32, "big")),
                "y": _b64url(pub_nums.y.to_bytes(32, "big")),
            }
        ]
    }
    supabase_url = "https://projtest.supabase.co"

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == f"{supabase_url}/auth/v1/.well-known/jwks.json":
            return httpx.Response(200, json=jwks_payload)
        return httpx.Response(404)

    settings = _valid_prod_settings(
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'sb_es256.db').as_posix()}",
        supabase_url=supabase_url,
        supabase_jwt_secret=SecretStr(""),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(_mock_handler)) as mock_http:
        app = create_app(
            settings=settings,
            storage_override=_ProbeableStorage(accessible=True),
            external_http_client_override=mock_http,
        )
        async with app.router.lifespan_context(app):
            # Create SQLite tables since app_env="production" does not auto-create_all
            from sre.db.base import Base

            async with app.state.engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

            valid_jwt = _sign_es256_jwt(
                private_key,
                kid=kid,
                claims={
                    "sub": "a1b2c3d4-0000-4000-8000-000000000001",
                    "email": "creator@example.com",
                    "role": "authenticated",
                    "iss": f"{supabase_url}/auth/v1",
                    "exp": int(time.time()) + 3600,
                },
            )
            expired_jwt = _sign_es256_jwt(
                private_key,
                kid=kid,
                claims={
                    "sub": "a1b2c3d4-0000-4000-8000-000000000001",
                    "email": "creator@example.com",
                    "role": "authenticated",
                    "iss": f"{supabase_url}/auth/v1",
                    "exp": int(time.time()) - 60,
                },
            )
            tampered_jwt = valid_jwt[:-4] + ("AAAA" if not valid_jwt.endswith("AAAA") else "BBBB")

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="https://api.studio.example.com"
            ) as client:
                # 1. Bootstrap succeeds with Supabase ES256 Bearer token and provisions workspace
                boot1 = await client.post(
                    "/v1/workspaces/bootstrap",
                    headers={"Authorization": f"Bearer {valid_jwt}"},
                )
                assert boot1.status_code == 200
                ws_id = boot1.json()["workspace_id"]
                assert boot1.json()["auth_required"] is True

                # 2. Second bootstrap is idempotent and returns same workspace_id
                boot2 = await client.post(
                    "/v1/workspaces/bootstrap",
                    headers={"Authorization": f"Bearer {valid_jwt}"},
                )
                assert boot2.status_code == 200
                assert boot2.json()["workspace_id"] == ws_id

                # 3. Authenticated workspace API calls succeed with same ES256 token
                accts = await client.get(
                    "/v1/workspaces/accounts",
                    headers={"Authorization": f"Bearer {valid_jwt}", "X-Workspace-Id": ws_id},
                )
                assert accts.status_code == 200

                byok = await client.get(
                    "/v1/workspaces/byok",
                    headers={"Authorization": f"Bearer {valid_jwt}", "X-Workspace-Id": ws_id},
                )
                assert byok.status_code == 200
                assert byok.json()["plan_tier"] == "free"

                # 4. Tampered & expired ES256 tokens rejected with 401
                bad_sig = await client.post(
                    "/v1/workspaces/bootstrap",
                    headers={"Authorization": f"Bearer {tampered_jwt}"},
                )
                assert bad_sig.status_code == 401

                expired_res = await client.post(
                    "/v1/workspaces/bootstrap",
                    headers={"Authorization": f"Bearer {expired_jwt}"},
                )
                assert expired_res.status_code == 401

                # 5. Unconfigured OAuth channels return clean 422 copy without leaking internal .env paths or env vars
                for plat in ("linkedin", "instagram", "facebook", "youtube", "tiktok"):
                    oauth_res = await client.get(
                        f"/v1/oauth/{plat}/start",
                        headers={"Authorization": f"Bearer {valid_jwt}", "X-Workspace-Id": ws_id},
                    )
                    assert oauth_res.status_code == 422
                    detail = oauth_res.json()["detail"]
                    assert "not configured" in detail.lower()
                    assert ".env" not in detail.lower()
                    assert "client_secret" not in detail.lower()
                    assert "client_id" not in detail.lower()
                    assert "app_secret" not in detail.lower()
                    assert "client_key" not in detail.lower()
