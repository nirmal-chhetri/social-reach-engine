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


class CompleteMediaResponse(BaseModel):
    """Confirmed R2 media asset metadata."""

    asset_id: uuid.UUID
    r2_key: str
    byte_size: int
    mime_type: str
    public_url: str
    upload_verified: bool


class PreparePostRequest(BaseModel):
    """Request to create a Post and prepare per-platform Pre-Flight variants."""

    mode: UserMode = UserMode.OPTIMIZE
    raw_text: str = ""
    source_url: str | None = None
    media_asset_ids: list[uuid.UUID] = Field(default_factory=list)
    target_platforms: list[PlatformKind] = Field(min_length=1)
    made_with_ai: bool = False
    platform_titles: dict[PlatformKind, str] = Field(default_factory=dict)


class UpdateVariantRequest(BaseModel):
    """Per-platform Pre-Flight override payload."""

    is_enabled: bool | None = None
    adapted_text: str | None = None
    title: str | None = None
    seo_keywords: list[str] | None = None
    alt_text: str | None = None


class PublishPostRequest(BaseModel):
    """Schedule or immediately trigger publishing for a prepared post."""

    scheduled_for: datetime | None = None
    execute_now: bool = False


class VariantResponse(BaseModel):
    """Pre-Flight Review Card per-platform variant summary."""

    id: uuid.UUID
    platform: PlatformKind
    is_enabled: bool
    adapted_text: str
    title: str | None
    seo_keywords: list[str]
    alt_text: str | None
    compatibility: dict[str, Any]
    publish_status: PublishStatus
    idempotency_key: str
    scheduled_for: datetime | None
    external_post_id: str | None
    release_url: str | None
    error_code: str | None
    error_message: str | None


class PostReviewResponse(BaseModel):
    """Unified Pre-Flight Review Card response."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    mode: UserMode
    raw_text: str
    source_url: str | None
    made_with_ai: bool
    status: str
    variants: list[VariantResponse]
