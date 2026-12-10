"""修正历史群发状态：全部跳过是失败，部分跳过是部分完成。

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0046"
down_revision: str | None = "0045"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE cloud_broadcasts
            SET status = CASE WHEN sent = 0 THEN 'failed' ELSE 'partial' END
            WHERE status = 'completed' AND skipped > 0
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            UPDATE cloud_broadcasts
            SET status = 'completed'
            WHERE status IN ('failed', 'partial') AND sent = 0 AND failed = 0 AND skipped > 0
            """
        )
    )
