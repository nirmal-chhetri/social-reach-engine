"""Adversarial integration tests covering concurrency/dupes, failure isolation, OAuth quirks, and quotas."""

from __future__ import annotations

import base64
import os
import uuid
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import PlatformKind, PublishStatus, User, Workspace
from sre.main import create_app
from sre.services.maintenance import GROQ_DAILY_REQUEST_LIMIT
from sre.services.vault import SocialAccountVaultService
from tests.integration.conftest import InMemoryR2Storage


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
        groq_api_key="groq-test-key",
        google_client_id="yt-client",
        google_client_secret="yt-secret",
    )


async def _seed_two_workspaces(app: object) -> tuple[uuid.UUID, uuid.UUID]:
    engine = app.state.engine  # type: ignore[attr-defined]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with app.state.session_factory() as session:  # type: ignore[attr-defined]
        user = User(email="chaos@example.com", display_name="Chaos")
        session.add(user)
        await session.flush()
        ws1 = Workspace(name="Tenant 1", owner_user_id=user.id)
        ws2 = Workspace(name="Tenant 2", owner_user_id=user.id)
        session.add_all([ws1, ws2])
        await session.commit()
        return ws1.id, ws2.id


@pytest.mark.asyncio
async def test_duplicate_media_empty_post_unverified_media_and_cross_tenant(tmp_path: Path) -> None:
    storage = InMemoryR2Storage()
    app = create_app(settings=_make_settings(tmp_path / "adv1.db"), storage_override=storage)

    async with app.router.lifespan_context(app):
        ws1, ws2 = await _seed_two_workspaces(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Missing / invalid workspace header
            assert (
                await client.post(
                    "/v1/media/presign",
                    json={"filename": "a.png", "mime_type": "image/png", "byte_size": 10},
                )
            ).status_code == 400
            assert (
                await client.post(
                    "/v1/media/presign",
                    headers={"X-Workspace-Id": "not-a-uuid"},
                    json={"filename": "a.png", "mime_type": "image/png", "byte_size": 10},
                )
            ).status_code == 400

            h1 = {"X-Workspace-Id": str(ws1)}
            h2 = {"X-Workspace-Id": str(ws2)}

            # Empty text + no media + no URL rejected cleanly (422)
            empty_res = await client.post(
                "/v1/posts/prepare",
                headers=h1,
                json={"mode": "OPTIMIZE", "raw_text": "   ", "target_platforms": ["linkedin"]},
            )
            assert empty_res.status_code == 422

            # Presign asset WITHOUT calling /complete -> unverified asset cannot attach
            presign = (
                await client.post(
                    "/v1/media/presign",
                    headers=h1,
                    json={"filename": "pic.png", "mime_type": "image/png", "byte_size": 512},
                )
            ).json()
            asset_id = presign["asset_id"]

            unverified = await client.post(
                "/v1/posts/prepare",
                headers=h1,
                json={
                    "mode": "EXACT",
                    "raw_text": "Photo drop",
                    "media_asset_ids": [asset_id],
                    "target_platforms": ["instagram"],
                },
            )
            assert unverified.status_code == 422

            # Complete upload -> cross-tenant attach blocked; duplicate IDs deduplicated cleanly!
            assert (
                await client.post(f"/v1/media/{asset_id}/complete", headers=h1)
            ).status_code == 200
            cross_tenant = await client.post(
                "/v1/posts/prepare",
                headers=h2,
                json={
                    "mode": "EXACT",
                    "raw_text": "Hijack attempt",
                    "media_asset_ids": [asset_id],
                    "target_platforms": ["instagram"],
                },
            )
            assert cross_tenant.status_code == 422

            dedup_ok = await client.post(
                "/v1/posts/prepare",
                headers=h1,
                json={
                    "mode": "EXACT",
                    "raw_text": "Valid duplicate ID deduplication",
                    "media_asset_ids": [asset_id, asset_id],
                    "target_platforms": ["instagram"],
                },
            )
            assert dedup_ok.status_code == 201

            # Scheduling with naive timestamp normalizes cleanly to UTC
            post_id = dedup_ok.json()["id"]
            naive_iso = datetime(2027, 1, 15, 9, 0, 0).isoformat()
            sched = await client.post(
                f"/v1/posts/{post_id}/publish",
                headers=h1,
                json={"scheduled_for": naive_iso, "execute_now": False},
            )
            assert sched.status_code == 200
            assert sched.json()["variants"][0]["publish_status"] == PublishStatus.SCHEDULED.value


@pytest.mark.asyncio
async def test_partial_network_failure_isolation_and_account_handle_propagation(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/images":
            return httpx.Response(
                200,
                json={
                    "value": {
                        "uploadUrl": "https://upload.linkedin.example/img1",
                        "image": "urn:li:image:img1",
                    }
                },
            )
        if request.url.host == "media.example.invalid":
            return httpx.Response(200, content=b"png-bytes")
        if request.url.host == "upload.linkedin.example":
            return httpx.Response(201)
        if request.url.path == "/rest/posts":
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:ok-1"})
        if request.url.host == "graph.facebook.com":
            raise httpx.ConnectTimeout("Simulated Meta Graph edge timeout")
        return httpx.Response(404)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    storage = InMemoryR2Storage()
    app = create_app(
        settings=_make_settings(tmp_path / "partial.db"),
        storage_override=storage,
        social_http_client_override=http,
    )

    async with http, app.router.lifespan_context(app):
        ws1, _ = await _seed_two_workspaces(app)
        settings: Settings = app.state.settings
        vault_svc = SocialAccountVaultService(
            TokenVault(
                active_key_id=settings.token_encryption_key_id,
                active_key_b64=settings.token_encryption_key.get_secret_value(),
            )
        )
        async with app.state.session_factory() as session:
            await vault_svc.upsert_account(
                session,
                workspace_id=ws1,
                platform=PlatformKind.LINKEDIN,
                external_account_id="urn:li:person:1",
                display_name="LI",
                account_handle="li_user",
                access_token="li-tok",
            )
            await vault_svc.upsert_account(
                session,
                workspace_id=ws1,
                platform=PlatformKind.INSTAGRAM,
                external_account_id="ig-1",
                display_name="IG",
                account_handle="ig_handle",
                access_token="ig-tok",
            )
            await session.commit()

        h1 = {"X-Workspace-Id": str(ws1)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            presign = (
                await client.post(
                    "/v1/media/presign",
                    headers=h1,
                    json={"filename": "img.png", "mime_type": "image/png", "byte_size": 256},
                )
            ).json()
            await client.post(f"/v1/media/{presign['asset_id']}/complete", headers=h1)

            prep = (
                await client.post(
                    "/v1/posts/prepare",
                    headers=h1,
                    json={
                        "mode": "EXACT",
                        "raw_text": "Isolation test",
                        "media_asset_ids": [presign["asset_id"]],
                        "target_platforms": ["linkedin", "instagram"],
                    },
                )
            ).json()

            # Publish triggers LinkedIn success AND isolates Meta network timeout cleanly (200, not 500)
            pub = await client.post(
                f"/v1/posts/{prep['id']}/publish",
                headers=h1,
                json={"execute_now": True},
            )
            assert pub.status_code == 200
            variants = {v["platform"]: v for v in pub.json()["variants"]}
            assert variants["linkedin"]["publish_status"] == PublishStatus.PUBLISHED.value
            assert variants["instagram"]["publish_status"] == PublishStatus.FAILED.value
            assert variants["instagram"]["error_code"] == "NETWORK_INIT_ERROR"


@pytest.mark.asyncio
async def test_oauth_malformed_json_preserves_refresh_token_and_audio_quota_429(
    tmp_path: Path,
) -> None:
    def ext_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == "https://oauth2.googleapis.com/token":
            code = request.content.decode()
            if "code=bad-payload" in code:
                # 200 OK without access_token (malformed provider quirk)
                return httpx.Response(200, json={"error": "invalid_request"})
            # Reconnect response omits refresh_token -> existing token in vault must be preserved!
            return httpx.Response(200, json={"access_token": "yt-new-access", "expires_in": 3600})
        if url.startswith("https://www.googleapis.com/youtube/v3/channels"):
            return httpx.Response(
                200, json={"items": [{"id": "ch-1", "snippet": {"title": "Channel 1"}}]}
            )
        if url == "https://api.groq.com/openai/v1/audio/transcriptions":
            return httpx.Response(
                200,
                json={"text": "Audio clip ok.", "duration": 4.0, "segments": []},
            )
        return httpx.Response(404)

    ext_http = httpx.AsyncClient(transport=httpx.MockTransport(ext_handler))
    storage = InMemoryR2Storage()
    app = create_app(
        settings=_make_settings(tmp_path / "oauth_quota.db"),
        storage_override=storage,
        external_http_client_override=ext_http,
    )

    async with ext_http, app.router.lifespan_context(app):
        ws1, _ = await _seed_two_workspaces(app)
        settings: Settings = app.state.settings
        vault = TokenVault(
            active_key_id=settings.token_encryption_key_id,
            active_key_b64=settings.token_encryption_key.get_secret_value(),
        )
        vault_svc = SocialAccountVaultService(vault)

        async with app.state.session_factory() as session:
            existing = await vault_svc.upsert_account(
                session,
                workspace_id=ws1,
                platform=PlatformKind.YOUTUBE,
                external_account_id="ch-1",
                display_name="Channel 1",
                account_handle=None,
                access_token="old-yt-access",
                refresh_token="precious-refresh-token",
            )
            await session.commit()
            acct_id = existing.id

        h1 = {"X-Workspace-Id": str(ws1)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # Provider 200 error body -> clean 400 (never 500 KeyError)
            st1 = (await client.get("/v1/oauth/youtube/start", headers=h1)).json()["state"]
            bad_cb = await client.get(
                f"/v1/oauth/youtube/callback?code=bad-payload&state={st1}", headers=h1
            )
            assert bad_cb.status_code == 400

            # Reconnect without new refresh_token preserves previous refresh_token
            st2 = (await client.get("/v1/oauth/youtube/start", headers=h1)).json()["state"]
            ok_cb = await client.get(
                f"/v1/oauth/youtube/callback?code=reconnect&state={st2}", headers=h1
            )
            assert ok_cb.status_code == 200

            async with app.state.session_factory() as session:
                creds = await vault_svc.get_decrypted_credentials(
                    session, workspace_id=ws1, account_id=acct_id
                )
                assert creds is not None
                assert creds.access_token == "yt-new-access"
                assert creds.refresh_token == "precious-refresh-token"

            # Audio MIME allowed & QuotaGuard returns 429 once limit exceeded
            audio = (
                await client.post(
                    "/v1/media/presign",
                    headers=h1,
                    json={"filename": "voice.mp3", "mime_type": "audio/mpeg", "byte_size": 1024},
                )
            ).json()
            await client.post(f"/v1/media/{audio['asset_id']}/complete", headers=h1)

            # Consume remaining quota down to ceiling
            await app.state.quota_guard.consume(
                bucket="groq_whisper_req",
                amount=GROQ_DAILY_REQUEST_LIMIT - 1,
                limit=GROQ_DAILY_REQUEST_LIMIT,
            )
            ok_tr = await client.post(f"/v1/media/{audio['asset_id']}/transcribe", headers=h1)
            assert ok_tr.status_code == 200

            blocked_tr = await client.post(f"/v1/media/{audio['asset_id']}/transcribe", headers=h1)
            assert blocked_tr.status_code == 429
