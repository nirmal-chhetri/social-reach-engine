"""Pydantic v2 request and response contracts for API endpoints."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from sre.db.models import PlatformKind, PublishStatus, UserMode


class HealthResponse(BaseModel):
    """Liveness response schema."""

    status: Literal["ok"]


class ReadinessResponse(BaseModel):
    """Readiness probe status across database, Redis, and Cloudflare R2."""

    status: Literal["ready", "degraded"]
    checks: dict[str, str]


class PresignMediaRequest(BaseModel):
    """Request to initiate a direct-to-R2 browser upload."""

    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=3, max_length=128)
    byte_size: int = Field(gt=0)


class PresignMediaResponse(BaseModel):
    """Presigned upload details issued to the browser."""

    asset_id: uuid.UUID
    r2_key: str
    upload_url: str
    expires_in_sec: int


class CompleteMediaRequest(BaseModel):
    """Optional client-probed video/image dimensions and duration recorded on upload completion."""

    width: int | None = Field(default=None, ge=1, le=16384)
    height: int | None = Field(default=None, ge=1, le=16384)
    duration_sec: float | None = Field(default=None, gt=0.0, le=86400.0)


class CompleteMediaResponse(BaseModel):
    """Confirmed R2 media asset metadata."""

    asset_id: uuid.UUID
    r2_key: str
    byte_size: int
    mime_type: str
    public_url: str
    upload_verified: bool
    width: int | None = None
    height: int | None = None
    duration_sec: float | None = None


class PreparePostRequest(BaseModel):
    """Request to create a Post and prepare per-platform Pre-Flight variants."""

    mode: UserMode = UserMode.OPTIMIZE
    raw_text: str = ""
    source_url: str | None = None
    media_asset_ids: list[uuid.UUID] = Field(default_factory=list)
    target_platforms: list[PlatformKind] = Field(default_factory=list)
    target_account_ids: list[uuid.UUID] = Field(default_factory=list)
    made_with_ai: bool = False
    platform_titles: dict[PlatformKind, str] = Field(default_factory=dict)


class UpdateVariantRequest(BaseModel):
    """Per-platform Pre-Flight override payload."""

    is_enabled: bool | None = None
    adapted_text: str | None = None
    title: str | None = None
    seo_keywords: list[str] | None = None
    alt_text: str | None = None
    cover_asset_id: uuid.UUID | None = None
    clear_cover: bool = False
    thumb_offset_ms: int | None = Field(default=None, ge=0)
    clear_thumb_offset: bool = False


class PublishPostRequest(BaseModel):
    """Schedule or immediately trigger publishing for a prepared post."""

    scheduled_for: datetime | None = None
    execute_now: bool = False


class ReschedulePostRequest(BaseModel):
    """Move a draft, scheduled, or failed post to a new future UTC slot."""

    scheduled_for: datetime


class BatchScheduleItem(BaseModel):
    """Single post-to-slot assignment inside an atomic batch schedule request."""

    post_id: uuid.UUID
    scheduled_for: datetime


class BatchScheduleRequest(BaseModel):
    """Atomic batch scheduling payload for 1..50 posts."""

    items: list[BatchScheduleItem] = Field(min_length=1, max_length=50)


class RetryVariantRequest(BaseModel):
    """Retry payload for failed variants with double-post safety guard."""

    allow_unknown_override: bool = False


class VariantResponse(BaseModel):
    """Pre-Flight Review Card per-platform variant summary."""

    id: uuid.UUID
    platform: PlatformKind
    social_account_id: uuid.UUID | None = None
    account_label: str | None = None
    is_enabled: bool
    adapted_text: str
    title: str | None
    seo_keywords: list[str]
    alt_text: str | None
    cover_asset_id: uuid.UUID | None = None
    thumb_offset_ms: int | None = None
    structure_tags: dict[str, Any] = Field(default_factory=dict)
    compatibility: dict[str, Any]
    publish_status: PublishStatus
    idempotency_key: str
    scheduled_for: datetime | None
    external_post_id: str | None
    release_url: str | None
    error_code: str | None
    error_message: str | None
    packaging_warnings: list[str] = Field(default_factory=list)
    delivery_note: str | None = None


class PostReviewResponse(BaseModel):
    """Unified Pre-Flight Review Card response."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    mode: UserMode
    raw_text: str
    source_url: str | None
    made_with_ai: bool
    status: str
    created_at: datetime | None = None
    variants: list[VariantResponse]


