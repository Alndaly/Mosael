"""ADR 0126 决定 5 的加列迁移:`deployment_config.coding_sandbox_images`(编码沙箱用的镜像里改过的那几项)。

老库上补列、老行是空字典(= 都用缺省)、原有的设置不动、再跑一次什么都不做;表还没建就不动。
测试夹具是按现在的模型建的库,碰不到老形状 —— 这里另起一个只有老形状那张表的库喂给迁移。
"""

from __future__ import annotations

from sqlalchemy import create_engine, inspect, text

from app.db import migrations


def test_老库补上这一列_老行是空的_原有设置不动_再跑一次不动(tmp_path, monkeypatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE deployment_config (id VARCHAR(64) PRIMARY KEY, open_registration BOOLEAN, "
                          "shared_host_folders JSON)"))
        conn.execute(text("""INSERT INTO deployment_config VALUES ('default', 0, '["/srv/shared"]')"""))
    monkeypatch.setattr(migrations, "engine", engine)

    for _ in range(2):
        migrations._migrate_deployment_config_chooses_coding_sandbox_images()

    assert "coding_sandbox_images" in {column["name"] for column in inspect(engine).get_columns("deployment_config")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT open_registration, shared_host_folders, coding_sandbox_images "
                                 "FROM deployment_config")).all() == [(0, '["/srv/shared"]', "{}")]


def test_表还没建就什么都不做(tmp_path, monkeypatch) -> None:
    empty = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    monkeypatch.setattr(migrations, "engine", empty)
    migrations._migrate_deployment_config_chooses_coding_sandbox_images()
    assert inspect(empty).get_table_names() == []
