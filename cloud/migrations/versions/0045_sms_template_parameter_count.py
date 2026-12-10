"""短信模板与群发从单个正文参数改成参数个数与参数列表。

Revision ID: 0045
Revises: 0044
Create Date: 2026-12-10

腾讯云模板可以有 0..N 个 `{n}` 参数。旧模型只记了「有没有一个正文参数」，
历史数据按备注里的 `{n}` 回填个数；旧广播把正文转成第一个参数。
"""

from __future__ import annotations

import json
import re

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0045"
down_revision: str | None = "0044"
branch_labels: str | None = None
depends_on: str | None = None

_PLACEHOLDER = re.compile(r"\{(\d+)\}")


def upgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "cloud_sms_templates",
        sa.Column("parameter_count", sa.Integer(), nullable=False, server_default="0"),
    )
    rows = bind.execute(
        sa.text("SELECT id, has_parameter, note FROM cloud_sms_templates")
    ).mappings().all()
    for row in rows:
        count = len(set(_PLACEHOLDER.findall(row["note"] or "")))
        if count == 0 and row["has_parameter"]:
            count = 1
        bind.execute(
            sa.text("UPDATE cloud_sms_templates SET parameter_count = :count WHERE id = :id"),
            {"count": count, "id": row["id"]},
        )

    op.add_column(
        "cloud_broadcasts",
        sa.Column("sms_template_parameter_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "cloud_broadcasts",
        sa.Column(
            "sms_parameters",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
    )
    rows = bind.execute(
        sa.text("SELECT id, sms_template_has_parameter, body FROM cloud_broadcasts")
    ).mappings().all()
    for row in rows:
        count = 1 if row["sms_template_has_parameter"] else 0
        parameters = [row["body"]] if count and row["body"] else []
        bind.execute(
            sa.text(
                "UPDATE cloud_broadcasts SET sms_template_parameter_count = :count, sms_parameters = :parameters WHERE id = :id"
            ),
            {"count": count, "parameters": json.dumps(parameters, ensure_ascii=False), "id": row["id"]},
        )

    op.drop_column("cloud_sms_templates", "has_parameter")
    op.drop_column("cloud_broadcasts", "sms_template_has_parameter")


def downgrade() -> None:
    bind = op.get_bind()
    op.add_column(
        "cloud_sms_templates",
        sa.Column("has_parameter", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    bind.execute(
        sa.text("UPDATE cloud_sms_templates SET has_parameter = (parameter_count > 0)")
    )
    op.drop_column("cloud_sms_templates", "parameter_count")

    op.add_column(
        "cloud_broadcasts",
        sa.Column("sms_template_has_parameter", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    bind.execute(
        sa.text(
            "UPDATE cloud_broadcasts SET sms_template_has_parameter = (sms_template_parameter_count > 0)"
        )
    )
    op.drop_column("cloud_broadcasts", "sms_parameters")
    op.drop_column("cloud_broadcasts", "sms_template_parameter_count")
