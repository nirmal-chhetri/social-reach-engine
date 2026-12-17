"""Integration & unit tests for TikTok Draft Inbox, YouTube/Reels packaging, and migration 0004."""

from __future__ import annotations

import base64
import json
import os
import sqlite3
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from sre.adapters.social.base import MediaAssetPayload, VariantPayload
from sre.adapters.social.meta import InstagramAdapter
from sre.adapters.social.tiktok import (
    TikTokAdapter,
    compute_tiktok_chunk_plan,
    validate_tiktok_upload_url,
)
from sre.adapters.social.youtube_and_x import YouTubeAdapter
from sre.core.config import Settings
from sre.core.security import MediaUrlRejectedError, create_session_token, resolve_auth_secret
from sre.db.base import Base
from sre.db.models import PlatformKind, PublishStatus, User, Workspace
from sre.main import create_app
from sre.mcp.security import build_api_key_service
from sre.services.compatibility import MediaSpec, check_platform_compatibility
from tests.integration.conftest import InMemoryR2Storage

_MCP_ACCEPT = "application/json, text/event-stream"


def _make_settings(db_path: Path) -> Settings:
    key_b64 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    return Settings(
        app_env="test",
        database_url=f"sqlite+aiosqlite:///{db_path}",
        token_encryption_key_id="k1",
        token_encryption_key=SecretStr(key_b64),
        auth_secret_key=SecretStr("short-form-test-secret-pepper-32bytes"),
        auth_require_login=True,
        r2_public_base_url="https://media.example.invalid",
        allowed_media_hosts=["media.example.invalid"],
        google_client_id="google-cid-test",
        google_client_secret=SecretStr("google-csec-test"),
        tiktok_client_key="tiktok-ckey-test",
        tiktok_client_secret=SecretStr("tiktok-csec-test"),
    )


async def _seed_workspace(app: Any, *, email: str, name: str) -> tuple[uuid.UUID, str, str]:
    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    key_service = build_api_key_service(app.state.settings)
    async with app.state.session_factory() as session:
        user = User(email=email, display_name=name)
        session.add(user)
        await session.flush()
        workspace = Workspace(name=name, owner_user_id=user.id)
        session.add(workspace)
        await session.flush()
        secret = resolve_auth_secret(
            app.state.settings.auth_secret_key.get_secret_value(),
            fallback_seed=app.state.settings.token_encryption_key.get_secret_value(),
            require_explicit=True,
        )
        jwt_token = create_session_token(
            user_id=user.id, workspace_id=workspace.id, email=email, secret=secret
        )
        minted = await key_service.mint_key(
            session, workspace_id=workspace.id, name=f"{name} MCP", scopes=["read", "draft"]
        )
        await session.commit()
        return workspace.id, jwt_token, minted.raw_key


