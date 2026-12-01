"""设备互连(ADR 0115):主机目录与中转月度用量。

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cloud_remote_hosts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("cloud_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "device_token_id", sa.String(64), sa.ForeignKey("cloud_device_tokens.id", ondelete="CASCADE"),
            nullable=False, unique=True,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("public_key", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
    )
    op.create_index("idx_cloud_remote_hosts_user", "cloud_remote_hosts", ["user_id"])
    op.create_table(
        "cloud_relay_usage",
        sa.Column("user_id", sa.String(64), sa.ForeignKey("cloud_users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("month", sa.String(7), primary_key=True),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cloud_relay_usage")
    op.drop_index("idx_cloud_remote_hosts_user", table_name="cloud_remote_hosts")
    op.drop_table("cloud_remote_hosts")
