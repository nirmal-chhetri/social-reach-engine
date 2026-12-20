"""End-to-end Milestone 2 integration tests: Exact Mode, compatibility gate, and safe publish."""

from __future__ import annotations

import asyncio
import base64
import os
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text, update

from sre.core.config import Settings
from sre.core.security import TokenVault
from sre.db.base import Base
from sre.db.models import (
    MediaAsset,
    PlatformKind,
    Post,
    PostMediaAsset,
    PostVariant,
    PublishStatus,
    User,
    Workspace,
)
from sre.main import create_app
from sre.services.maintenance import MediaCleanupService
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
    )


async def _seed_workspace_and_accounts(app: object) -> uuid.UUID:
    engine = app.state.engine  # type: ignore[attr-defined]
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = app.state.session_factory  # type: ignore[attr-defined]
    settings: Settings = app.state.settings  # type: ignore[attr-defined]
    vault_svc = SocialAccountVaultService(
        TokenVault(
            active_key_id=settings.token_encryption_key_id,
            active_key_b64=settings.token_encryption_key.get_secret_value(),
        )
    )

    async with session_factory() as session:
        user = User(email="creator@example.com", display_name="Creator")
        session.add(user)
        await session.flush()

        ws = Workspace(name="Creator Studio", owner_user_id=user.id)
        session.add(ws)
        await session.flush()

        await vault_svc.upsert_account(
            session,
            workspace_id=ws.id,
            platform=PlatformKind.LINKEDIN,
            external_account_id="urn:li:person:founder1",
            display_name="Founder LinkedIn",
            account_handle="founder1",
            access_token="li-secret-token",
            scopes=["w_member_social"],
        )
        await vault_svc.upsert_account(
            session,
            workspace_id=ws.id,
            platform=PlatformKind.INSTAGRAM,
            external_account_id="ig-acct-1",
            display_name="Founder IG",
            account_handle="founderig",
            access_token="ig-secret-token",
            scopes=["instagram_content_publish"],
        )
        await session.commit()
        return ws.id


