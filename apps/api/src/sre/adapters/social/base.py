"""Abstract SocialPlatformAdapter contract and shared value objects."""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sre.db.models import PlatformKind, PublishStatus
from sre.services.compatibility import (
    CompatibilityIssue,
    MediaSpec,
    check_platform_compatibility,
)


@dataclass(frozen=True)
class MediaAssetPayload:
    """Verified media object metadata handed to social adapters."""

    asset_id: uuid.UUID
    r2_key: str
    public_url: str
    mime_type: str
    byte_size: int
    width: int | None = None
    height: int | None = None
    duration_sec: float | None = None
    alt_text: str | None = None
    subtitle_r2_key: str | None = None
    subtitle_srt: str | None = None


@dataclass(frozen=True)
class VariantPayload:
    """Platform-ready variant content passed into an adapter."""

    variant_id: uuid.UUID
    workspace_id: uuid.UUID
    platform: PlatformKind
    external_account_id: str
    adapted_text: str
    title: str | None = None
    seo_keywords: list[str] = field(default_factory=list)
    alt_text: str | None = None
    made_with_ai: bool = False
    account_handle: str | None = None
    cover_public_url: str | None = None
    cover_mime_type: str | None = None
    cover_byte_size: int | None = None
    thumb_offset_ms: int | None = None


@dataclass(frozen=True)
class PublishStepResult:
    """Normalized outcome of initiate_publish, check_status, or finalize_publish."""

    state: PublishStatus
    pending_data: dict[str, Any] | None = None
    external_post_id: str | None = None
    release_url: str | None = None
    error_code: str | None = None
    error_message: str | None = None


def publish_error_state(status: int) -> PublishStatus:
    """A timed out or server-failed write can already have reached the platform."""
    if status == 408 or status >= 500:
        return PublishStatus.UNKNOWN_OUTCOME
    return PublishStatus.FAILED


@dataclass(frozen=True)
class RawPlatformMetrics:
    """Platform-reported metrics prior to normalized reach scoring."""

    impressions: int = 0
    views: int = 0
    watch_time_avg_s: float | None = None
    likes: int = 0
    comments: int = 0
    shares_sends: int = 0
    saves: int = 0


@dataclass(frozen=True)
class OAuthTokenBundle:
    """Refreshed OAuth credential pair."""

    access_token: str
    refresh_token: str | None = None
    expires_at: datetime | None = None


class SocialPlatformAdapter(ABC):
    """Strict interface isolating every platform integration behind uniform contracts."""

    platform: PlatformKind
    requires_oauth_token: bool = True

    def validate_compatibility(
        self, variant: VariantPayload, media: list[MediaAssetPayload]
    ) -> list[CompatibilityIssue]:
        """Run deterministic platform rules with zero network I/O."""
        specs = [
            MediaSpec(
                mime_type=m.mime_type,
                duration_sec=m.duration_sec,
                alt_text=m.alt_text or variant.alt_text,
            )
            for m in media
        ]
        return check_platform_compatibility(
            platform=self.platform,
            text=variant.adapted_text,
            title=variant.title,
            media=specs,
            tags=variant.seo_keywords,
        )

    @abstractmethod
    async def initiate_publish(
        self,
        variant: VariantPayload,
        media: list[MediaAssetPayload],
        access_token: str,
    ) -> PublishStepResult:
        """Start container upload / upload session or return READY_TO_PUBLISH / ASSISTED_READY."""

    @abstractmethod
    async def check_status(
        self,
        pending_data: dict[str, Any],
        access_token: str,
    ) -> PublishStepResult:
        """Poll media processing status or witness armed finalization."""

    @abstractmethod
    async def finalize_publish(
        self,
        pending_data: dict[str, Any],
        access_token: str,
    ) -> PublishStepResult:
        """Execute final publish mutation after media readiness and idempotency arming."""

    @abstractmethod
    async def fetch_metrics(
        self,
        external_post_id: str,
        access_token: str,
    ) -> RawPlatformMetrics | None:
        """Fetch raw impressions, views, and engagement counts."""

    @abstractmethod
    async def refresh_token(self, refresh_token: str) -> OAuthTokenBundle:
        """Exchange refresh token for updated credentials."""
