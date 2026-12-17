"""RFC-005: Add cover_asset_id and thumb_offset_ms on post_variants for short-form video packaging.

Revision ID: 0004_short_form_packaging
Revises: 0003_workspace_api_keys
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_short_form_packaging"
down_revision: str | Sequence[str] | None = "0003_workspace_api_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("post_variants") as batch_op:
        batch_op.add_column(sa.Column("cover_asset_id", sa.Uuid(as_uuid=True), nullable=True))
        batch_op.add_column(sa.Column("thumb_offset_ms", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_post_variants_cover_asset_id",
            "media_assets",
            ["cover_asset_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_check_constraint(
            "ck_post_variants_thumb_offset_nonneg",
            "thumb_offset_ms IS NULL OR thumb_offset_ms >= 0",
        )
        batch_op.create_index("idx_post_variants_cover_asset_id", ["cover_asset_id"])


def downgrade() -> None:
    with op.batch_alter_table("post_variants") as batch_op:
        batch_op.drop_index("idx_post_variants_cover_asset_id")
        batch_op.drop_constraint("ck_post_variants_thumb_offset_nonneg", type_="check")
        batch_op.drop_constraint("fk_post_variants_cover_asset_id", type_="foreignkey")
        batch_op.drop_column("thumb_offset_ms")
        batch_op.drop_column("cover_asset_id")
