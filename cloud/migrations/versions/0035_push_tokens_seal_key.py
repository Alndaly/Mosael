"""通知令牌带上设备公钥(ADR 0121):主机按它封通知详情,Cloud 按它挑出给这台的那一份密文。

旧的通知令牌没有设备公钥,收不到详情 —— 直接删掉,不留「没有公钥就只发明文」的分支:手机下次连上电脑会重新登记
(`PushCenter.activate` 每次连上都登记一遍)。实时活动的令牌不受影响(`seal_key` 是空串)。

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-05
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DELETE FROM cloud_push_tokens WHERE purpose = 'alert'")
    op.add_column("cloud_push_tokens", sa.Column("seal_key", sa.String(64), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("cloud_push_tokens", "seal_key")
