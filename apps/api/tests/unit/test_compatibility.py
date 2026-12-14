"""Unit tests for deterministic CompatibilityEngine and Exact Mode invariants."""

import pytest

from sre.db.models import PlatformKind, UserMode
from sre.services.compatibility import (
    MediaSpec,
    assert_exact_mode_invariant,
    check_platform_compatibility,
)


def test_exact_mode_invariant_enforced() -> None:
    assert_exact_mode_invariant(
        mode=UserMode.EXACT, raw_text="Shipped v1 today.", adapted_text="Shipped v1 today."
    )
    with pytest.raises(ValueError, match="Exact Mode invariant violated"):
        assert_exact_mode_invariant(
            mode=UserMode.EXACT,
            raw_text="Shipped v1 today.",
            adapted_text="🚀 Here is why shipping v1 today matters!",
        )
    # Non-exact modes are allowed to adapt text
    assert_exact_mode_invariant(
        mode=UserMode.OPTIMIZE,
        raw_text="Shipped v1 today.",
        adapted_text="Shipped v1 today — 3 lessons learned.",
    )


def test_instagram_requires_media_and_enforces_carousel_and_alt_limits() -> None:
    issues_no_media = check_platform_compatibility(
        platform=PlatformKind.INSTAGRAM, text="Hello IG", media=[]
    )
    assert any(i.severity == "error" and i.code == "IG_MEDIA_REQUIRED" for i in issues_no_media)

    too_many = [MediaSpec(mime_type="image/jpeg") for _ in range(21)]
    issues_carousel = check_platform_compatibility(
        platform=PlatformKind.INSTAGRAM, text="Carousel", media=too_many
    )
    assert any(i.code == "IG_CAROUSEL_LIMIT" for i in issues_carousel)

    bad_alt = [MediaSpec(mime_type="image/png", alt_text="a" * 1001)]
    issues_alt = check_platform_compatibility(
        platform=PlatformKind.INSTAGRAM, text="Nice pic", media=bad_alt
    )
    assert any(i.code == "IG_ALT_TOO_LONG" for i in issues_alt)


def test_linkedin_video_and_mixed_carousel_rules() -> None:
    mixed = [MediaSpec(mime_type="image/png"), MediaSpec(mime_type="video/mp4")]
    issues = check_platform_compatibility(
        platform=PlatformKind.LINKEDIN, text="Launch demo", media=mixed
    )
    assert any(i.code == "LI_VIDEO_SINGLE_ONLY" for i in issues)


def test_youtube_validation_and_private_draft_warning() -> None:
    issues = check_platform_compatibility(
        platform=PlatformKind.YOUTUBE,
        text="Full walkthrough",
        title="How we built it",
        media=[MediaSpec(mime_type="video/mp4", duration_sec=45.0)],
        tags=["ai", "python"],
    )
    assert not any(i.severity == "error" for i in issues)
    assert any(i.severity == "warning" and i.code == "YT_UNVERIFIED_PRIVATE_DRAFT" for i in issues)


def test_x_link_advisory_and_length_cap() -> None:
    issues = check_platform_compatibility(
        platform=PlatformKind.X,
        text="Read our architecture post: https://example.com/rfc-001",
    )
    assert any(i.severity == "warning" and i.code == "X_LINK_REACH_AND_COST" for i in issues)
    assert not any(i.severity == "error" for i in issues)

    over = check_platform_compatibility(platform=PlatformKind.X, text="x" * 281)
    assert any(i.severity == "error" and i.code == "TEXT_TOO_LONG" for i in over)
