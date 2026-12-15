"""Integration tests for workspace bootstrap, connected account listing, and CORS headers."""

from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from sre.core.config import Settings
from sre.db.base import Base
from sre.main import create_app
from tests.integration.conftest import InMemoryR2Storage


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=key_b64,
        frontend_url="http://localhost:3000",
    )


@pytest.mark.asyncio
async def test_workspace_bootstrap_is_idempotent_and_cors_enabled(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(tmp_path / "ws.db"),
        storage_override=InMemoryR2Storage(),
    )
    async with app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            first = await client.post("/v1/workspaces/bootstrap")
            assert first.status_code == 200
            ws_id = first.json()["workspace_id"]
            assert first.json()["name"] == "Primary Studio"

            second = await client.post("/v1/workspaces/bootstrap")
            assert second.status_code == 200
            assert second.json()["workspace_id"] == ws_id

            accts = await client.get("/v1/workspaces/accounts", headers={"X-Workspace-Id": ws_id})
            assert accts.status_code == 200
            assert accts.json() == []

            cors = await client.options(
                "/v1/posts/prepare",
                headers={
                    "Origin": "http://localhost:3000",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "X-Workspace-Id,Content-Type",
                },
            )
            assert cors.status_code == 200
            assert cors.headers.get("access-control-allow-origin") == "http://localhost:3000"


@pytest.mark.asyncio
async def test_default_app_boots_safely_without_r2_credentials(tmp_path: Path) -> None:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    app = create_app(
        settings=Settings(
            _env_file=None,
            app_env="development",
            database_url=f"sqlite+aiosqlite:///{(tmp_path / 'dev.db').as_posix()}",
            token_encryption_key=key_b64,
        )
    )
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ws_id = (await client.post("/v1/workspaces/bootstrap")).json()["workspace_id"]
            res = await client.post(
                "/v1/media/presign",
                headers={"X-Workspace-Id": ws_id},
                json={"filename": "a.png", "mime_type": "image/png", "byte_size": 128},
            )
            assert res.status_code == 503
