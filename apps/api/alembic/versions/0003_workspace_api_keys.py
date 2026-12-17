"""RFC-003: Add scoped workspace_api_keys table for MCP and agent automation.

Revision ID: 0003_workspace_api_keys
Revises: 0002_multi_account_saas
Create Date: 2026-12-16
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from sre.db.base import StringArray

revision: str = "0003_workspace_api_keys"
down_revision: str | Sequence[str] | None = "0002_multi_account_saas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "workspace_api_keys",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("key_prefix", sa.Text(), nullable=False),
        sa.Column("key_hash", sa.Text(), nullable=False, unique=True),
        sa.Column("scopes", StringArray(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "idx_workspace_api_keys_workspace_id",
        "workspace_api_keys",
        ["workspace_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_workspace_api_keys_workspace_id", table_name="workspace_api_keys")
    op.drop_table("workspace_api_keys")
