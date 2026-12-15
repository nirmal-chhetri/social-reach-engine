"""RFC-002: Multi-account PostVariant target_key, BYOK AI keys, and scale indexes.

Revision ID: 0002_multi_account_saas
Revises: 0001_initial_schema
Create Date: 2026-12-15
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_multi_account_saas"
down_revision: str | Sequence[str] | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "workspaces",
        sa.Column("plan_tier", sa.Text(), nullable=False, server_default="free"),
    )
    op.add_column(
        "workspaces",
        sa.Column("encrypted_gemini_key", sa.LargeBinary(), nullable=True),
    )
    op.add_column(
        "workspaces",
        sa.Column("encrypted_groq_key", sa.LargeBinary(), nullable=True),
    )

    op.add_column(
        "post_variants",
        sa.Column("target_key", sa.Text(), nullable=False, server_default=""),
    )
    op.execute(
        "UPDATE post_variants SET target_key = COALESCE(CAST(social_account_id AS TEXT), 'platform:' || platform)"
    )

    with op.batch_alter_table("post_variants") as batch_op:
        batch_op.drop_constraint("uq_post_variant_post_platform", type_="unique")
        batch_op.create_unique_constraint("uq_post_variant_post_target", ["post_id", "target_key"])
        batch_op.create_index(
            "idx_post_variants_workspace_created",
            ["workspace_id", "created_at"],
        )


def downgrade() -> None:
    with op.batch_alter_table("post_variants") as batch_op:
        batch_op.drop_index("idx_post_variants_workspace_created")
        batch_op.drop_constraint("uq_post_variant_post_target", type_="unique")
        batch_op.create_unique_constraint("uq_post_variant_post_platform", ["post_id", "platform"])
        batch_op.drop_column("target_key")

    op.drop_column("workspaces", "encrypted_groq_key")
    op.drop_column("workspaces", "encrypted_gemini_key")
    op.drop_column("workspaces", "plan_tier")
