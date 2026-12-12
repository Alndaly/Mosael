"""插件带技能(ADR 0040 §9):插件包里的 `skills/<名字>/SKILL.md` 装包时校验,装上后以插件为来源列出,每个工作区自己开。"""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from sqlalchemy import select

from app.core.config import settings
from app.core.db import SessionLocal
from app.db.models import AgentSkill, PluginInstance, User
from app.domain.agent.skills import catalog, runtime, store, use_cases
from app.domain.plugins import packages
from app.domain.plugins import registry as market
from app.domain.plugins.errors import PluginDomainError
from tests.util import fresh_client

MANIFEST = {
    "id": "dev.test.skilled",
    "name": {"zh": "带技能的插件", "en": "Skilled plugin"},
    "version": "1.0.0",
    "manifest_version": 7,
    "runtime": {"kind": "process", "entry": "main.py"},
    "tools": {"expose": "all", "declare": [{"name": "upscale", "description": "放大一张图", "effects": "paid"}]},
}

SKILL = (
    "---\nname: batch-upscale\ndescription: 用这个插件批量放大素材:先列出要处理的、分批跑、跑完核对尺寸。\n"
    "metadata:\n  mosael-title: 批量放大\n---\n\n1. 先用 list_assets 找出要处理的素材\n2. 每批不超过 10 张\n"
)


