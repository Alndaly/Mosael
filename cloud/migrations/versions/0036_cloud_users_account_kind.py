"""账号带上类型:`standard`(真实用户)/ `test`(审核、演示用的专用账号)。

已有账号全部是真实用户,由 server_default 落成 `standard`,不需要另外回填。

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cloud_users") as batch:
        batch.add_column(sa.Column("account_kind", sa.String(16), nullable=False, server_default="standard"))
        batch.create_check_constraint("ck_cloud_users_account_kind", "account_kind IN ('standard', 'test')")


def downgrade() -> None:
    with op.batch_alter_table("cloud_users") as batch:
        batch.drop_constraint("ck_cloud_users_account_kind", type_="check")
        batch.drop_column("account_kind")
