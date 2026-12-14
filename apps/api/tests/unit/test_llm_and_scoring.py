"""Unit tests for DualLLMClient fallback, Whisper SRT formatting, and Normalized Reach Score."""

from __future__ import annotations

import json
import math

import httpx
import pytest
from pydantic import BaseModel

from sre.adapters.llm.client import (
    EMBEDDING_DIMENSIONS,
    DualLLMClient,
    l2_normalize,
    segments_to_srt,
)
from sre.adapters.social.base import RawPlatformMetrics
from sre.db.models import MediaAsset, PlatformKind
from sre.services.analytics import (
    compute_engagement_density,
    compute_normalized_reach_score,
    compute_weighted_engagement,
)
from sre.services.optimizer import extract_structure_tags


class _DemoSchema(BaseModel):
    headline: str
    tags: list[str]


def test_segments_to_srt_renders_valid_timecodes() -> None:
    srt = segments_to_srt(
        [
            {"start": 0.0, "end": 2.345, "text": "Why distributed locks matter."},
            {"start": 2.5, "end": 5.0, "text": "Here is the two-phase state machine."},
        ]
    )
    assert "1\n00:00:00,000 --> 00:00:02,345\nWhy distributed locks matter." in srt
    assert "2\n00:00:02,500 --> 00:00:05,000\nHere is the two-phase state machine." in srt


def test_l2_normalize_unit_length() -> None:
    vec = [3.0, 4.0] + [0.0] * (EMBEDDING_DIMENSIONS - 2)
    normed = l2_normalize(vec)
    assert math.isclose(normed[0], 0.6, rel_tol=1e-6)
    assert math.isclose(normed[1], 0.8, rel_tol=1e-6)
    assert math.isclose(sum(x * x for x in normed), 1.0, rel_tol=1e-6)


@pytest.mark.asyncio
async def test_dual_llm_falls_back_from_gemini_429_to_groq() -> None:
    called_hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        called_hosts.append(request.url.host)
        if request.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(429, json={"error": {"message": "Rate limited"}})
        if request.url.host == "api.groq.com":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {"headline": "Real talk", "tags": ["systems", "fastapi"]}
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        llm = DualLLMClient(client, gemini_api_key="gem-key", groq_api_key="groq-key")
        out = await llm.generate_structured(
            system_prompt="Be concise.",
            user_prompt="Write JSON",
            schema_cls=_DemoSchema,
        )

    assert called_hosts == ["generativelanguage.googleapis.com", "api.groq.com"]
    assert out.headline == "Real talk"
    assert out.tags == ["systems", "fastapi"]


def test_normalized_reach_score_prioritizes_shares_saves_and_retention() -> None:
    passive = RawPlatformMetrics(impressions=1000, likes=20, comments=0, shares_sends=0, saves=0)
    high_signal = RawPlatformMetrics(
        impressions=1000,
        likes=5,
        comments=2,
        shares_sends=4,
        saves=3,
        watch_time_avg_s=30.0,
    )
    assert compute_weighted_engagement(high_signal) > compute_weighted_engagement(passive)

    hist = [1.0, 1.2, 1.5, 1.4, 1.6]
    score = compute_normalized_reach_score(
        high_signal, platform=PlatformKind.INSTAGRAM, historical_densities=hist
    )
    expected_density = compute_engagement_density(high_signal)
    assert expected_density > 1.5
    assert 1.5 <= score <= 5.0


def test_extract_structure_tags_classifies_hook_and_format() -> None:
    short_video = MediaAsset(
        workspace_id=None,  # type: ignore[arg-type]
        r2_key="w/a/v.mp4",
        mime_type="video/mp4",
        byte_size=1024,
        duration_sec=28.0,
        upload_verified=True,
    )
    tags = extract_structure_tags(
        raw_text="Why do 90% of schedulers double-post?\nLook at LinkedIn.",
        media_assets=[short_video],
        source_url="https://example.com/rfc",
    )
    assert tags["hook_type"] == "question"
    assert tags["format"] == "short_video"
    assert tags["length_bucket"] == "short"
    assert tags["has_link"] is True
