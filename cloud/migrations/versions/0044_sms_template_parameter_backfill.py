"""从旧模板备注恢复 {1} 参数标记。

Revision ID: 0044
Revises: 0043
Create Date: 2026-12-10

0032 之前的模板只有一个备注字段，没有「是否带参数」。历史备注里写了 {1} 的
按带参数处理；没有占位符的模板是固定文案，按无参数处理。管理台仍可逐条纠正。
"""

from __future__ import annotations

from alembic import op

revision: str = "0044"
down_revision: str | None = "0043"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE cloud_sms_templates
        SET has_parameter = CASE WHEN note LIKE '%{1}%' THEN TRUE ELSE FALSE END
        """
    )


def downgrade() -> None:
    op.execute("UPDATE cloud_sms_templates SET has_parameter = TRUE")
