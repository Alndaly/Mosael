"""设备互连(ADR 0115 §4):主机登记时带上局域网地址,同一 Wi‑Fi 的手机拿去直连。

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-02
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels = None
depends_on = None

#: PostgreSQL 上落 JSONB;SQLite 上用 JSON。
JSONType = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("cloud_remote_hosts") as batch:
        batch.add_column(sa.Column("addresses", JSONType, nullable=False, server_default=sa.text("'[]'")))


def downgrade() -> None:
    with op.batch_alter_table("cloud_remote_hosts") as batch:
        batch.drop_column("addresses")
