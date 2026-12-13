"""ADR 0126 决定 2 的加列迁移:`provider_models.prompt_cache`(提示缓存留多久)。

老库上补列、老行留空(= 自动，和升级前的行为一样)、再跑一次什么都不做;表还没建就不动。
测试夹具是按现在的模型建的库，碰不到老形状 —— 这里另起一个只有老形状那张表的库喂给迁移。
"""

from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.db import migrations


def test_老库补上这一列_老行留空_再跑一次不动(tmp_path, monkeypatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE provider_models (id VARCHAR(64) PRIMARY KEY, model_id VARCHAR(160), vision BOOLEAN)"))
        conn.execute(text("INSERT INTO provider_models VALUES ('m1', 'claude-sonnet-5-5', 1)"))
    monkeypatch.setattr(migrations, "engine", engine)

    for _ in range(2):
        migrations._migrate_provider_models_choose_a_prompt_cache()

    assert "prompt_cache" in {column["name"] for column in inspect(engine).get_columns("provider_models")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT model_id, vision, prompt_cache FROM provider_models")).all() == [
            ("claude-sonnet-5-5", 1, None)
        ]


def test_表还没建就什么都不做(tmp_path, monkeypatch) -> None:
    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setattr(migrations, "engine", empty)
    migrations._migrate_provider_models_choose_a_prompt_cache()
    assert inspect(empty).get_table_names() == []
