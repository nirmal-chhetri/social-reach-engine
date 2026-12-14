"""Adversarial unit tests targeting security boundaries, parsers, boundary math, and error paths."""

from __future__ import annotations

import base64
import os
import uuid
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import BaseModel

from sre.adapters.llm.client import DualLLMClient, LLMUnavailableError, segments_to_srt
from sre.adapters.social.base import RawPlatformMetrics
from sre.adapters.storage.r2 import sanitize_filename
from sre.core.security import MediaUrlRejectedError, TokenVault, VaultError, validate_media_url
from sre.db.models import MediaAsset, PlatformKind
from sre.services.analytics import compute_normalized_reach_score
from sre.services.compatibility import MediaSpec, check_platform_compatibility
from sre.services.optimizer import extract_structure_tags
from sre.services.trends import TrendService


class _Out(BaseModel):
    msg: str


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://[::1]/evil.mp4",
        "https://[::ffff:127.0.0.1]/evil.mp4",
        "https://user:pass@media.example.com/clip.mp4",
        "https://token@media.example.com/clip.mp4",
        "https://media.example.com.attacker.org/clip.mp4",
        "http://media.example.com/clip.mp4",
        "ftp://media.example.com/clip.mp4",
        "https:///missing-host.mp4",
        "",
    ],
)
def test_ssrf_blocks_ipv6_suffix_spoofing_and_scheme_tricks(bad_url: str) -> None:
    with pytest.raises(MediaUrlRejectedError):
        validate_media_url(bad_url, ["media.example.com"])


@pytest.mark.parametrize(
    ("raw_name", "expected_forbidden"),
    [
        ("../../etc/passwd", ".."),
        ("C:\\Windows\\System32\\cmd.exe", "\\"),
        ("   \x00\n  ", "\x00"),
        ("🚀🔥 launch (final)!.mp4", " "),
        ("a" * 300 + ".mp4", None),
    ],
)
def test_sanitize_filename_prevents_traversal_and_bounds_length(
    raw_name: str, expected_forbidden: str | None
) -> None:
    cleaned = sanitize_filename(raw_name)
    assert cleaned
    assert len(cleaned) <= 96
    assert "/" not in cleaned
    if expected_forbidden is not None:
        assert expected_forbidden not in cleaned


def test_token_vault_rejects_corrupt_envelopes_and_bit_flips() -> None:
    key = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    vault = TokenVault(active_key_id="k1", active_key_b64=key)

    for bad_blob in [
        b"",
        b"v2:k1:short",
        b"no-colons-here",
        b"v1:unknown:abcdefghijklmno",
        b"v1:k1:tiny",
    ]:
        with pytest.raises(VaultError):
            vault.decrypt(bad_blob, workspace_id="ws", platform="linkedin")

    with pytest.raises(VaultError):
        vault.encrypt("", workspace_id="ws", platform="linkedin")

    good_blob = bytearray(vault.encrypt("tok-123", workspace_id="ws", platform="linkedin"))
    good_blob[-1] ^= 0xFF  # Flip last authentication tag bit
    with pytest.raises(VaultError, match="authentication tag mismatch"):
        vault.decrypt(bytes(good_blob), workspace_id="ws", platform="linkedin")


def test_normalized_reach_score_extremes_and_zero_division_safety() -> None:
    zero = RawPlatformMetrics(impressions=0, views=0, likes=0, comments=0, shares_sends=0, saves=0)
    assert (
        compute_normalized_reach_score(
            zero, platform=PlatformKind.LINKEDIN, historical_densities=[]
        )
        == 0.0
    )

    viral = RawPlatformMetrics(
        impressions=10**9,
        views=10**9,
        watch_time_avg_s=999.0,
        likes=10**7,
        comments=10**6,
        shares_sends=10**7,
        saves=10**7,
    )
    assert (
        compute_normalized_reach_score(
            viral, platform=PlatformKind.YOUTUBE, historical_densities=[0.0]
        )
        == 5.0
    )


def test_compatibility_exact_character_and_empty_boundaries() -> None:
    # Empty copy + no media blocked everywhere
    assert any(
        i.code == "EMPTY_CONTENT"
        for i in check_platform_compatibility(
            platform=PlatformKind.LINKEDIN, text="   \n ", media=[]
        )
    )
    # Exact limits allowed; +1 blocked
    assert not any(
        i.code == "TEXT_TOO_LONG"
        for i in check_platform_compatibility(platform=PlatformKind.X, text="a" * 280)
    )
    assert any(
        i.code == "TEXT_TOO_LONG"
        for i in check_platform_compatibility(platform=PlatformKind.X, text="a" * 281)
    )
    assert not any(
        i.code == "IG_ALT_TOO_LONG"
        for i in check_platform_compatibility(
            platform=PlatformKind.INSTAGRAM,
            text="ok",
            media=[MediaSpec(mime_type="image/png", alt_text="x" * 1000)],
        )
    )
    assert any(
        i.code == "YT_TITLE_TOO_LONG"
        for i in check_platform_compatibility(
            platform=PlatformKind.YOUTUBE,
            text="desc",
            title="t" * 101,
            media=[MediaSpec(mime_type="video/mp4")],
        )
    )


def test_segments_to_srt_and_structure_tags_edge_cases() -> None:
    srt = segments_to_srt(
        [
            {"start": -2.0, "end": 0.5, "text": "  First cue  "},
            {"start": 0.5, "end": 1.0, "text": "   "},
            {"start": 3661.005, "end": 3662.25, "text": "Over an hour"},
        ]
    )
    assert "00:00:00,000 --> 00:00:00,500" in srt
    assert "01:01:01,005 --> 01:01:02,250" in srt
    assert "\n\n2\n" in srt

    long_vid = MediaAsset(
        workspace_id=uuid.uuid4(),
        r2_key="k",
        mime_type="video/mp4",
        byte_size=10,
        duration_sec=120.0,
        upload_verified=True,
    )
    tags = extract_structure_tags(raw_text="こんにちは " * 200, media_assets=[long_vid])
    assert tags["format"] == "long_video"
    assert tags["length_bucket"] == "long"


@pytest.mark.asyncio
async def test_llm_malformed_json_raises_unavailable_instead_of_crash() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(200, json={"candidates": []})
        if request.url.host == "api.groq.com":
            return httpx.Response(200, json={"choices": [{"message": {"content": "{not-json"}}]})
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        llm = DualLLMClient(client, gemini_api_key="g", groq_api_key="q")
        with pytest.raises(LLMUnavailableError, match="No LLM provider succeeded"):
            await llm.generate_structured(system_prompt="s", user_prompt="u", schema_cls=_Out)


@pytest.mark.asyncio
async def test_rss_parser_resists_xxe_billion_laughs_payload() -> None:
    xxe_payload = """<?xml version="1.0"?>
    <!DOCTYPE lolz [
      <!ENTITY lol "lol">
      <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
    ]>
    <rss><channel><title>Feed</title><item><title>&lol2;</title></item></channel></rss>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=xxe_payload)

    fake_session = AsyncMock()
    fake_session.add = MagicMock()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        trends = TrendService(client)
        items = await trends.ingest_rss_feed(
            fake_session, feed_url="https://example.com/rss", topic_cluster="sec"
        )
    assert len(items) == 1
    assert len(items[0].title_or_hook) < 50  # Did not expand entity bomb!