class TranscribeMediaRequest(BaseModel):
    """Optional transcription request options."""

    language: str | None = Field(default=None, max_length=12)


class TranscribeMediaResponse(BaseModel):
    """Whisper transcription output stored alongside the media asset."""

    asset_id: uuid.UUID
    transcript_text: str
    subtitle_r2_key: str
    srt_content: str
    duration_sec: float | None = None


class OAuthStartResponse(BaseModel):
    """Authorization redirect URL and one-time state token."""

    platform: PlatformKind
    authorize_url: str
    state: str


class SocialAccountResponse(BaseModel):
    """Public summary of an encrypted connected social account (zero token leakage)."""

    account_id: uuid.UUID
    platform: PlatformKind
    external_account_id: str
    display_name: str
    account_handle: str | None
    status: str
    token_expires_at: datetime | None


class IngestMetricsRequest(BaseModel):
    """Manual or webhook-fed raw platform metrics snapshot."""

    horizon_tag: Literal["T+6h", "T+24h", "T+72h", "T+7d"]
    impressions: int = Field(default=0, ge=0)
    views: int = Field(default=0, ge=0)
    watch_time_avg_s: float | None = Field(default=None, ge=0.0)
    likes: int = Field(default=0, ge=0)
    comments: int = Field(default=0, ge=0)
    shares_sends: int = Field(default=0, ge=0)
    saves: int = Field(default=0, ge=0)


class MetricSnapshotResponse(BaseModel):
    """Persisted normalized performance snapshot."""

    metric_id: uuid.UUID
    variant_id: uuid.UUID
    platform: PlatformKind
    horizon_tag: str
    normalized_score: float
    impressions: int
    views: int
    likes: int
    comments: int
    shares_sends: int
    saves: int


class PlatformOverviewResponse(BaseModel):
    """Per-platform metrics rollup."""

    platform: PlatformKind
    variants_measured: int
    total_impressions: int
    total_views: int
    total_likes: int
    total_comments: int
    total_shares_sends: int
    total_saves: int
    avg_normalized_score: float


class StructurePatternResponse(BaseModel):
    """Empirical performance grouped by hook and post format."""

    platform: PlatformKind
    hook_type: str
    post_format: str
    sample_count: int
    avg_normalized_score: float


class AnalyticsOverviewResponse(BaseModel):
    """Closed-loop workspace reach overview and winning structure leaderboard."""

    window_days: int
    platforms: list[PlatformOverviewResponse]
    top_patterns: list[StructurePatternResponse]


class IngestTrendsRequest(BaseModel):
    """Optional overrides for ingesting free YouTube or RSS trend signals."""

    topic_cluster: str = "tech_ai"
    video_category_id: str = "28"
    region_code: str = "US"
    rss_feed_url: str | None = None
    rss_platform: PlatformKind = PlatformKind.LINKEDIN


class TrendSignalResponse(BaseModel):
    """Persisted trend hook pattern."""

    id: uuid.UUID
    topic_cluster: str
    platform: PlatformKind
    source: str
    title_or_hook: str
    hook_pattern: str | None
    outlier_score: float


class BootstrapWorkspaceRequest(BaseModel):
    """Idempotent solo workspace bootstrap payload for Phase 1 setup."""

    email: str = "founder@local.dev"
    display_name: str = "Creator"
    workspace_name: str = "Primary Studio"
    passcode: str = ""


class WorkspaceSummaryResponse(BaseModel):
    """Workspace summary and active social connections (zero token exposure)."""

    workspace_id: uuid.UUID
    name: str
    accounts: list[SocialAccountResponse]
    access_token: str | None = None
    auth_required: bool = False
