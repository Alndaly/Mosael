"""管理台用户组与邮件 / 短信群发。

用户组是运营侧的多对多标签；群发把每个目标落一条收件人明细，后台逐条发送，任务与明细都可审计。
短信正文走腾讯云已审核的通知模板（一个 `{1}` 参数），模板 id 由部署配置提供。

Revision ID: 0040
Revises: 0039
Create Date: 2026-12-09
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0040"
down_revision: str | None = "0039"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "cloud_user_groups",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False, unique=True),
        sa.Column("description", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "cloud_user_group_members",
        sa.Column("group_id", sa.String(64), sa.ForeignKey("cloud_user_groups.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("cloud_users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Index("idx_cloud_user_group_members_user", "user_id"),
    )
    op.create_table(
        "cloud_broadcasts",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("actor_user_id", sa.String(64), sa.ForeignKey("cloud_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("channel", sa.String(16), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("audience", sa.JSON(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("channel IN ('email', 'sms')", name="ck_cloud_broadcasts_channel"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'partial', 'failed')",
            name="ck_cloud_broadcasts_status",
        ),
        sa.Index("idx_cloud_broadcasts_created", "created_at"),
    )
    op.create_table(
        "cloud_broadcast_recipients",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("broadcast_id", sa.String(64), sa.ForeignKey("cloud_broadcasts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(64), sa.ForeignKey("cloud_users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("target", sa.String(320), nullable=False, server_default=""),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("error", sa.String(300), nullable=False, server_default=""),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("broadcast_id", "user_id", name="uq_cloud_broadcast_recipients_user"),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'failed', 'skipped')",
            name="ck_cloud_broadcast_recipients_status",
        ),
        sa.Index("idx_cloud_broadcast_recipients_broadcast", "broadcast_id", "status"),
    )


def downgrade() -> None:
    op.drop_table("cloud_broadcast_recipients")
    op.drop_table("cloud_broadcasts")
    op.drop_table("cloud_user_group_members")
    op.drop_table("cloud_user_groups")
