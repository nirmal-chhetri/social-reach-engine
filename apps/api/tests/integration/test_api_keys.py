"""Integration tests for scoped workspace API keys, redaction, and Alembic migration 0003."""

from __future__ import annotations

import base64
import json
import logging
import os
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from sre.core.config import Settings
from sre.core.logging import JsonFormatter, redact_value
from sre.core.security import create_session_token, resolve_auth_secret
from sre.db.base import Base
from sre.db.models import User, Workspace, WorkspaceApiKey
from sre.main import create_app
from sre.mcp.security import build_api_key_service
from sre.services.api_keys import ApiKeyAuthError
from tests.integration.conftest import InMemoryR2Storage


def _make_settings(db_path: Path, *, auth_require_login: bool = True) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path}",
        token_encryption_key_id="k1",
        token_encryption_key=SecretStr(key_b64),
        auth_secret_key=SecretStr("test-api-keys-secret-pepper-32bytes"),
        auth_require_login=auth_require_login,
        r2_public_base_url="https://media.example.invalid",
        allowed_media_hosts=["media.example.invalid"],
    )


async def _seed_workspace(
    app,
    *,
    email: str,
    name: str,
) -> tuple[uuid.UUID, uuid.UUID, str]:
    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with app.state.session_factory() as session:
        user = User(email=email, display_name=name)
        session.add(user)
        await session.flush()
        workspace = Workspace(name=name, owner_user_id=user.id)
        session.add(workspace)
        await session.commit()
        secret = resolve_auth_secret(
            app.state.settings.auth_secret_key.get_secret_value(),
            fallback_seed=app.state.settings.token_encryption_key.get_secret_value(),
            require_explicit=True,
        )
        jwt_token = create_session_token(
            user_id=user.id,
            workspace_id=workspace.id,
            email=email,
            secret=secret,
        )
        return user.id, workspace.id, jwt_token