def _zip(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, body in files.items():
            archive.writestr(f"skilled-main/{name}", body)
    return buffer.getvalue()


def _connected(package_id: str, *, enabled: bool) -> None:
    """落一条连接。测试只关心启用状态:`instances.add` 还要建授权记录、通知替宿主做事的那一侧,这里用不上。"""
    with SessionLocal() as db:
        db.add(PluginInstance(package_id=package_id, name="一次接入", enabled=enabled))
        db.commit()


def test_装上带技能的插件_技能以插件为来源列出_默认关_开了才进目录() -> None:
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    market.install_archive(_zip({
        "mosael.plugin.json": json.dumps(MANIFEST, ensure_ascii=False), "main.py": "print('{}')",
        "skills/batch-upscale/SKILL.md": SKILL, "skills/batch-upscale/references/批次.md": "每批 10 张",
    }), settings.plugins_dir, overwrite=True)
    with SessionLocal() as db:
        packages.scan(db, settings.plugins_dir)
        db.commit()
        skill = catalog.find(db, ws, "dev.test.skilled:batch-upscale")
        assert skill is not None and skill.source == catalog.PLUGIN and not skill.enabled and not skill.editable
        assert skill.title == "批量放大" and catalog.source_label(skill) == "插件「带技能的插件」"
        assert "dev.test.skilled:batch-upscale" not in runtime.skills_prompt(db, ws)
        store.set_enabled(db, ws, skill, True, user_id=None)
        db.commit()
        assert "- dev.test.skilled:batch-upscale(批量放大):" in runtime.skills_prompt(db, ws)
        read = runtime.read_skill_file(db, ws, "dev.test.skilled:batch-upscale", "references/批次.md")
        assert read["content"] == "每批 10 张"
    listed = {one["ref"]: one for one in client.get(f"/api/workspaces/{ws}/skills").json()}
    assert listed["dev.test.skilled:batch-upscale"]["source"] == "plugin"


def test_插件技能挂在启用中的连接上_连接全停用就不列_没配过的照列() -> None:
    """包没有「启用」状态,启用的是实例(ADR 0040 §9):停用了这个插件的连接,它的技能就不该再教模型怎么用那个连接。
    但「从没配过连接」不是「用户关掉了」—— 装插件时顺手建的默认连接本来就是停用的,按「没实例」照列,
    随版发的插件技能(ADR 0042 §8 默认开)才不会在一次升级后整批消失。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    market.install_archive(_zip({
        "mosael.plugin.json": json.dumps(MANIFEST, ensure_ascii=False), "main.py": "print('{}')",
        "skills/batch-upscale/SKILL.md": SKILL,
    }), settings.plugins_dir, overwrite=True)
    with SessionLocal() as db:
        packages.scan(db, settings.plugins_dir)
        db.commit()
        store.set_enabled(db, ws, catalog.find(db, ws, "dev.test.skilled:batch-upscale"), True, user_id=None)
        db.commit()
        assert "- dev.test.skilled:batch-upscale(" in runtime.skills_prompt(db, ws), "一个连接都没有:照列"

    _connected("dev.test.skilled", enabled=False)
    with SessionLocal() as db:
        assert catalog.find(db, ws, "dev.test.skilled:batch-upscale") is None, "连接停用了:技能不再出现"
        assert "batch-upscale" not in runtime.skills_prompt(db, ws)

    _connected("dev.test.skilled", enabled=True)
    with SessionLocal() as db:
        assert "- dev.test.skilled:batch-upscale(" in runtime.skills_prompt(db, ws), "多实例里有一个启用就够"
        # 停用那一段不该顺手删掉用户在它身上做过的选择:索引行还在,开关还是开着的。
        row = db.scalar(
            select(AgentSkill).where(
                AgentSkill.workspace_id == ws,
                AgentSkill.package_id == "dev.test.skilled",
                AgentSkill.name == "batch-upscale",
            )
        )
        assert row is not None and row.enabled is True


def test_停用连接只是看不到_不删技能索引行() -> None:
    """「列不出来」与「不存在」是两件事:连接全停用时设置页列不出这条技能,设置页那次列举会清掉
    已经没了的索引行 —— 但它还在盘上。清掉的话,连接重新启用之后市场装的技能回到默认关,
    用户按过的开关被一次停用悄悄吃掉。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    market.install_archive(_zip({
        "mosael.plugin.json": json.dumps(MANIFEST, ensure_ascii=False), "main.py": "print('{}')",
        "skills/batch-upscale/SKILL.md": SKILL,
    }), settings.plugins_dir, overwrite=True)
    with SessionLocal() as db:
        packages.scan(db, settings.plugins_dir)
        db.commit()
        store.set_enabled(db, ws, catalog.find(db, ws, "dev.test.skilled:batch-upscale"), True, user_id=None)
        db.commit()

    _connected("dev.test.skilled", enabled=False)
    # 设置页的那次列举 = 列表 + forget_stale。
    with SessionLocal() as db:
        use_cases.list_skills(db, db.scalars(select(User)).first(), ws)
    with SessionLocal() as db:
        assert catalog.find(db, ws, "dev.test.skilled:batch-upscale") is None
        row = db.scalar(
            select(AgentSkill).where(
                AgentSkill.workspace_id == ws,
                AgentSkill.package_id == "dev.test.skilled",
                AgentSkill.name == "batch-upscale",
            )
        )
        assert row is not None and row.enabled is True, "连接停用不是「技能没了」"

    _connected("dev.test.skilled", enabled=True)
    with SessionLocal() as db:
        found = catalog.find(db, ws, "dev.test.skilled:batch-upscale")
        assert found is not None and found.enabled is True, "重新启用后,用户开过的还开着"


@pytest.mark.parametrize(
    "files",
    [
        {"skills/wrong-folder/SKILL.md": SKILL},
        {"skills/batch-upscale/SKILL.md": "没有头"},
        {"skills/notes.md": "散落的文件"},
    ],
)
def test_技能不合格的插件包装不上(files: dict[str, str], tmp_path) -> None:
    data = _zip({"mosael.plugin.json": json.dumps(MANIFEST, ensure_ascii=False), "main.py": "x", **files})
    with pytest.raises(PluginDomainError) as caught:
        market.install_archive(data, tmp_path)
    assert caught.value.key == "pluginErr_skillsInvalid"
    assert not (tmp_path / "dev.test.skilled").exists(), "不合格的包不在磁盘上留下任何东西"


def test_随_Mosael_发的插件带的技能默认开_像内置的一样_能关() -> None:
    """ComfyUI 插件随应用发(plugins/bundled),它带的「ComfyUI 工作流」(ADR 0042 §8)是这一版应用的一部分:每个工作区默认开,
    工作台的「助手」一打开就照它做;市场里装的插件带的照旧默认关(上一条)。关了就不进目录。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    with SessionLocal() as db:
        packages.scan(db, settings.plugins_dir)
        db.commit()
        skill = catalog.find(db, ws, "dev.mosael.comfyui:comfyui-workflows")
        assert skill is not None and skill.source == catalog.PLUGIN and skill.usable and skill.enabled, skill and skill.problem
        assert skill.title == "ComfyUI 工作流"
        assert "- dev.mosael.comfyui:comfyui-workflows(ComfyUI 工作流):" in runtime.skills_prompt(db, ws)
        body = runtime.use_skill(db, ws, "dev.mosael.comfyui:comfyui-workflows")["instructions"]
        assert "comfy_check" in body and "comfy_canvas_edit" in body and "点「应用」" in body, "改画布要用户点「应用」(ADR 0042 第二步)"
        for name in (
            "comfy_model_search", "comfy_model_resolve", "comfy_model_download",
            "comfy_node_pack_install", "comfy_canvas_run",
        ):
            assert name in body, f"第三步的工具 {name} 要写进技能(ADR 0042 §4)"
        assert "get_job" in body and "model_download" in body and "node_install" in body, "下载 / 安装是后台任务,要轮询任务号"
        assert "filename" in body and "folder" in body and "sha256" in body, "搜模型、下模型的入参要写全"
        assert "pack_id" in body and "注册表" in body and "Flagged" in body, "装节点包只装注册表里正常的版本(§7)"
        assert "重启" in body, "装完节点包要重启那台 ComfyUI"
        assert "存过" in body, "跑画布上这张要先存过一次"
        assert "不会悄悄重试" in body or "不悄悄重试" in body, "下载、安装、运行不许悄悄重试"
        assert "还不能下载模型、装节点包、运行" not in body, "下载、装、试跑在第三步已经做了,技能不许再说没有"
        store.set_enabled(db, ws, skill, False, user_id=None)
        db.commit()
        assert "comfyui-workflows" not in runtime.skills_prompt(db, ws)
