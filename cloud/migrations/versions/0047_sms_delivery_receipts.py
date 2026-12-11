"""短信发送记录增加腾讯云 SerialNo 与送达回执状态。

提交成功只代表腾讯云受理，真正的送达结果通过回执异步返回。历史记录没有 SerialNo，
送达状态保持 pending，界面不能再把「已提交」显示成「已发送」。

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-11
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0047"
down_revision: str | None = "0046"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("cloud_broadcasts", sa.Column("delivered", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column("cloud_broadcasts", sa.Column("delivery_failed", sa.Integer(), nullable=False, server_default=sa.text("0")))
    op.add_column(
        "cloud_broadcast_recipients",
        sa.Column("provider_message_id", sa.String(length=96), nullable=False, server_default=sa.text("''")),
    )
    op.add_column(
        "cloud_broadcast_recipients",
        sa.Column("delivery_status", sa.String(length=16), nullable=False, server_default=sa.text("'pending'")),
    )
    op.add_column(
        "cloud_broadcast_recipients",
        sa.Column("delivery_error", sa.String(length=300), nullable=False, server_default=sa.text("''")),
    )
    op.add_column("cloud_broadcast_recipients", sa.Column("delivered_at", sa.DateTime(), nullable=True))
    op.create_index(
        "idx_cloud_broadcast_recipients_message_id",
        "cloud_broadcast_recipients",
        ["provider_message_id"],
    )


def downgrade() -> None:
    op.drop_index("idx_cloud_broadcast_recipients_message_id", table_name="cloud_broadcast_recipients")
    op.drop_column("cloud_broadcast_recipients", "delivered_at")
    op.drop_column("cloud_broadcast_recipients", "delivery_error")
    op.drop_column("cloud_broadcast_recipients", "delivery_status")
    op.drop_column("cloud_broadcast_recipients", "provider_message_id")
    op.drop_column("cloud_broadcasts", "delivery_failed")
    op.drop_column("cloud_broadcasts", "delivered")
