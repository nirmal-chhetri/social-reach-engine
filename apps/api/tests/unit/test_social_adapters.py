"""Unit tests for social platform adapters using httpx.MockTransport."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import httpx
import pytest

from sre.adapters.social.base import MediaAssetPayload, VariantPayload
from sre.adapters.social.linkedin import LinkedInAdapter
from sre.adapters.social.meta import InstagramAdapter
from sre.adapters.social.youtube_and_x import XAssistedIntentAdapter, YouTubeAdapter
from sre.db.models import PlatformKind, PublishStatus
from sre.services.posts import compute_idempotency_key


def _make_variant(platform: PlatformKind, *, text: str = "Hello world") -> VariantPayload:
    return VariantPayload(
        variant_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        platform=platform,
        external_account_id="acct-123",
        adapted_text=text,
        title="Launch Demo" if platform == PlatformKind.YOUTUBE else None,
        seo_keywords=["ai", "engineering"],
        alt_text="Architecture diagram" if platform == PlatformKind.INSTAGRAM else None,
        made_with_ai=True,
        account_handle="founder",
    )


def _make_media(mime_type: str = "video/mp4") -> MediaAssetPayload:
    return MediaAssetPayload(
        asset_id=uuid.uuid4(),
        r2_key="workspaces/ws/assets/a/clip.mp4",
        public_url="https://media.example.invalid/workspaces/ws/assets/a/clip.mp4",
        mime_type=mime_type,
        byte_size=2048,
        duration_sec=25.0,
    )


@pytest.mark.asyncio
async def test_linkedin_arm_confirm_timeout_halts_with_unknown_outcome() -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.url.path == "/rest/posts":
            raise httpx.ReadTimeout("Simulated socket timeout during create")
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = LinkedInAdapter(client, allowed_media_hosts=["media.example.invalid"])
        variant = _make_variant(PlatformKind.LINKEDIN)

        init_res = await adapter.initiate_publish(variant, [], "li-token")
        assert init_res.state == PublishStatus.READY_TO_PUBLISH

        arm_res = await adapter.finalize_publish(init_res.pending_data or {}, "li-token")
        assert arm_res.state == PublishStatus.ARMING_FINALIZE
        assert arm_res.pending_data is not None
        assert arm_res.pending_data["attempting"] is True
        assert len(calls) == 0  # Zero HTTP writes before DB arms!

        timeout_res = await adapter.finalize_publish(arm_res.pending_data, "li-token")
        assert timeout_res.state == PublishStatus.UNKNOWN_OUTCOME
        assert timeout_res.error_code == "LI_TIMEOUT_UNKNOWN"
        assert len(calls) == 1

        # Recovery check_status after crash must never retry create
        recovery_res = await adapter.check_status(arm_res.pending_data, "li-token")
        assert recovery_res.state == PublishStatus.UNKNOWN_OUTCOME
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_instagram_container_poll_and_carousel_publish() -> None:
    poll_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal poll_count
        if request.url.path == "/v25.0/acct-123/media":
            content = request.content.decode()
            if "media_type=CAROUSEL" in content:
                return httpx.Response(200, json={"id": "carousel-999"})
            return httpx.Response(200, json={"id": f"item-{poll_count + 1}"})
        if request.url.path.startswith("/v25.0/item-"):
            poll_count += 1
            status_code = "IN_PROGRESS" if poll_count == 1 else "FINISHED"
            return httpx.Response(200, json={"status_code": status_code})
        if request.url.path == "/v25.0/acct-123/media_publish":
            return httpx.Response(200, json={"id": "ig-published-777"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = InstagramAdapter(client, allowed_media_hosts=["media.example.invalid"])
        variant = _make_variant(PlatformKind.INSTAGRAM)
        media = [_make_media("image/png"), _make_media("image/jpeg")]

        init_res = await adapter.initiate_publish(variant, media, "ig-token")
        assert init_res.state == PublishStatus.PENDING_MEDIA

        poll_1 = await adapter.check_status(init_res.pending_data or {}, "ig-token")
        assert poll_1.state == PublishStatus.PENDING_MEDIA

        poll_2 = await adapter.check_status(poll_1.pending_data or {}, "ig-token")
        assert poll_2.state == PublishStatus.READY_TO_PUBLISH

        final_res = await adapter.finalize_publish(poll_2.pending_data or {}, "ig-token")
        assert final_res.state == PublishStatus.PUBLISHED
        assert final_res.external_post_id == "ig-published-777"


@pytest.mark.asyncio
@pytest.mark.parametrize("private", [True, False])
async def test_youtube_upload_visibility_and_notifications(private: bool) -> None:
    captured_body: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/upload/youtube/v3/videos":
            import json

            assert request.url.params["notifySubscribers"] == ("false" if private else "true")
            captured_body.update(json.loads(request.content.decode()))
            return httpx.Response(
                200,
                headers={"Location": "https://www.googleapis.com/upload/session/yt-sess-1"},
            )
        if str(request.url).startswith("https://media.example.invalid/"):
            return httpx.Response(200, content=b"fake-mp4-binary")
        if str(request.url) == "https://www.googleapis.com/upload/session/yt-sess-1":
            return httpx.Response(200, json={"id": "yt-video-555"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = YouTubeAdapter(
            client, allowed_media_hosts=["media.example.invalid"], force_private_draft=private
        )
        variant = _make_variant(PlatformKind.YOUTUBE, text="Full benchmark breakdown")
        media = [_make_media("video/mp4")]

        init_res = await adapter.initiate_publish(variant, media, "yt-token")
        assert init_res.state == PublishStatus.READY_TO_PUBLISH
        assert captured_body["status"] == {
            "privacyStatus": "private" if private else "public",
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,
        }

        final_res = await adapter.finalize_publish(init_res.pending_data or {}, "yt-token")
        assert final_res.state == PublishStatus.PUBLISHED
        assert final_res.external_post_id == "yt-video-555"
        assert final_res.release_url == "https://www.youtube.com/watch?v=yt-video-555"


@pytest.mark.asyncio
async def test_x_assisted_intent_requires_zero_http_or_oauth() -> None:
    adapter = XAssistedIntentAdapter()
    assert adapter.requires_oauth_token is False
    res = await adapter.initiate_publish(_make_variant(PlatformKind.X, text="Launch day!"), [], "")
    assert res.state == PublishStatus.ASSISTED_READY
    assert res.release_url == "https://twitter.com/intent/tweet?text=Launch+day%21"


def test_idempotency_key_deterministic() -> None:
    vid = uuid.UUID("11111111-1111-1111-1111-111111111111")
    dt = datetime(2026, 12, 15, 10, 30, 0, tzinfo=UTC)
    k1 = compute_idempotency_key(variant_id=vid, scheduled_for=dt)
    k2 = compute_idempotency_key(variant_id=vid, scheduled_for=dt)
    assert k1 == k2
    assert len(k1) == 64
