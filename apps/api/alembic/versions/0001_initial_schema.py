"""Initial RFC-001 schema with multi-tenant workspaces, vault, media, posts, and pgvector.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-14
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from sre.db.base import EmbeddingVector, JSONVariant, StringArray

revision: str = "0001_initial_schema"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    user_mode_enum = sa.Enum("EXACT", "OPTIMIZE", "GENERATE", name="user_mode")
    platform_enum = sa.Enum(
        "linkedin", "instagram", "facebook", "youtube", "tiktok", "x", name="platform_kind"
    )
    publish_status_enum = sa.Enum(
        "DRAFT",
        "SCHEDULED",
        "PENDING_MEDIA",
        "READY_TO_PUBLISH",
        "ARMING_FINALIZE",
        "PUBLISHED",
        "ASSISTED_READY",
        "UNKNOWN_OUTCOME",
        "FAILED",
        name="publish_status",
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("auth_subject", sa.Text(), nullable=True, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "owner_user_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "social_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", platform_enum, nullable=False),
        sa.Column("external_account_id", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("account_handle", sa.Text(), nullable=True),
        sa.Column("encrypted_access_token", sa.LargeBinary(), nullable=False),
        sa.Column("encrypted_refresh_token", sa.LargeBinary(), nullable=True),
        sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scopes", StringArray(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "workspace_id",
            "platform",
            "external_account_id",
            name="uq_social_account_workspace_platform_ext",
        ),
    )

    op.create_table(
        "media_assets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("r2_key", sa.Text(), nullable=False, unique=True),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("byte_size", sa.BigInteger(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("duration_sec", sa.Float(), nullable=True),
        sa.Column("transcript_text", sa.Text(), nullable=True),
        sa.Column("subtitle_r2_key", sa.Text(), nullable=True),
        sa.Column("generated_alt", sa.Text(), nullable=True),
        sa.Column("upload_verified", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("byte_size > 0", name="ck_media_byte_size_positive"),
    )

    op.create_table(
        "posts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("mode", user_mode_enum, nullable=False),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("made_with_ai", sa.Boolean(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "post_media_assets",
        sa.Column(
            "post_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("posts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "media_asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("media_assets.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.CheckConstraint("sort_order >= 0", name="ck_post_media_sort_nonneg"),
    )

    op.create_table(
        "post_variants",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "post_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("posts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "social_account_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("social_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("platform", platform_enum, nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False),
        sa.Column("adapted_text", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("seo_keywords", StringArray(), nullable=False),
        sa.Column("alt_text", sa.Text(), nullable=True),
        sa.Column("structure_tags", JSONVariant, nullable=False),
        sa.Column("compatibility", JSONVariant, nullable=False),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False, unique=True),
        sa.Column("publish_status", publish_status_enum, nullable=False),
        sa.Column("pending_data", JSONVariant, nullable=True),
        sa.Column("external_post_id", sa.Text(), nullable=True),
        sa.Column("release_url", sa.Text(), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("post_id", "platform", name="uq_post_variant_post_platform"),
    )
    op.create_index(
        "idx_post_variants_schedule", "post_variants", ["publish_status", "scheduled_for"]
    )

    op.create_table(
        "post_metrics",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("post_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", platform_enum, nullable=False),
        sa.Column("horizon_tag", sa.Text(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("impressions", sa.BigInteger(), nullable=False),
        sa.Column("views", sa.BigInteger(), nullable=False),
        sa.Column("watch_time_avg_s", sa.Float(), nullable=True),
        sa.Column("likes", sa.BigInteger(), nullable=False),
        sa.Column("comments", sa.BigInteger(), nullable=False),
        sa.Column("shares_sends", sa.BigInteger(), nullable=False),
        sa.Column("saves", sa.BigInteger(), nullable=False),
        sa.Column("normalized_score", sa.Float(), nullable=False),
        sa.UniqueConstraint("variant_id", "horizon_tag", name="uq_post_metric_variant_horizon"),
        sa.CheckConstraint(
            "horizon_tag IN ('T+6h', 'T+24h', 'T+72h', 'T+7d')",
            name="ck_post_metric_horizon_valid",
        ),
    )
    op.create_index(
        "idx_post_metrics_baseline", "post_metrics", ["workspace_id", "platform", "captured_at"]
    )

    op.create_table(
        "style_memory",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("platform", platform_enum, nullable=False),
        sa.Column("source_post_text", sa.Text(), nullable=False),
        sa.Column("structure_tags", JSONVariant, nullable=False),
        sa.Column("embedding", EmbeddingVector(768), nullable=False),
        sa.Column("performance_score", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    if bind.dialect.name == "postgresql":
        op.create_index(
            "idx_style_memory_embedding",
            "style_memory",
            ["embedding"],
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        )

    op.create_table(
        "trend_signals",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column("topic_cluster", sa.Text(), nullable=False),
        sa.Column("platform", platform_enum, nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("title_or_hook", sa.Text(), nullable=False),
        sa.Column("hook_pattern", sa.Text(), nullable=True),
        sa.Column("outlier_score", sa.Float(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("trend_signals")
    op.drop_table("style_memory")
    op.drop_index("idx_post_metrics_baseline", table_name="post_metrics")
    op.drop_table("post_metrics")
    op.drop_index("idx_post_variants_schedule", table_name="post_variants")
    op.drop_table("post_variants")
    op.drop_table("post_media_assets")
    op.drop_table("posts")
    op.drop_table("media_assets")
    op.drop_table("social_accounts")
    op.drop_table("workspaces")
    op.drop_table("users")
