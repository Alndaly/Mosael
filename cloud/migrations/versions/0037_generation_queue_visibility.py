"""记录生成任务在上游的真实排队位置。

Cloud 自己的 `queued` 只说明任务还没提交；提交给 ComfyUI 之后，任务可能仍在 ComfyUI
的 `queue_pending` 里，也可能已经进入 `queue_running`。没有这三列时两种状态都只能显示
`running`，用户看不到前面还有多少任务。

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cloud_generation_jobs", sa.Column("queue_state", sa.String(16), nullable=True))
    op.add_column("cloud_generation_jobs", sa.Column("queue_position", sa.Integer(), nullable=True))
    op.add_column("cloud_generation_jobs", sa.Column("queue_length", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("cloud_generation_jobs") as batch:
        batch.drop_column("queue_length")
        batch.drop_column("queue_position")
        batch.drop_column("queue_state")