@pytest.mark.asyncio
async def test_exact_mode_compatibility_gate_and_idempotent_publish(tmp_path: Path) -> None:
    outbound_calls: list[tuple[str, str]] = []

    def social_handler(request: httpx.Request) -> httpx.Response:
        outbound_calls.append((request.method, request.url.path))
        if request.url.path == "/rest/posts":
            return httpx.Response(201, headers={"x-restli-id": "urn:li:share:999"})
        return httpx.Response(404)

    social_http = httpx.AsyncClient(transport=httpx.MockTransport(social_handler))
    app = create_app(
        settings=_make_settings(tmp_path / "posts.db"),
        storage_override=InMemoryR2Storage(),
        social_http_client_override=social_http,
    )

    async with social_http, app.router.lifespan_context(app):
        ws_id = await _seed_workspace_and_accounts(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {"X-Workspace-Id": str(ws_id)}

            raw_copy = "Zero-fluff engineering update: shipping Milestone 2 cleanly."
            prep = await client.post(
                "/v1/posts/prepare",
                headers=headers,
                json={
                    "mode": "EXACT",
                    "raw_text": raw_copy,
                    "target_platforms": ["linkedin", "instagram", "x"],
                },
            )
            assert prep.status_code == 201
            post_data = prep.json()
            post_id = post_data["id"]

            # Exact Mode invariant: verbatim copy across every platform
            assert all(v["adapted_text"] == raw_copy for v in post_data["variants"])

            # Exact Mode forbids mutating adapted_text
            bad_patch = await client.patch(
                f"/v1/posts/{post_id}/variants/linkedin",
                headers=headers,
                json={"adapted_text": "AI rewritten fluff!"},
            )
            assert bad_patch.status_code == 422

            # Instagram text-only error must block publish
            blocked = await client.post(
                f"/v1/posts/{post_id}/publish",
                headers=headers,
                json={"execute_now": True},
            )
            assert blocked.status_code == 422
            assert "IG_MEDIA_REQUIRED" in blocked.text

            # Disable Instagram cleanly via Pre-Flight Review override
            skip_ig = await client.patch(
                f"/v1/posts/{post_id}/variants/instagram",
                headers=headers,
                json={"is_enabled": False},
            )
            assert skip_ig.status_code == 200
            assert skip_ig.json()["is_enabled"] is False

            # Publish immediately across LinkedIn + X Assisted
            pub = await client.post(
                f"/v1/posts/{post_id}/publish",
                headers=headers,
                json={"execute_now": True},
            )
            assert pub.status_code == 200
            variants = {v["platform"]: v for v in pub.json()["variants"]}

            assert variants["linkedin"]["publish_status"] == PublishStatus.PUBLISHED.value
            assert (
                variants["linkedin"]["release_url"]
                == "https://www.linkedin.com/feed/update/urn:li:share:999"
            )
            assert variants["x"]["publish_status"] == PublishStatus.ASSISTED_READY.value
            assert variants["x"]["release_url"].startswith("https://twitter.com/intent/tweet?text=")
            assert variants["instagram"]["publish_status"] == PublishStatus.DRAFT.value

            li_posts_count = sum(1 for m, p in outbound_calls if m == "POST" and p == "/rest/posts")
            assert li_posts_count == 1

            # Duplicate worker step must be strictly idempotent (zero second HTTP POST)
            li_variant_id = variants["linkedin"]["id"]
            replay = await client.post(
                f"/v1/posts/variants/{li_variant_id}/step",
                headers=headers,
            )
            assert replay.status_code == 200
            assert replay.json()["publish_status"] == PublishStatus.PUBLISHED.value
            assert sum(1 for m, p in outbound_calls if m == "POST" and p == "/rest/posts") == 1


@pytest.mark.asyncio
async def test_linkedin_timeout_persists_unknown_outcome_and_blocks_double_post(
    tmp_path: Path,
) -> None:
    attempt_count = 0

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempt_count
        if request.url.path == "/rest/posts":
            attempt_count += 1
            raise httpx.ReadTimeout("Upstream network drop")
        return httpx.Response(404)

    social_http = httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler))
    app = create_app(
        settings=_make_settings(tmp_path / "timeout.db"),
        storage_override=InMemoryR2Storage(),
        social_http_client_override=social_http,
    )

    async with social_http, app.router.lifespan_context(app):
        ws_id = await _seed_workspace_and_accounts(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            headers = {"X-Workspace-Id": str(ws_id)}
            prep = await client.post(
                "/v1/posts/prepare",
                headers=headers,
                json={
                    "mode": "OPTIMIZE",
                    "raw_text": "Timeout resilience check",
                    "target_platforms": ["linkedin"],
                },
            )
            post_id = prep.json()["id"]
            li_id = prep.json()["variants"][0]["id"]

            pub = await client.post(
                f"/v1/posts/{post_id}/publish",
                headers=headers,
                json={"execute_now": True},
            )
            assert pub.status_code == 200
            assert (
                pub.json()["variants"][0]["publish_status"] == PublishStatus.UNKNOWN_OUTCOME.value
            )
            assert attempt_count == 1

            # Subsequent retry refuses to double-post
            retry = await client.post(f"/v1/posts/variants/{li_id}/step", headers=headers)
            assert retry.status_code == 200
            assert retry.json()["publish_status"] == PublishStatus.UNKNOWN_OUTCOME.value
            assert attempt_count == 1


@pytest.mark.asyncio
async def test_overlapping_dispatch_and_stale_claim(tmp_path: Path) -> None:
    writes = 0

    async def handle(request: httpx.Request) -> httpx.Response:
        nonlocal writes
        assert request.url.path == "/rest/posts"
        writes += 1
        await asyncio.sleep(0.05)
        return httpx.Response(201, headers={"x-restli-id": "urn:li:share:1"})

    social = AsyncClient(transport=httpx.MockTransport(handle))
    settings = _make_settings(tmp_path / "workers.db")
    app = create_app(
        settings=settings, storage_override=InMemoryR2Storage(), social_http_client_override=social
    )
    async with social, app.router.lifespan_context(app):
        ws = await _seed_workspace_and_accounts(app)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as api:
            headers = {"X-Workspace-Id": str(ws)}
            cron = {"X-Cron-Secret": settings.cron_secret.get_secret_value()}
            prep = await api.post(
                "/v1/posts/prepare",
                headers=headers,
                json={
                    "mode": "EXACT",
                    "raw_text": "single write",
                    "target_platforms": ["linkedin"],
                },
            )
            post = prep.json()
            variant_id = uuid.UUID(post["variants"][0]["id"])
            publish = await api.post(
                f"/v1/posts/{post['id']}/publish", headers=headers, json={"execute_now": False}
            )
            assert publish.status_code == 200
            dispatch = "/v1/internal/cron/dispatch-scheduled"
            responses = await asyncio.gather(
                api.post(dispatch, headers=cron), api.post(dispatch, headers=cron)
            )
            assert all(response.status_code == 200 for response in responses)
            assert writes == 1
            async with app.state.session_factory() as session:
                await session.execute(
                    update(PostVariant)
                    .where(PostVariant.id == variant_id)
                    .values(
                        publish_status=PublishStatus.ARMING_FINALIZE,
                        updated_at=datetime.now(UTC) - timedelta(hours=1),
                    )
                )
                await session.commit()
            recovered = await api.post(dispatch, headers=cron)
            assert recovered.json()["unknown_outcome"] == 1
            assert writes == 1


@pytest.mark.asyncio
async def test_cleanup_keeps_attached_assets_and_removes_abandoned_objects(tmp_path: Path) -> None:
    storage = InMemoryR2Storage()
    app = create_app(settings=_make_settings(tmp_path / "cleanup.db"), storage_override=storage)
    async with app.router.lifespan_context(app):
        ws = await _seed_workspace_and_accounts(app)
        async with app.state.session_factory() as session:
            await session.execute(text("PRAGMA foreign_keys=ON"))
            post = Post(workspace_id=ws, status="published")
            assets = []
            for name in ("attached", "unused", "cover"):
                asset_id = uuid.uuid4()
                asset = MediaAsset(
                    id=asset_id,
                    workspace_id=ws,
                    r2_key=f"workspaces/{ws}/assets/{asset_id}/{name}",
                    mime_type="image/jpeg",
                    byte_size=20,
                    created_at=datetime.now(UTC) - timedelta(days=15),
                )
                storage.raw_bytes_by_key[asset.r2_key] = b"media"
                assets.append(asset)
            assets[1].subtitle_r2_key = assets[1].r2_key + ".srt"
            storage.raw_bytes_by_key[assets[1].subtitle_r2_key] = b"subtitle"
            session.add_all([post, *assets])
            await session.flush()
            session.add(PostMediaAsset(post_id=post.id, media_asset_id=assets[0].id))
            session.add(
                PostVariant(
                    post_id=post.id,
                    workspace_id=ws,
                    platform=PlatformKind.YOUTUBE,
                    target_key="youtube",
                    adapted_text="cover",
                    idempotency_key="cover-test",
                    cover_asset_id=assets[2].id,
                )
            )
            await session.commit()
            cleanup = MediaCleanupService()
            assert await cleanup.cleanup_expired_media(session, storage=storage) == 1
            assert set(storage.raw_bytes_by_key) == {assets[0].r2_key, assets[2].r2_key}
            assert await cleanup.cleanup_expired_media(session, storage=storage) == 0
