"""管理台可维护多份短信通知模板，群发保存所选模板快照。

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-10
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: str | None = "0041"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "cloud_sms_templates",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("template_id", sa.String(64), nullable=False),
        sa.Column("note", sa.String(300), nullable=False, server_default=""),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("template_id", name="uq_cloud_sms_templates_template_id"),
    )
    op.add_column("cloud_broadcasts", sa.Column("sms_template_id", sa.String(64), nullable=True))
    op.add_column("cloud_broadcasts", sa.Column("sms_template_name", sa.String(160), nullable=False, server_default=""))
    op.add_column("cloud_broadcasts", sa.Column("sms_template_external_id", sa.String(64), nullable=False, server_default=""))

    bind = op.get_bind()
    existing = bind.execute(
        sa.text("SELECT value FROM cloud_settings WHERE key = 'sms.notice_template_id'")
    ).fetchone()
    if existing is not None:
        external_id = str(existing[0] or "").strip()
        if external_id:
            moment = datetime.now(UTC).replace(tzinfo=None)
            bind.execute(
                sa.text(
                    "INSERT INTO cloud_sms_templates "
                    "(id, name, template_id, note, enabled, created_at, updated_at) "
                    "VALUES (:id, :name, :template_id, :note, :enabled, :created_at, :updated_at)"
                ),
                {
                    "id": uuid.uuid4().hex,
                    "name": "默认通知模板",
                    "template_id": external_id,
                    "note": "从旧版单模板配置迁移",
                    "enabled": True,
                    "created_at": moment,
                    "updated_at": moment,
                },
            )
        bind.execute(sa.text("DELETE FROM cloud_settings WHERE key = 'sms.notice_template_id'"))


def downgrade() -> None:
    bind = op.get_bind()
    first = bind.execute(
        sa.text("SELECT template_id FROM cloud_sms_templates ORDER BY created_at LIMIT 1")
    ).fetchone()
    if first is not None:
        bind.execute(
            sa.text(
                "INSERT INTO cloud_settings (key, value, updated_at) "
                "VALUES ('sms.notice_template_id', :value, :updated_at)"
            ),
            {"value": str(first[0]), "updated_at": datetime.now(UTC).replace(tzinfo=None)},
        )
    op.drop_column("cloud_broadcasts", "sms_template_external_id")
    op.drop_column("cloud_broadcasts", "sms_template_name")
    op.drop_column("cloud_broadcasts", "sms_template_id")
    op.drop_table("cloud_sms_templates")
