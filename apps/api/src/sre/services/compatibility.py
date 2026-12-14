"""Pure deterministic platform compatibility checks & Exact Mode invariant guards."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from sre.db.models import PlatformKind, UserMode

_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)

PLATFORM_MAX_LENGTHS: dict[PlatformKind, int] = {
    PlatformKind.LINKEDIN: 3000,
    PlatformKind.INSTAGRAM: 2200,
    PlatformKind.FACEBOOK: 63206,
    PlatformKind.YOUTUBE: 5000,
    PlatformKind.TIKTOK: 2200,
    PlatformKind.X: 280,
}


@dataclass(frozen=True)
class MediaSpec:
    """Lightweight media summary passed to deterministic compatibility rules."""

    mime_type: str
    duration_sec: float | None = None
    alt_text: str | None = None

    @property
    def is_video(self) -> bool:
        return self.mime_type.startswith("video/")

    @property
    def is_image(self) -> bool:
        return self.mime_type.startswith("image/")


@dataclass(frozen=True)
class CompatibilityIssue:
    """Actionable error or warning surfaced on the Pre-Flight Review Card."""

    severity: Literal["error", "warning"]
    code: str
    message: str
    suggested_action: str | None = None


def check_platform_compatibility(
    *,
    platform: PlatformKind,
    text: str,
    title: str | None = None,
    media: list[MediaSpec] | None = None,
    tags: list[str] | None = None,
) -> list[CompatibilityIssue]:
    """Run zero-I/O deterministic platform validation rules."""
    issues: list[CompatibilityIssue] = []
    media_items = media or []
    max_len = PLATFORM_MAX_LENGTHS[platform]

    if not text.strip() and not media_items:
        issues.append(
            CompatibilityIssue(
                severity="error",
                code="EMPTY_CONTENT",
                message=f"{platform.value} requires non-empty copy or media.",
                suggested_action="Add caption text, attach media, or skip this channel.",
            )
        )

    if len(text) > max_len:
        issues.append(
            CompatibilityIssue(
                severity="error",
                code="TEXT_TOO_LONG",
                message=f"{platform.value} allows at most {max_len} characters (got {len(text)}).",
                suggested_action="Shorten copy in this platform tab or switch to Optimize Mode.",
            )
        )

    video_count = sum(1 for item in media_items if item.is_video)
    image_count = sum(1 for item in media_items if item.is_image)

    if platform == PlatformKind.INSTAGRAM:
        if not media_items:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="IG_MEDIA_REQUIRED",
                    message="Instagram requires at least one image or video attachment.",
                    suggested_action="Skip Instagram or attach an image/quote card.",
                )
            )
        if len(media_items) > 20:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="IG_CAROUSEL_LIMIT",
                    message="Instagram carousels support at most 20 media attachments.",
                )
            )
        if any(item.alt_text and len(item.alt_text) > 1000 for item in media_items):
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="IG_ALT_TOO_LONG",
                    message="Instagram alt text cannot exceed 1000 characters.",
                )
            )

    elif platform == PlatformKind.LINKEDIN:
        if video_count > 0 and len(media_items) > 1:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="LI_VIDEO_SINGLE_ONLY",
                    message="LinkedIn allows at most 1 attachment when publishing a video.",
                )
            )
        if image_count >= 2 and video_count > 0:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="LI_MIXED_CAROUSEL",
                    message="LinkedIn image carousels cannot mix images and videos.",
                )
            )

    elif platform == PlatformKind.YOUTUBE:
        if len(media_items) != 1 or video_count != 1:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="YT_VIDEO_REQUIRED",
                    message="YouTube requires exactly one video attachment.",
                    suggested_action="Skip YouTube for text/image-only posts.",
                )
            )
        if not (title and title.strip()):
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="YT_TITLE_REQUIRED",
                    message="YouTube requires a non-empty video title.",
                )
            )
        elif len(title) > 100:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="YT_TITLE_TOO_LONG",
                    message="YouTube video titles cannot exceed 100 characters.",
                )
            )
        if tags and sum(len(t) for t in tags) > 500:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="YT_TAGS_TOO_LONG",
                    message="YouTube tags cannot exceed 500 characters total.",
                )
            )
        issues.append(
            CompatibilityIssue(
                severity="warning",
                code="YT_UNVERIFIED_PRIVATE_DRAFT",
                message="Uploaded as a Private Draft while Google Testing Mode audit is pending.",
                suggested_action="Publish with 1 tap in YouTube Studio after upload.",
            )
        )

    elif platform == PlatformKind.TIKTOK:
        if len(media_items) != 1 or video_count != 1:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="TIKTOK_VIDEO_REQUIRED",
                    message="TikTok Draft upload requires one vertical video.",
                )
            )

    elif platform == PlatformKind.X:
        if _URL_RE.search(text):
            issues.append(
                CompatibilityIssue(
                    severity="warning",
                    code="X_LINK_REACH_AND_COST",
                    message="External links reduce native reach on X (and cost ~$0.20/post on paid API).",
                    suggested_action="Move link into the first reply or keep Phase 1 Assisted Web Intent.",
                )
            )

    return issues


def assert_exact_mode_invariant(*, mode: UserMode, raw_text: str, adapted_text: str) -> None:
    """Enforce verbatim copy preservation whenever EXACT mode is active."""
    if mode == UserMode.EXACT and adapted_text != raw_text:
        raise ValueError("Exact Mode invariant violated: adapted_text differs from raw_text")
