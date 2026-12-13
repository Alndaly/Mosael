"""ADR 0125 的三条加列迁移:老库上补列、老数据不动、再跑一次什么都不做。

- `_migrate_auth_sessions_name_their_app`:`auth_sessions.app_id`(外部应用的凭据指回 `agent_apps`);
- `_migrate_tool_confirmations_record_the_approving_app`:`tool_confirmations.decided_via`(经哪个应用确认的);
- `_migrate_agent_sessions_remember_the_mode_before_planning`:`agent_sessions.plan_return_mode`(进「先计划」档之前那一档)。

测试夹具是按现在的模型建的库,碰不到老形状 —— 这里另起一个只有老形状两张表的库喂给迁移。
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, inspect, text

from app.db import migrations


@pytest.fixture
def old_database(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE agent_apps (id VARCHAR(64) PRIMARY KEY)"))
        conn.execute(text(
            "CREATE TABLE auth_sessions (token VARCHAR(64) PRIMARY KEY, user_id VARCHAR(64), kind VARCHAR(16), expires_at DATETIME)"
        ))
        conn.execute(text("INSERT INTO auth_sessions VALUES ('digest', 'u1', 'login', '2027-01-01 00:00:00')"))
        conn.execute(text("CREATE TABLE tool_confirmations (id VARCHAR(64) PRIMARY KEY, decision_mode VARCHAR(16))"))
        conn.execute(text("INSERT INTO tool_confirmations VALUES ('c1', 'manual')"))
        conn.execute(text("CREATE TABLE agent_sessions (id VARCHAR(64) PRIMARY KEY, permission_mode VARCHAR(16))"))
        conn.execute(text("INSERT INTO agent_sessions VALUES ('s1', 'auto')"))
    monkeypatch.setattr(migrations, "engine", engine)
    return engine


def _columns(engine, table: str) -> set[str]:
    return {column["name"] for column in inspect(engine).get_columns(table)}


def test_老库补上三列_老行留空_再跑一次不动(old_database) -> None:
    for _ in range(2):
        migrations._migrate_auth_sessions_name_their_app()
        migrations._migrate_tool_confirmations_record_the_approving_app()
        migrations._migrate_agent_sessions_remember_the_mode_before_planning()

    assert "app_id" in _columns(old_database, "auth_sessions")
    assert "decided_via" in _columns(old_database, "tool_confirmations")
    foreign = inspect(old_database).get_foreign_keys("auth_sessions")
    assert [(fk["constrained_columns"], fk["referred_table"]) for fk in foreign] == [(["app_id"], "agent_apps")]
    with old_database.connect() as conn:
        assert conn.execute(text("SELECT kind, app_id FROM auth_sessions")).all() == [("login", None)]
        assert conn.execute(text("SELECT decision_mode, decided_via FROM tool_confirmations")).all() == [("manual", None)]
        assert conn.execute(text("SELECT permission_mode, plan_return_mode FROM agent_sessions")).all() == [("auto", None)]


def test_表还没建就什么都不做(tmp_path, monkeypatch) -> None:
    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setattr(migrations, "engine", empty)
    migrations._migrate_auth_sessions_name_their_app()
    migrations._migrate_tool_confirmations_record_the_approving_app()
    migrations._migrate_agent_sessions_remember_the_mode_before_planning()
    assert inspect(empty).get_table_names() == []
