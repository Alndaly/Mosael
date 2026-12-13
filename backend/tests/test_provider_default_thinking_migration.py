"""ADR 0126 决定 1 的加列迁移:`provider_defaults.thinking_level`(子智能体那格的思考档)。

老库上补列、老行留空(= 关,子智能体此前写死的行为)、再跑一次什么都不做;表还没建就不动。
测试夹具是按现在的模型建的库,碰不到老形状 —— 这里另起一个只有老形状那张表的库喂给迁移。
"""

from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.db import migrations


def test_老库补上这一列_老行留空_再跑一次不动(tmp_path, monkeypatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE provider_defaults (capability VARCHAR(24), owner_user_id VARCHAR(64), provider_model_id VARCHAR(64), "
            "PRIMARY KEY (capability, owner_user_id))"
        ))
        conn.execute(text("INSERT INTO provider_defaults VALUES ('chat', 'u1', 'm1')"))
    monkeypatch.setattr(migrations, "engine", engine)

    for _ in range(2):
        migrations._migrate_provider_defaults_remember_a_thinking_level()

    assert "thinking_level" in {column["name"] for column in inspect(engine).get_columns("provider_defaults")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT capability, provider_model_id, thinking_level FROM provider_defaults")).all() == [
            ("chat", "m1", None)
        ]


def test_表还没建就什么都不做(tmp_path, monkeypatch) -> None:
    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setattr(migrations, "engine", empty)
    migrations._migrate_provider_defaults_remember_a_thinking_level()
    assert inspect(empty).get_table_names() == []