def test_alembic_migration_0004_upgrade_downgrade_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_0004.db"
    api_dir = Path(__file__).resolve().parents[2]
    alembic_cfg = AlembicConfig(str(api_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(api_dir / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", f"sqlite+aiosqlite:///{db_file}")

    alembic_command.upgrade(alembic_cfg, "0004_short_form_packaging")
    with sqlite3.connect(db_file) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(post_variants)").fetchall()}
        assert "cover_asset_id" in cols
        assert "thumb_offset_ms" in cols

    alembic_command.downgrade(alembic_cfg, "0003_workspace_api_keys")
    with sqlite3.connect(db_file) as conn:
        cols_down = {row[1] for row in conn.execute("PRAGMA table_info(post_variants)").fetchall()}
        assert "cover_asset_id" not in cols_down
        assert "thumb_offset_ms" not in cols_down

    alembic_command.upgrade(alembic_cfg, "head")
    with sqlite3.connect(db_file) as conn:
        cols_reup = {row[1] for row in conn.execute("PRAGMA table_info(post_variants)").fetchall()}
        assert "cover_asset_id" in cols_reup
        assert "thumb_offset_ms" in cols_reup


def test_tiktok_chunk_plan_and_upload_url_ssrf_guard() -> None:
    # Single chunk for <= 10 MB
    assert compute_tiktok_chunk_plan(5 * 1024 * 1024) == (5 * 1024 * 1024, 1)
    assert compute_tiktok_chunk_plan(10 * 1024 * 1024) == (10 * 1024 * 1024, 1)
    # Multi-chunk floor division: 25 MB -> 2 chunks (10 MB + 15 MB)
    assert compute_tiktok_chunk_plan(25 * 1024 * 1024) == (10 * 1024 * 1024, 2)
    # 30 MB -> 3 chunks (10 MB each)
    assert compute_tiktok_chunk_plan(30 * 1024 * 1024) == (10 * 1024 * 1024, 3)

    with pytest.raises(ValueError):
        compute_tiktok_chunk_plan(0)

    assert validate_tiktok_upload_url(
        "https://open-upload.tiktokapis.com/video/?upload_id=abc"
    ).startswith("https://")
    assert validate_tiktok_upload_url("https://upload-us.tiktokcdn-us.com/upload/123").startswith(
        "https://"
    )

    for bad_url in (
        "http://open-upload.tiktokapis.com/video/",
        "https://evil.attacker.example/upload",
        "https://169.254.169.254/latest/meta-data/",
        "https://user:pass@open-upload.tiktokapis.com/video/",
    ):
        with pytest.raises(MediaUrlRejectedError):
            validate_tiktok_upload_url(bad_url)


@pytest.mark.asyncio
async def test_tiktok_oauth_pkce_callback_and_refresh_rotation(tmp_path: Path) -> None:
    captured_requests: list[tuple[str, str, str]] = []

    async def mock_external(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        captured_requests.append(
            (request.method, url_str, request.content.decode("utf-8", errors="ignore"))
        )
        if url_str.startswith("https://open.tiktokapis.com/v2/oauth/token/"):
            body = request.content.decode("utf-8")
            if "grant_type=authorization_code" in body:
                assert "client_key=tiktok-ckey-test" in body
                assert "code_verifier=" in body
                return httpx.Response(
                    200,
                    json={
                        "access_token": "tt_access_v1",
                        "refresh_token": "tt_refresh_v1",
                        "expires_in": 86400,
                        "open_id": "tt_open_12345",
                        "scope": "user.info.basic,video.upload",
                    },
                )
            if "grant_type=refresh_token" in body:
                assert "refresh_token=tt_refresh_v1" in body
                return httpx.Response(
                    200,
                    json={
                        "access_token": "tt_access_v2",
                        "refresh_token": "tt_refresh_v2_rotated",
                        "expires_in": 86400,
                    },
                )
        if url_str.startswith("https://open.tiktokapis.com/v2/user/info/"):
            return httpx.Response(
                200,
                json={
                    "data": {"user": {"open_id": "tt_open_12345", "display_name": "AI Video Lab"}}
                },
            )
        return httpx.Response(404)

    external_http = httpx.AsyncClient(transport=httpx.MockTransport(mock_external))
    settings = _make_settings(tmp_path / "tiktok_oauth.db")
    app = create_app(
        settings=settings,
        storage_override=InMemoryR2Storage(),
        social_http_client_override=external_http,
        external_http_client_override=external_http,
    )

    try:
        async with app.router.lifespan_context(app):
            _, jwt_token, _ = await _seed_workspace(app, email="tt@test.dev", name="TT Studio")
            headers = {"Authorization": f"Bearer {jwt_token}"}

            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                # 1. Verify YouTube OAuth now requests youtube.force-ssl scope
                yt_start = await client.get("/v1/oauth/youtube/start", headers=headers)
                assert yt_start.status_code == 200
                yt_qs = parse_qs(urlparse(yt_start.json()["authorize_url"]).query)
                assert "https://www.googleapis.com/auth/youtube.force-ssl" in yt_qs["scope"][0]

                # 2. Verify TikTok OAuth start uses client_key + PKCE S256 + video.upload
                tt_start = await client.get("/v1/oauth/tiktok/start", headers=headers)
                assert tt_start.status_code == 200
                auth_url = tt_start.json()["authorize_url"]
                state = tt_start.json()["state"]
                parsed = urlparse(auth_url)
                qs = parse_qs(parsed.query)
                assert parsed.netloc == "www.tiktok.com"
                assert qs["client_key"] == ["tiktok-ckey-test"]
                assert qs["code_challenge_method"] == ["S256"]
                assert "video.upload" in qs["scope"][0]

                # 3. Finish OAuth callback and confirm encrypted account saved
                cb = await client.get(
                    "/v1/oauth/tiktok/callback",
                    headers=headers,
                    params={"code": "auth_code_xyz", "state": state},
                )
                assert cb.status_code == 200, cb.text
                acct = cb.json()
                assert acct["platform"] == "tiktok"
                assert acct["display_name"] == "AI Video Lab"
                assert acct["external_account_id"] == "tt_open_12345"

            # 4. Verify refresh_token rotates refresh_token cleanly
            adapter = app.state.social_registry.get(PlatformKind.TIKTOK)
            rotated = await adapter.refresh_token("tt_refresh_v1")
            assert rotated.access_token == "tt_access_v2"
            assert rotated.refresh_token == "tt_refresh_v2_rotated"
    finally:
        await external_http.aclose()


@pytest.mark.asyncio
async def test_tiktok_adapter_streaming_chunk_upload_status_and_ssrf() -> None:
    # 250-byte synthetic video with max_chunk_bytes=100 -> 2 chunks: 100 bytes + 150 bytes
    video_bytes = b"A" * 100 + b"B" * 150
    received_ranges: list[tuple[str, int]] = []
    status_sequence = ["PROCESSING_UPLOAD", "SEND_TO_USER_INBOX"]

    async def mock_tiktok_http(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if url_str == "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/":
            payload = json.loads(request.content)
            info = payload["source_info"]
            assert info == {
                "source": "FILE_UPLOAD",
                "video_size": 250,
                "chunk_size": 100,
                "total_chunk_count": 2,
            }
            return httpx.Response(
                200,
                json={
                    "data": {
                        "publish_id": "v_inbox_999",
                        "upload_url": "https://open-upload.tiktokapis.com/video/?upload_id=u1",
                    },
                    "error": {"code": "ok", "message": ""},
                },
            )
        if url_str == "https://media.example.invalid/videos/short.mp4":
            return httpx.Response(200, content=video_bytes)
        if url_str.startswith("https://open-upload.tiktokapis.com/video/"):
            received_ranges.append((request.headers["Content-Range"], len(request.content)))
            return httpx.Response(201)
        if url_str == "https://open.tiktokapis.com/v2/post/publish/status/fetch/":
            next_status = status_sequence.pop(0)
            return httpx.Response(
                200,
                json={"data": {"status": next_status}, "error": {"code": "ok"}},
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_tiktok_http)) as http:
        adapter = TikTokAdapter(
            http,
            allowed_media_hosts=["media.example.invalid"],
            max_chunk_bytes=100,
        )
        variant = VariantPayload(
            variant_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            platform=PlatformKind.TIKTOK,
            external_account_id="tt_open_12345",
            adapted_text="AI short test",
            made_with_ai=True,
        )
        media = [
            MediaAssetPayload(
                asset_id=uuid.uuid4(),
                r2_key="videos/short.mp4",
                public_url="https://media.example.invalid/videos/short.mp4",
                mime_type="video/mp4",
                byte_size=len(video_bytes),
                width=1080,
                height=1920,
                duration_sec=32.0,
            )
        ]

        init_res = await adapter.initiate_publish(variant, media, "tt_token")
        assert init_res.state == PublishStatus.READY_TO_PUBLISH
        assert init_res.pending_data is not None

        fin_res = await adapter.finalize_publish(init_res.pending_data, "tt_token")
        assert fin_res.state == PublishStatus.PENDING_MEDIA
        assert received_ranges == [("bytes 0-99/250", 100), ("bytes 100-249/250", 150)]

        poll_1 = await adapter.check_status(fin_res.pending_data or {}, "tt_token")
        assert poll_1.state == PublishStatus.PENDING_MEDIA

        poll_2 = await adapter.check_status(poll_1.pending_data or {}, "tt_token")
        assert poll_2.state == PublishStatus.PUBLISHED
        assert poll_2.external_post_id == "v_inbox_999"
        assert poll_2.pending_data is not None
        assert "Draft Inbox" in str(poll_2.pending_data.get("delivery_note", ""))

    # Verify SSRF rejection when TikTok init returns an untrusted upload_url
    async def mock_ssrf_init(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "publish_id": "v_evil",
                    "upload_url": "https://evil.attacker.example/steal",
                },
                "error": {"code": "ok"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_ssrf_init)) as http_bad:
        bad_adapter = TikTokAdapter(http_bad, allowed_media_hosts=["media.example.invalid"])
        bad_res = await bad_adapter.initiate_publish(variant, media, "tt_token")
        assert bad_res.state == PublishStatus.FAILED
        assert bad_res.error_code == "TIKTOK_UNTRUSTED_UPLOAD_URL"


@pytest.mark.asyncio
async def test_youtube_captions_and_thumbnail_happy_path_and_nonfatal_403() -> None:
    caption_calls: list[bytes] = []
    thumb_calls: list[tuple[str, bytes]] = []

    async def make_handler(*, fail_packaging: bool):
        async def handler(request: httpx.Request) -> httpx.Response:
            url_str = str(request.url)
            if url_str.startswith("https://www.googleapis.com/upload/youtube/v3/videos"):
                return httpx.Response(
                    200, headers={"location": "https://www.googleapis.com/upload/resumable/yt123"}
                )
            if url_str == "https://media.example.invalid/v.mp4":
                return httpx.Response(200, content=b"fake-video-bytes")
            if url_str == "https://media.example.invalid/cover.jpg":
                return httpx.Response(200, content=b"\xff\xd8\xff\xe0jpeg-cover-bytes")
            if url_str == "https://www.googleapis.com/upload/resumable/yt123":
                return httpx.Response(200, json={"id": "yt_vid_777"})
            if url_str.startswith("https://www.googleapis.com/upload/youtube/v3/captions"):
                if fail_packaging:
                    return httpx.Response(403, json={"error": "insufficientPermissions"})
                caption_calls.append(request.content)
                return httpx.Response(200, json={"id": "cap_1"})
            if url_str.startswith("https://www.googleapis.com/upload/youtube/v3/thumbnails/set"):
                if fail_packaging:
                    return httpx.Response(403, json={"error": "channelNotVerified"})
                thumb_calls.append((request.headers["Content-Type"], request.content))
                return httpx.Response(200, json={"items": []})
            return httpx.Response(404)

        return handler

    variant = VariantPayload(
        variant_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        platform=PlatformKind.YOUTUBE,
        external_account_id="UC_123",
        adapted_text="AI short description",
        title="AI Video Short",
        made_with_ai=True,
        cover_public_url="https://media.example.invalid/cover.jpg",
        cover_mime_type="image/jpeg",
        cover_byte_size=20,
    )
    media = [
        MediaAssetPayload(
            asset_id=uuid.uuid4(),
            r2_key="v.mp4",
            public_url="https://media.example.invalid/v.mp4",
            mime_type="video/mp4",
            byte_size=16,
            subtitle_r2_key="captions.srt",
            subtitle_srt="1\n00:00:00,000 --> 00:00:02,000\nHello AI world!\n",
        )
    ]

    # 1. Happy path: both .srt caption and custom JPEG thumbnail uploaded cleanly
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(await make_handler(fail_packaging=False))
    ) as http_ok:
        yt = YouTubeAdapter(http_ok, allowed_media_hosts=["media.example.invalid"])
        init_res = await yt.initiate_publish(variant, media, "yt_tok")
        assert init_res.state == PublishStatus.READY_TO_PUBLISH
        fin_res = await yt.finalize_publish(init_res.pending_data or {}, "yt_tok")
        assert fin_res.state == PublishStatus.PUBLISHED
        assert fin_res.external_post_id == "yt_vid_777"
        assert fin_res.pending_data is None  # zero warnings!
        assert len(caption_calls) == 1
        assert b"Hello AI world!" in caption_calls[0]
        assert thumb_calls == [("image/jpeg", b"\xff\xd8\xff\xe0jpeg-cover-bytes")]

    # 2. Non-fatal 403 fallback: video STILL publishes cleanly and surfaces both warnings
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(await make_handler(fail_packaging=True))
    ) as http_403:
        yt_warn = YouTubeAdapter(http_403, allowed_media_hosts=["media.example.invalid"])
        init_res2 = await yt_warn.initiate_publish(variant, media, "yt_tok")
        fin_res2 = await yt_warn.finalize_publish(init_res2.pending_data or {}, "yt_tok")
        assert fin_res2.state == PublishStatus.PUBLISHED
        assert fin_res2.external_post_id == "yt_vid_777"
        assert fin_res2.pending_data is not None
        warnings = fin_res2.pending_data["packaging_warnings"]
        assert len(warnings) == 2
        assert any("youtube.force-ssl" in w for w in warnings)
        assert any("phone number" in w for w in warnings)


@pytest.mark.asyncio
async def test_instagram_reels_cover_url_vs_thumb_offset_precedence() -> None:
    posted_forms: list[dict[str, str]] = []

    async def mock_ig(request: httpx.Request) -> httpx.Response:
        parsed = {k: v[0] for k, v in parse_qs(request.content.decode("utf-8")).items()}
        posted_forms.append(parsed)
        return httpx.Response(200, json={"id": "ig_container_1"})

    media = [
        MediaAssetPayload(
            asset_id=uuid.uuid4(),
            r2_key="reel.mp4",
            public_url="https://media.example.invalid/reel.mp4",
            mime_type="video/mp4",
            byte_size=1024,
        )
    ]

    async with httpx.AsyncClient(transport=httpx.MockTransport(mock_ig)) as http:
        ig = InstagramAdapter(http, allowed_media_hosts=["media.example.invalid"])

        # Case A: Both cover_public_url and thumb_offset_ms -> cover_url takes precedence
        v_cover = VariantPayload(
            variant_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            platform=PlatformKind.INSTAGRAM,
            external_account_id="ig_123",
            adapted_text="Reel caption",
            cover_public_url="https://media.example.invalid/cover.jpg",
            thumb_offset_ms=2500,
        )
        res_a = await ig.initiate_publish(v_cover, media, "ig_tok")
        assert res_a.state == PublishStatus.PENDING_MEDIA
        assert posted_forms[0]["media_type"] == "REELS"
        assert posted_forms[0]["cover_url"] == "https://media.example.invalid/cover.jpg"
        assert "thumb_offset" not in posted_forms[0]

        # Case B: Only thumb_offset_ms -> thumb_offset passed in ms
        v_offset = VariantPayload(
            variant_id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            platform=PlatformKind.INSTAGRAM,
            external_account_id="ig_123",
            adapted_text="Reel caption",
            thumb_offset_ms=3400,
        )
        res_b = await ig.initiate_publish(v_offset, media, "ig_tok")
        assert res_b.state == PublishStatus.PENDING_MEDIA
        assert posted_forms[1]["thumb_offset"] == "3400"
        assert "cover_url" not in posted_forms[1]


def test_short_form_compatibility_rules_tiktok_youtube_instagram() -> None:
    # TikTok: unsupported MIME + >600s + landscape + Draft Inbox notice
    tt_issues = check_platform_compatibility(
        platform=PlatformKind.TIKTOK,
        text="Short",
        media=[
            MediaSpec(
                mime_type="video/x-msvideo",
                width=1920,
                height=1080,
                duration_sec=650.0,
            )
        ],
    )
    tt_codes = {i.code for i in tt_issues}
    assert {
        "TIKTOK_UNSUPPORTED_VIDEO_MIME",
        "TIKTOK_VIDEO_TOO_LONG",
        "TIKTOK_LANDSCAPE_VIDEO",
        "TIKTOK_DRAFT_INBOX_WORKFLOW",
    }.issubset(tt_codes)

    # YouTube: vertical >180s Shorts warning + missing subtitles + >2 MB cover
    yt_issues = check_platform_compatibility(
        platform=PlatformKind.YOUTUBE,
        text="Desc",
        title="My Short",
        media=[
            MediaSpec(
                mime_type="video/mp4",
                width=1080,
                height=1920,
                duration_sec=200.0,
                has_subtitles=False,
            )
        ],
        cover_mime_type="image/jpeg",
        cover_byte_size=3 * 1024 * 1024,
    )
    yt_codes = {i.code for i in yt_issues}
    assert {"YT_SHORTS_OVER_180S", "YT_SUBTITLES_MISSING", "YT_COVER_TOO_LARGE"}.issubset(yt_codes)

    # Instagram Reels: <3s error + landscape warning + non-JPEG cover error + offset > duration
    ig_issues = check_platform_compatibility(
        platform=PlatformKind.INSTAGRAM,
        text="Reel",
        media=[MediaSpec(mime_type="video/mp4", width=1920, height=1080, duration_sec=2.0)],
        cover_mime_type="image/png",
        thumb_offset_ms=5000,
    )
    ig_codes = {i.code for i in ig_issues}
    assert {
        "IG_REELS_TOO_SHORT",
        "IG_REELS_LANDSCAPE",
        "IG_COVER_JPEG_ONLY",
        "IG_THUMB_OFFSET_OUT_OF_RANGE",
    }.issubset(ig_codes)


@pytest.mark.asyncio
async def test_media_complete_metadata_cross_tenant_cover_and_mcp_exact_mode(
    tmp_path: Path,
) -> None:
    settings = _make_settings(tmp_path / "media_meta_mcp.db")
    app = create_app(settings=settings, storage_override=InMemoryR2Storage())

    async with app.router.lifespan_context(app):
        _, jwt_a, mcp_a = await _seed_workspace(app, email="a@test.dev", name="Studio A")
        _, jwt_b, _ = await _seed_workspace(app, email="b@test.dev", name="Studio B")
        headers_a = {"Authorization": f"Bearer {jwt_a}"}
        headers_b = {"Authorization": f"Bearer {jwt_b}"}

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Presign & complete video WITH client-probed dimensions + duration
            v_pre = (
                await client.post(
                    "/v1/media/presign",
                    headers=headers_a,
                    json={"filename": "clip.mp4", "mime_type": "video/mp4", "byte_size": 4096},
                )
            ).json()
            v_done = await client.post(
                f"/v1/media/{v_pre['asset_id']}/complete",
                headers=headers_a,
                json={"width": 1080, "height": 1920, "duration_sec": 42.5},
            )
            assert v_done.status_code == 200
            assert v_done.json()["width"] == 1080
            assert v_done.json()["height"] == 1920
            assert v_done.json()["duration_sec"] == 42.5

            # 2. Presign & complete JPEG cover WITHOUT body (backwards compatibility)
            c_pre = (
                await client.post(
                    "/v1/media/presign",
                    headers=headers_a,
                    json={"filename": "cover.jpg", "mime_type": "image/jpeg", "byte_size": 2048},
                )
            ).json()
            c_done = await client.post(f"/v1/media/{c_pre['asset_id']}/complete", headers=headers_a)
            assert c_done.status_code == 200
            assert c_done.json()["width"] is None

            # Workspace B uploads a cover asset
            b_pre = (
                await client.post(
                    "/v1/media/presign",
                    headers=headers_b,
                    json={"filename": "b-cover.jpg", "mime_type": "image/jpeg", "byte_size": 1024},
                )
            ).json()
            await client.post(f"/v1/media/{b_pre['asset_id']}/complete", headers=headers_b)

            # 3. Prepare EXACT mode video post across Instagram, YouTube, TikTok
            raw_copy = "Verbatim AI-video caption — keep every character!"
            prep = (
                await client.post(
                    "/v1/posts/prepare",
                    headers=headers_a,
                    json={
                        "mode": "EXACT",
                        "raw_text": raw_copy,
                        "media_asset_ids": [v_pre["asset_id"]],
                        "target_platforms": ["instagram", "youtube", "tiktok"],
                        "made_with_ai": True,
                        "platform_titles": {"youtube": "AI Short #1"},
                    },
                )
            ).json()
            post_id = prep["id"]
            ig_var = next(v for v in prep["variants"] if v["platform"] == "instagram")
            tt_var = next(v for v in prep["variants"] if v["platform"] == "tiktok")
            assert any(
                w["code"] == "TIKTOK_DRAFT_INBOX_WORKFLOW"
                for w in tt_var["compatibility"]["warnings"]
            )

            # 4. Cross-tenant cover_asset_id is rejected with 422
            cross_cover = await client.patch(
                f"/v1/posts/{post_id}/variants/id/{ig_var['id']}",
                headers=headers_a,
                json={"cover_asset_id": b_pre["asset_id"]},
            )
            assert cross_cover.status_code == 422

            # 5. MCP update_post_variant sets cover_asset_id + thumb_offset_ms in EXACT mode
            mcp_resp = await client.post(
                "/mcp",
                headers={
                    "Authorization": f"Bearer {mcp_a}",
                    "Accept": _MCP_ACCEPT,
                    "Content-Type": "application/json",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "update_post_variant",
                        "arguments": {
                            "post_id": post_id,
                            "variant_id": ig_var["id"],
                            "cover_asset_id": c_pre["asset_id"],
                            "thumb_offset_ms": 2500,
                        },
                    },
                },
            )
            assert mcp_resp.status_code == 200
            updated_var = mcp_resp.json()["result"]["structuredContent"]
            assert updated_var["cover_asset_id"] == c_pre["asset_id"]
            assert updated_var["thumb_offset_ms"] == 2500
            assert updated_var["adapted_text"] == raw_copy
