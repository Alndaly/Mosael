"""素材内容 SHA-256 的那条迁移。

旧形状没有 `assets.content_sha256`;新列给导入去重和共享文件生命周期用。
老素材不在迁移里回填哈希,保持空串继续读写。这条测试喂它旧形状的库,
验列与索引补上了,再跑一次什么都不做。
"""

from __future__ import annotations

from sqlalchemy import text

from app.core.db import engine
from app.db.migrations import _create_current_schema, _migrate_assets_content_hash
from tests.util import fresh_client, insert_asset


def test_old_assets_get_content_hash_column_and_index_once() -> None:
    ws = fresh_client().post(
        "/api/workspaces", json={"name": "W"}
    ).json()["id"]
    asset_id = insert_asset(ws, kind="image", name="旧素材")

    with engine.begin() as conn:
        conn.execute(text("DROP INDEX IF EXISTS idx_assets_workspace_content"))
        conn.execute(text("ALTER TABLE assets DROP COLUMN content_sha256"))

    _migrate_assets_content_hash()
    _create_current_schema()

    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(assets)"))}
        indexes = {row[1] for row in conn.execute(text("PRAGMA index_list(assets)"))}
        value = conn.execute(
            text("SELECT content_sha256 FROM assets WHERE id = :i"),
            {"i": asset_id},
        ).scalar_one()
    assert "content_sha256" in columns
    assert "idx_assets_workspace_content" in indexes
    assert value == "", "老素材不回填哈希,继续用原文件"

    _migrate_assets_content_hash()
    with engine.begin() as conn:
        assert conn.execute(
            text("SELECT content_sha256 FROM assets WHERE id = :i"),
            {"i": asset_id},
        ).scalar_one() == ""
