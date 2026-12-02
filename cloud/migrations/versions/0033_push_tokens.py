"""设备互连的推送(ADR 0115 §7):手机交给 Cloud 的 APNs 令牌。

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-03
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cloud_push_tokens",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("cloud_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "device_token_id", sa.String(64), sa.ForeignKey("cloud_device_tokens.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("job_id", sa.String(64), nullable=False),
        sa.Column("apns_token", sa.String(200), nullable=False),
        sa.Column("environment", sa.String(16), nullable=False),
        sa.Column("locale", sa.String(8), nullable=False),
        sa.Column("activity_title", sa.String(120), nullable=False),
        sa.Column("activity_symbol", sa.String(80), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("device_token_id", "purpose", "job_id", name="uq_cloud_push_tokens_device_purpose_job"),
    )
    op.create_index("idx_cloud_push_tokens_user", "cloud_push_tokens", ["user_id", "purpose"])


def downgrade() -> None:
    op.drop_index("idx_cloud_push_tokens_user", table_name="cloud_push_tokens")
    op.drop_table("cloud_push_tokens")
