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


_TIKTOK_ALLOWED_VIDEO_MIMES = frozenset({"video/mp4", "video/quicktime", "video/webm"})
_IG_MAX_COVER_BYTES = 8 * 1024 * 1024
_YT_MAX_COVER_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class MediaSpec:
    """Lightweight media summary passed to deterministic compatibility rules."""

    mime_type: str
    duration_sec: float | None = None
    alt_text: str | None = None
    width: int | None = None
    height: int | None = None
    byte_size: int | None = None
    has_subtitles: bool = False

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
    cover_mime_type: str | None = None,
    cover_byte_size: int | None = None,
    thumb_offset_ms: int | None = None,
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
        if len(media_items) == 1 and media_items[0].is_video:
            reel = media_items[0]
            if reel.duration_sec is not None and reel.duration_sec < 3.0:
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="IG_REELS_TOO_SHORT",
                        message="Instagram Reels require a minimum duration of 3 seconds.",
                    )
                )
            elif reel.duration_sec is not None and reel.duration_sec > 900.0:
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="IG_REELS_TOO_LONG",
                        message="Instagram Reels API supports videos up to 15 minutes (900s).",
                    )
                )
            elif reel.duration_sec is not None and reel.duration_sec > 90.0:
                issues.append(
                    CompatibilityIssue(
                        severity="warning",
                        code="IG_REELS_OPTIMAL_DURATION",
                        message="Reels over 90 seconds may receive reduced recommendation reach.",
                        suggested_action="Trim to 90 seconds or less for peak Reels discovery.",
                    )
                )
            if reel.width and reel.height and reel.width > reel.height:
                issues.append(
                    CompatibilityIssue(
                        severity="warning",
                        code="IG_REELS_LANDSCAPE",
                        message=f"Landscape video ({reel.width}x{reel.height}) will be letterboxed in Reels.",
                        suggested_action="Export vertical 9:16 video for full-screen Reels playback.",
                    )
                )
            if cover_mime_type is not None and cover_mime_type.strip().lower() != "image/jpeg":
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="IG_COVER_JPEG_ONLY",
                        message="Instagram Reels custom cover images must be JPEG (image/jpeg).",
                        suggested_action="Capture a JPEG frame or upload a .jpg cover image.",
                    )
                )
            if cover_byte_size is not None and cover_byte_size > _IG_MAX_COVER_BYTES:
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="IG_COVER_TOO_LARGE",
                        message="Instagram Reels cover image cannot exceed 8 MB.",
                    )
                )
            if (
                thumb_offset_ms is not None
                and reel.duration_sec is not None
                and (thumb_offset_ms / 1000.0) > reel.duration_sec
            ):
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="IG_THUMB_OFFSET_OUT_OF_RANGE",
                        message="Instagram cover frame offset exceeds the video's duration.",
                        suggested_action="Choose a frame offset within the video length.",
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
        if len(media_items) == 1 and media_items[0].is_video:
            yt_video = media_items[0]
            if (
                yt_video.width
                and yt_video.height
                and yt_video.height >= yt_video.width
                and yt_video.duration_sec is not None
                and yt_video.duration_sec > 180.0
            ):
                issues.append(
                    CompatibilityIssue(
                        severity="warning",
                        code="YT_SHORTS_OVER_180S",
                        message="Vertical/square videos over 3 minutes (180s) publish as standard videos, not Shorts.",
                        suggested_action="Trim to 180s or under to qualify for the YouTube Shorts shelf.",
                    )
                )
            if not yt_video.has_subtitles:
                issues.append(
                    CompatibilityIssue(
                        severity="warning",
                        code="YT_SUBTITLES_MISSING",
                        message="No .srt captions attached yet for YouTube search & retention.",
                        suggested_action="Click Generate .srt with Whisper before publishing.",
                    )
                )
        if cover_mime_type is not None and cover_mime_type.strip().lower() not in (
            "image/jpeg",
            "image/png",
        ):
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="YT_COVER_INVALID_TYPE",
                    message="YouTube custom thumbnails must be JPEG or PNG.",
                )
            )
        if cover_byte_size is not None and cover_byte_size > _YT_MAX_COVER_BYTES:
            issues.append(
                CompatibilityIssue(
                    severity="error",
                    code="YT_COVER_TOO_LARGE",
                    message="YouTube custom thumbnails cannot exceed 2 MB.",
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
                    suggested_action="Attach a video or skip TikTok for text/image posts.",
                )
            )
        else:
            tt_video = media_items[0]
            if tt_video.mime_type.strip().lower() not in _TIKTOK_ALLOWED_VIDEO_MIMES:
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="TIKTOK_UNSUPPORTED_VIDEO_MIME",
                        message=f"TikTok supports MP4, MOV, or WebM videos (got {tt_video.mime_type}).",
                    )
                )
            if tt_video.duration_sec is not None and tt_video.duration_sec > 600.0:
                issues.append(
                    CompatibilityIssue(
                        severity="error",
                        code="TIKTOK_VIDEO_TOO_LONG",
                        message="TikTok Draft Inbox videos cannot exceed 10 minutes (600s).",
                    )
                )
            if tt_video.width and tt_video.height and tt_video.width > tt_video.height:
                issues.append(
                    CompatibilityIssue(
                        severity="warning",
                        code="TIKTOK_LANDSCAPE_VIDEO",
                        message=f"Landscape video ({tt_video.width}x{tt_video.height}) underperforms on TikTok.",
                        suggested_action="Use vertical 9:16 framing for full-screen TikTok feed reach.",
                    )
                )
            issues.append(
                CompatibilityIssue(
                    severity="warning",
                    code="TIKTOK_DRAFT_INBOX_WORKFLOW",
                    message="Delivers directly to your TikTok Draft Inbox via chunked upload.",
                    suggested_action="Finish audio, confirm the AI-generated label, and tap Post in the TikTok app.",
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