@pytest.mark.asyncio
async def test_api_key_lifecycle_tenant_isolation_and_secret_hygiene(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path / "api_keys.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        _, ws_a, jwt_a = await _seed_workspace(app, email="owner-a@test.dev", name="Studio A")
        _, _ws_b, jwt_b = await _seed_workspace(app, email="owner-b@test.dev", name="Studio B")

        headers_a = {"Authorization": f"Bearer {jwt_a}"}
        headers_b = {"Authorization": f"Bearer {jwt_b}"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Create key with default scopes -> ["read", "draft"]
            create_resp = await client.post(
                "/v1/workspaces/api-keys",
                headers=headers_a,
                json={"name": "AI Video Pipeline"},
            )
            assert create_resp.status_code == 201
            assert create_resp.headers.get("cache-control") == "no-store"
            created = create_resp.json()
            raw_key = created["api_key"]
            assert raw_key.startswith("sre_mcp_")
            assert created["key_prefix"] == raw_key[:12]
            assert created["scopes"] == ["read", "draft"]
            assert "key_hash" not in created
            key_id = created["id"]

            # Verify raw key is NOT stored in DB; only HMAC-SHA256 hash is persisted
            async with app.state.session_factory() as session:
                row = (
                    await session.execute(
                        select(WorkspaceApiKey).where(WorkspaceApiKey.id == uuid.UUID(key_id))
                    )
                ).scalar_one()
                assert row.key_hash != raw_key
                assert len(row.key_hash) == 64

            # List keys returns metadata only (never raw key or hash)
            list_resp = await client.get("/v1/workspaces/api-keys", headers=headers_a)
            assert list_resp.status_code == 200
            assert list_resp.headers.get("cache-control") == "no-store"
            items = list_resp.json()
            assert len(items) == 1
            assert "api_key" not in items[0]
            assert "key_hash" not in items[0]
            assert items[0]["name"] == "AI Video Pipeline"

            # Cross-tenant isolation: workspace B sees 0 keys and cannot revoke workspace A's key
            list_b = await client.get("/v1/workspaces/api-keys", headers=headers_b)
            assert list_b.status_code == 200
            assert list_b.json() == []

            cross_del = await client.delete(f"/v1/workspaces/api-keys/{key_id}", headers=headers_b)
            assert cross_del.status_code == 404

            # Validation errors: unsupported scope rejected with 422
            bad_scope = await client.post(
                "/v1/workspaces/api-keys",
                headers=headers_a,
                json={"name": "Bad Key", "scopes": ["admin"]},
            )
            assert bad_scope.status_code == 422

            # Authenticate active key cleanly
            key_service = build_api_key_service(settings)
            async with app.state.session_factory() as session:
                authed = await key_service.authenticate_key(session, raw_key=raw_key)
                assert authed.workspace_id == ws_a
                assert authed.scopes == frozenset({"read", "draft"})
                await session.commit()

            # Revoke key and verify immediate auth rejection
            del_resp = await client.delete(f"/v1/workspaces/api-keys/{key_id}", headers=headers_a)
            assert del_resp.status_code == 200
            assert del_resp.json()["revoked_at"] is not None

            async with app.state.session_factory() as session:
                with pytest.raises(ApiKeyAuthError, match="revoked"):
                    await key_service.authenticate_key(session, raw_key=raw_key)

            # Expired key fails authentication
            exp_resp = await client.post(
                "/v1/workspaces/api-keys",
                headers=headers_a,
                json={"name": "Expiring Key", "expires_in_days": 1},
            )
            assert exp_resp.status_code == 201
            exp_raw = exp_resp.json()["api_key"]
            exp_id = uuid.UUID(exp_resp.json()["id"])
            async with app.state.session_factory() as session:
                exp_row = (
                    await session.execute(
                        select(WorkspaceApiKey).where(WorkspaceApiKey.id == exp_id)
                    )
                ).scalar_one()
                exp_row.expires_at = datetime.now(UTC) - timedelta(minutes=5)
                await session.commit()

            async with app.state.session_factory() as session:
                with pytest.raises(ApiKeyAuthError, match="expired"):
                    await key_service.authenticate_key(session, raw_key=exp_raw)


def test_logging_redacts_mcp_api_keys_and_key_hashes() -> None:
    fake_token = "sre_mcp_SuperSecretTokenValue1234567890"
    scrubbed = redact_value(
        {
            "message": f"Authorization Bearer {fake_token}",
            "key_hash": "deadbeef" * 8,
            "api_key": fake_token,
            "nested": [f"leak={fake_token}"],
        }
    )
    assert fake_token not in json.dumps(scrubbed)
    assert scrubbed["key_hash"] == "[REDACTED]"
    assert scrubbed["api_key"] == "[REDACTED]"
    assert "sre_mcp_[REDACTED]" in scrubbed["message"]

    formatter = JsonFormatter()
    record = logging.LogRecord(
        name="sre.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=f"Attempted auth with {fake_token}",
        args=(),
        exc_info=None,
    )
    rendered = formatter.format(record)
    assert fake_token not in rendered
    assert "sre_mcp_[REDACTED]" in rendered


def test_alembic_migration_0003_upgrade_downgrade_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_roundtrip.db"
    api_dir = Path(__file__).resolve().parents[2]
    alembic_cfg = AlembicConfig(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file}")

    alembic_command.upgrade(alembic_cfg, "0003_workspace_api_keys")
    with sqlite3.connect(db_file) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        indexes = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        assert "workspace_api_keys" in tables
        assert "idx_workspace_api_keys_workspace_id" in indexes

    alembic_command.downgrade(alembic_cfg, "0002_multi_account_saas")
    with sqlite3.connect(db_file) as conn:
        tables_after_down = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "workspace_api_keys" not in tables_after_down

    alembic_command.upgrade(alembic_cfg, "0003_workspace_api_keys")
    with sqlite3.connect(db_file) as conn:
        tables_after_reup = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert "workspace_api_keys" in tables_after_reup
