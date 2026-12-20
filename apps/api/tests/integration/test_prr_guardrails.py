"""Stage 4 PRR guardrail tests: token refresh daemon, Redis/local quota limits, and jitter retries."""

from __future__ import annotations

import base64
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import PlatformKind, SocialAccount, User, Workspace
from sre.main import create_app
from sre.services.maintenance import QuotaExceededError, QuotaGuard, retry_async_with_jitter
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path.as_posix()}",
        token_encryption_key_id="k1",
        token_encryption_key=key_b64,
        cron_secret="top-secret-cron-token",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [401, 503])
async def test_token_refresh_distinguishes_revocation_from_outage(
    tmp_path: Path,
    status_code: int,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v25.0/oauth/access_token":
            fb_tok = request.url.params.get("fb_exchange_token")
            if fb_tok == "old-ig-tok":
                return httpx.Response(
                    200, json={"access_token": "fresh-ig-tok-60d", "expires_in": 5184000}
                )
            return httpx.Response(400, json={"error": "revoked"})
        if request.url.host == "www.linkedin.com":
            return httpx.Response(status_code, json={"error": "invalid_grant"})
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    app = create_app(
        settings=_make_settings(tmp_path / "cron.db"),
        storage_override=InMemoryR2Storage(),
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        settings: Settings = app.state.settings
        vault = TokenVault(
            active_key_id=settings.token_encryption_key_id,
            active_key_b64=settings.token_encryption_key.get_secret_value(),
        )
        vault_svc = SocialAccountVaultService(vault)

        async with app.state.session_factory() as session:
            user = User(email="ops@example.com", display_name="Ops")
            session.add(user)
            await session.flush()
            ws = Workspace(name="Ops WS", owner_user_id=user.id)
            session.add(ws)
            await session.flush()

            # Expiring IG token (in 2 days) -> should rotate
            ig_acct = await vault_svc.upsert_account(
                session,
                workspace_id=ws.id,
                platform=PlatformKind.INSTAGRAM,
                external_account_id="ig-1",
                display_name="IG Expiring",
                account_handle="ig",
                access_token="old-ig-tok",
                refresh_token="old-ig-tok",
                token_expires_at=datetime.now(UTC) + timedelta(days=2),
            )
            # Expiring LinkedIn token returning 401 -> marked revoked
            li_acct = await vault_svc.upsert_account(
                session,
                workspace_id=ws.id,
                platform=PlatformKind.LINKEDIN,
                external_account_id="li-1",
                display_name="LI Revoked",
                account_handle="li",
                access_token="li-old",
                refresh_token="li-revoked-ref",
                token_expires_at=datetime.now(UTC) + timedelta(days=1),
            )
            # Healthy IG token expiring in 45 days -> skipped
            await vault_svc.upsert_account(
                session,
                workspace_id=ws.id,
                platform=PlatformKind.FACEBOOK,
                external_account_id="fb-1",
                display_name="FB Healthy",
                account_handle="fb",
                access_token="fb-ok",
                token_expires_at=datetime.now(UTC) + timedelta(days=45),
            )
            await session.commit()
            ws_id, ig_id, li_id = ws.id, ig_acct.id, li_acct.id

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            unauth = await client.post("/v1/internal/cron/refresh-tokens")
            assert unauth.status_code == 401

            res = await client.post(
                "/v1/internal/cron/refresh-tokens?within_days=7",
                headers={"X-Cron-Secret": "top-secret-cron-token"},
            )
            assert res.status_code == 200
            assert res.json() == {
                "scanned": 2,
                "refreshed": 1,
                "revoked": int(status_code == 401),
                "failed": int(status_code == 503),
                "skipped": 0,
            }

        async with app.state.session_factory() as session:
            creds = await vault_svc.get_decrypted_credentials(
                session, workspace_id=ws_id, account_id=ig_id
            )
            assert creds is not None
            assert creds.access_token == "fresh-ig-tok-60d"

            revoked_row = (
                await session.execute(select(SocialAccount).where(SocialAccount.id == li_id))
            ).scalar_one()
            assert revoked_row.status == ("revoked" if status_code == 401 else "active")


@pytest.mark.asyncio
async def test_quota_guard_and_retry_with_jitter() -> None:
    guard = QuotaGuard()
    assert await guard.consume(bucket="groq_whisper_req", amount=99, limit=100) == 99
    assert await guard.consume(bucket="groq_whisper_req", amount=1, limit=100) == 100
    with pytest.raises(QuotaExceededError, match="Daily quota exhausted"):
        await guard.consume(bucket="groq_whisper_req", amount=1, limit=100)

    attempts = 0

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise TimeoutError("transient")
        return "recovered"

    result = await retry_async_with_jitter(flaky, max_attempts=3, base_delay_sec=0.001)
    assert result == "recovered"
    assert attempts == 3
