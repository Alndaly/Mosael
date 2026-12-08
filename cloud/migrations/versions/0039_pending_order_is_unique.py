"""同一人、同一套餐、同一渠道最多一笔待支付订单。

`create_order` 原来只做「先查再插」,两个并发请求可以同时查不到、各插一笔 pending。这个迁移先把历史上可能出现的
重复 pending 关成 `closed`(保留最新一笔),再用部分唯一索引把「一笔待支付」变成数据库不变量。索引只约束
`status = 'pending'`,已支付 / 已关闭 / 待核对的订单不受影响。

Revision ID: 0039
Revises: 0036
Create Date: 2026-12-08
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: str | None = "0038"
branch_labels: str | None = None
depends_on: str | None = None

_orders = sa.table(
    "cloud_orders",
    sa.column("id", sa.String),
    sa.column("user_id", sa.String),
    sa.column("plan_id", sa.String),
    sa.column("channel", sa.String),
    sa.column("status", sa.String),
    sa.column("created_at", sa.DateTime),
    sa.column("note", sa.String),
)


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.select(
            _orders.c.id,
            _orders.c.user_id,
            _orders.c.plan_id,
            _orders.c.channel,
        )
        .where(_orders.c.status == "pending")
        .order_by(_orders.c.created_at.desc())
    ).all()
    seen: set[tuple[str | None, str, str]] = set()
    for order_id, user_id, plan_id, channel in rows:
        key = (user_id, plan_id, channel)
        if key in seen:
            bind.execute(
                _orders.update()
                .where(_orders.c.id == order_id)
                .values(
                    status="closed",
                    note="superseded by the newer pending order (0039)",
                )
            )
        else:
            seen.add(key)
    op.create_index(
        "uq_cloud_orders_pending_choice",
        "cloud_orders",
        ["user_id", "plan_id", "channel"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index("uq_cloud_orders_pending_choice", table_name="cloud_orders")
