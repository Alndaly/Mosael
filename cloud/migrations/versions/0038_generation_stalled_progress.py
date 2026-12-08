"""记录生成任务的最近进展，给卡住的上游任务一个超时边界。

`updated_at` 每次轮询都会变，不能用来判断有没有进展；这里只在新任务创建、提交成功或
上游队列位置变化时更新 `last_progress_at`。worker 超过配置的时间没有看到它变化，就按
「长时间无进展」结束任务并释放预占。

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("cloud_generation_jobs", sa.Column("last_progress_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("cloud_generation_jobs") as batch:
        batch.drop_column("last_progress_at")
