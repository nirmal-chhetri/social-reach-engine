"""Multi-tenant relational + pgvector ORM schema aligned with RFC-001."""

from __future__ import annotations

import enum
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from sre.db.base import Base, EmbeddingVector, JSONVariant, StringArray


def _utcnow() -> datetime:
    return datetime.now(UTC)


class UserMode(enum.StrEnum):
    """Explicit post processing modes preserving user autonomy."""

    EXACT = "EXACT"
    OPTIMIZE = "OPTIMIZE"
    GENERATE = "GENERATE"


class PlatformKind(enum.StrEnum):
    """Supported social distribution platforms."""

    LINKEDIN = "linkedin"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    YOUTUBE = "youtube"
    TIKTOK = "tiktok"
    X = "x"


class PublishStatus(enum.StrEnum):
    """Two-phase idempotent publishing state machine."""

    DRAFT = "DRAFT"
    SCHEDULED = "SCHEDULED"
    PENDING_MEDIA = "PENDING_MEDIA"
    READY_TO_PUBLISH = "READY_TO_PUBLISH"
    ARMING_FINALIZE = "ARMING_FINALIZE"
    PUBLISHED = "PUBLISHED"
    ASSISTED_READY = "ASSISTED_READY"
    UNKNOWN_OUTCOME = "UNKNOWN_OUTCOME"
    FAILED = "FAILED"


