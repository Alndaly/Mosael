"""短信模板区分有无正文参数，广播保存发送时的参数快照。

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: str | None = "0042"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "cloud_sms_templates",
        sa.Column("has_parameter", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "cloud_broadcasts",
        sa.Column("sms_template_has_parameter", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("cloud_broadcasts", "sms_template_has_parameter")
    op.drop_column("cloud_sms_templates", "has_parameter")
