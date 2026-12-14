"""Integration tests covering DB vault isolation, Alembic migration, health, and media presign."""

from __future__ import annotations

import base64
import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, inspect

from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import PlatformKind, User, Workspace
from sre.main import create_app
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import FakeRedis, InMemoryR2Storage


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=key_b64,
        r2_account_id="test-acct",
        r2_bucket_name="sre-test",
        r2_public_base_url="https://media.example.invalid",
        allowed_media_hosts=["media.example.invalid"],
    )


async def _seed_workspace(app: object) -> tuple[uuid.UUID, uuid.UUID]:
    engine = app.state.engine  # type: ignore[attr-defined]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = app.state.session_factory  # type: ignore[attr-defined]
    async with session_factory() as session:
        user = User(email="founder@example.com", display_name="Founder")
        session.add(user)
        await session.flush()

        ws_primary = Workspace(name="Primary Workspace", owner_user_id=user.id)
        ws_other = Workspace(name="Secondary Workspace", owner_user_id=user.id)
        session.add_all([ws_primary, ws_other])
        await session.commit()
        return ws_primary.id, ws_other.id


@pytest.mark.asyncio
async def test_health_and_readiness_ok_and_degraded(tmp_path: Path) -> None:
    storage = InMemoryR2Storage(bucket_accessible=True)
    redis = FakeRedis(healthy=True)
    app = create_app(
        settings=_make_settings(tmp_path / "ready.db"),
        storage_override=storage,
        redis_override=redis,
        enforce_r2_readiness=True,
    )

    async with app.router.lifespan_context(app):
        await _seed_workspace(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res_live = await client.get("/healthz", headers={"X-Request-Id": "req-abc"})
            assert res_live.status_code == 200
            assert res_live.json() == {"status": "ok"}
            assert res_live.headers["X-Request-Id"] == "req-abc"

            res_ready = await client.get("/readyz")
            assert res_ready.status_code == 200
            assert res_ready.json() == {
                "status": "ready",
                "checks": {"db": "ok", "redis": "ok", "r2": "ok"},
            }

            storage.bucket_accessible = False
            redis.healthy = False
            res_degraded = await client.get("/readyz")
            assert res_degraded.status_code == 503
            assert res_degraded.json() == {
                "status": "degraded",
                "checks": {"db": "ok", "redis": "error", "r2": "error"},
            }


@pytest.mark.asyncio
async def test_vault_persistence_and_workspace_isolation(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(tmp_path / "vault.db"),
        storage_override=InMemoryR2Storage(),
    )
    async with app.router.lifespan_context(app):
        ws_primary, ws_other = await _seed_workspace(app)
        settings: Settings = app.state.settings
        vault_svc = SocialAccountVaultService(
            TokenVault(
                active_key_id=settings.token_encryption_key_id,
                active_key_b64=settings.token_encryption_key.get_secret_value(),
            )
        )
        async with app.state.session_factory() as session:
            acct = await vault_svc.upsert_account(
                session,
                workspace_id=ws_primary,
                platform=PlatformKind.LINKEDIN,
                external_account_id="li-123",
                display_name="Founder LinkedIn",
                account_handle="@founder",
                access_token="plaintext-li-access",
                refresh_token="plaintext-li-refresh",
                scopes=["w_member_social"],
            )
            await session.commit()

            assert b"plaintext-li-access" not in acct.encrypted_access_token
            creds = await vault_svc.get_decrypted_credentials(
                session, workspace_id=ws_primary, account_id=acct.id
            )
            assert creds is not None
            assert creds.access_token == "plaintext-li-access"
            assert creds.refresh_token == "plaintext-li-refresh"

            # Cross-workspace read must return None
            leaked = await vault_svc.get_decrypted_credentials(
                session, workspace_id=ws_other, account_id=acct.id
            )
            assert leaked is None


@pytest.mark.asyncio
async def test_media_presign_complete_and_tenant_isolation(tmp_path: Path) -> None:
    storage = InMemoryR2Storage()
    app = create_app(
        settings=_make_settings(tmp_path / "media.db"),
        storage_override=storage,
    )
    async with app.router.lifespan_context(app):
        ws_primary, ws_other = await _seed_workspace(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            bad_mime = await client.post(
                "/v1/media/presign",
                headers={"X-Workspace-Id": str(ws_primary)},
                json={
                    "filename": "payload.exe",
                    "mime_type": "application/x-msdownload",
                    "byte_size": 1024,
                },
            )
            assert bad_mime.status_code == 422

            presign_res = await client.post(
                "/v1/media/presign",
                headers={"X-Workspace-Id": str(ws_primary)},
                json={
                    "filename": "launch demo.mp4",
                    "mime_type": "video/mp4",
                    "byte_size": 4096,
                },
            )
            assert presign_res.status_code == 201
            body = presign_res.json()
            asset_id = body["asset_id"]
            assert body["r2_key"].startswith(f"workspaces/{ws_primary}/assets/{asset_id}/")

            # Another workspace cannot complete or hijack this asset
            forbidden_complete = await client.post(
                f"/v1/media/{asset_id}/complete",
                headers={"X-Workspace-Id": str(ws_other)},
            )
            assert forbidden_complete.status_code == 404

            complete_res = await client.post(
                f"/v1/media/{asset_id}/complete",
                headers={"X-Workspace-Id": str(ws_primary)},
            )
            assert complete_res.status_code == 200
            completed = complete_res.json()
            assert completed["upload_verified"] is True
            assert completed["byte_size"] == 4096
            assert completed["public_url"].startswith("https://media.example.invalid/")


def test_alembic_initial_migration_applies_cleanly(tmp_path: Path) -> None:
    api_dir = Path(__file__).resolve().parents[2]
    db_file = tmp_path / "alembic_test.db"

    cfg = Config(str(api_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(api_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file.as_posix()}")
    command.upgrade(cfg, "head")

    sync_engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    tables = set(inspect(sync_engine).get_table_names())
    sync_engine.dispose()

    expected = {
        "users",
        "workspaces",
        "social_accounts",
        "media_assets",
        "posts",
        "post_media_assets",
        "post_variants",
        "post_metrics",
        "style_memory",
        "trend_signals",
    }
    assert expected.issubset(tables)