class User(Base):
    """Application operator or SaaS user account."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    auth_subject: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class Workspace(Base):
    """Multi-tenant isolation boundary (single solo workspace in Phase 1)."""

    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    plan_tier: Mapped[str] = mapped_column(Text, default="free", nullable=False)
    encrypted_gemini_key: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    encrypted_groq_key: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class SocialAccount(Base):
    """Connected social profile with AES-256-GCM encrypted OAuth tokens."""

    __tablename__ = "social_accounts"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "platform",
            "external_account_id",
            name="uq_social_account_workspace_platform_ext",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[PlatformKind] = mapped_column(
        Enum(PlatformKind, name="platform_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    external_account_id: Mapped[str] = mapped_column(Text, nullable=False)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    account_handle: Mapped[str | None] = mapped_column(Text, nullable=True)
    encrypted_access_token: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    encrypted_refresh_token: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    scopes: Mapped[list[str]] = mapped_column(StringArray, default=list, nullable=False)
    status: Mapped[str] = mapped_column(Text, default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )


class MediaAsset(Base):
    """Media uploaded directly to Cloudflare R2 and optional extracted captions/alt text."""

    __tablename__ = "media_assets"
    __table_args__ = (CheckConstraint("byte_size > 0", name="ck_media_byte_size_positive"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    r2_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    mime_type: Mapped[str] = mapped_column(Text, nullable=False)
    byte_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    transcript_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle_r2_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_alt: Mapped[str | None] = mapped_column(Text, nullable=True)
    upload_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class PostMediaAsset(Base):
    """Ordered join table giving referential integrity for carousel/multi-media posts."""

    __tablename__ = "post_media_assets"
    __table_args__ = (CheckConstraint("sort_order >= 0", name="ck_post_media_sort_nonneg"),)

    post_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True
    )
    media_asset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("media_assets.id", ondelete="RESTRICT"), primary_key=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Post(Base):
    """Master content submission prior to per-platform adaptation."""

    __tablename__ = "posts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    mode: Mapped[UserMode] = mapped_column(
        Enum(UserMode, name="user_mode"), default=UserMode.OPTIMIZE, nullable=False
    )
    raw_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    made_with_ai: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(Text, default="draft", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    variants: Mapped[list[PostVariant]] = relationship(
        back_populates="post", cascade="all, delete-orphan"
    )


class PostVariant(Base):
    """Per-account copy, compatibility checks, and idempotent publish state."""

    __tablename__ = "post_variants"
    __table_args__ = (
        UniqueConstraint("post_id", "target_key", name="uq_post_variant_post_target"),
        CheckConstraint(
            "thumb_offset_ms IS NULL OR thumb_offset_ms >= 0",
            name="ck_post_variants_thumb_offset_nonneg",
        ),
        Index("idx_post_variants_schedule", "publish_status", "scheduled_for"),
        Index("idx_post_variants_workspace_created", "workspace_id", "created_at"),
        Index("idx_post_variants_cover_asset_id", "cover_asset_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    post_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("posts.id", ondelete="CASCADE"), nullable=False
    )
    social_account_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("social_accounts.id", ondelete="SET NULL"), nullable=True
    )
    platform: Mapped[PlatformKind] = mapped_column(
        Enum(PlatformKind, name="platform_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    target_key: Mapped[str] = mapped_column(Text, default="", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    adapted_text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    seo_keywords: Mapped[list[str]] = mapped_column(StringArray, default=list, nullable=False)
    alt_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    cover_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("media_assets.id", ondelete="SET NULL"), nullable=True
    )
    thumb_offset_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    structure_tags: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, default=dict, nullable=False
    )
    compatibility: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, default=lambda: {"errors": [], "warnings": []}, nullable=False
    )
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    publish_status: Mapped[PublishStatus] = mapped_column(
        Enum(PublishStatus, name="publish_status"), default=PublishStatus.DRAFT, nullable=False
    )
    pending_data: Mapped[dict[str, Any] | None] = mapped_column(JSONVariant, nullable=True)
    external_post_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    release_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, nullable=False
    )

    post: Mapped[Post] = relationship(back_populates="variants")


class PostMetric(Base):
    """Time-series analytics snapshots and normalized reach scores."""

    __tablename__ = "post_metrics"
    __table_args__ = (
        UniqueConstraint("variant_id", "horizon_tag", name="uq_post_metric_variant_horizon"),
        CheckConstraint(
            "horizon_tag IN ('T+6h', 'T+24h', 'T+72h', 'T+7d')",
            name="ck_post_metric_horizon_valid",
        ),
        Index("idx_post_metrics_baseline", "workspace_id", "platform", "captured_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("post_variants.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[PlatformKind] = mapped_column(
        Enum(PlatformKind, name="platform_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    horizon_tag: Mapped[str] = mapped_column(Text, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
    impressions: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    views: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    watch_time_avg_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    likes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    comments: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    shares_sends: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    saves: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    normalized_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class StyleMemory(Base):
    """Top-performing historical post embeddings for voice-grounded RAG."""

    __tablename__ = "style_memory"
    __table_args__ = (
        Index(
            "idx_style_memory_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    platform: Mapped[PlatformKind] = mapped_column(
        Enum(PlatformKind, name="platform_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    source_post_text: Mapped[str] = mapped_column(Text, nullable=False)
    structure_tags: Mapped[dict[str, Any]] = mapped_column(
        JSONVariant, default=dict, nullable=False
    )
    embedding: Mapped[list[float]] = mapped_column(EmbeddingVector(768), nullable=False)
    performance_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class TrendSignal(Base):
    """Free, legal trend and hook-pattern signals (YouTube mostPopular, RSS, Reddit)."""

    __tablename__ = "trend_signals"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    topic_cluster: Mapped[str] = mapped_column(Text, nullable=False)
    platform: Mapped[PlatformKind] = mapped_column(
        Enum(PlatformKind, name="platform_kind", values_callable=lambda e: [m.value for m in e]),
        nullable=False,
    )
    source: Mapped[str] = mapped_column(Text, nullable=False)
    title_or_hook: Mapped[str] = mapped_column(Text, nullable=False)
    hook_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)
    outlier_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )


class WorkspaceApiKey(Base):
    """Scoped workspace API key for MCP and agent automation (HMAC-SHA256 hashed at rest)."""

    __tablename__ = "workspace_api_keys"
    __table_args__ = (Index("idx_workspace_api_keys_workspace_id", "workspace_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    key_prefix: Mapped[str] = mapped_column(Text, nullable=False)
    key_hash: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(StringArray(), default=list, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, nullable=False
    )
