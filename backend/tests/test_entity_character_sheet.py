"""资产是一张设定卡(ADR 0058):分组、组里的名字、关键词、配色,以及生成时「这次用哪一套」。

判据是用户看得到的后果:设定卡上图落在哪一组、叫什么;点名「冬装」之后挂上去的是冬装那几张、描述里写着冬装;
没点名的服装和表情不挂、场景参考从不挂;老库升上来之后旧的参考图都还在、新列是空的。
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text

from app.core.db import SessionLocal, engine
from app.db.migrations import _migrate_entities_carry_a_character_sheet
from app.db.models import Entity, EntityReference, ProviderProfile
from app.domain import jobs as jobs_bus
from app.domain.entities.catalog import FOCUS_ROLES, ROLES_BY_KIND, SECTIONS_BY_KIND, VIEW_SLOTS
from app.domain.entities.mentions import attach_entities
from app.domain.generation_catalog.descriptors.image import OPENAI_IMAGE_CAPABILITIES
from app.domain.providers import models as provider_models
from tests.util import fresh_client, seed_assets


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "W"}).json()["id"]


def _create(client, workspace_id: str, **body) -> dict[str, Any]:
    res = client.post("/api/entities", json={"workspace_id": workspace_id, "kind": "character", "name": "林雾", **body})
    assert res.status_code == 200, res.text
    return res.json()


def test_每种资产的分组恰好把它的角度分完_不重不漏() -> None:
    for kind, roles in ROLES_BY_KIND.items():
        grouped = [role for _, section_roles in SECTIONS_BY_KIND[kind] for role in section_roles]
        assert sorted(grouped) == sorted(roles), kind
        assert len(grouped) == len(set(grouped)), kind
        views = dict(SECTIONS_BY_KIND[kind])["views"]
        assert set(VIEW_SLOTS[kind]) <= set(views), "固定格子都是多角度里的角度"
        assert set(FOCUS_ROLES[kind]) <= set(roles)


def test_词表带着分组_名字按请求方的语言() -> None:
    client = fresh_client()
    catalog = client.get("/api/entities/catalog").json()
    character = catalog["sections_by_kind"]["character"]
    assert [one["section"] for one in character] == ["views", "expressions", "outfits", "details", "scenes"]
    assert character[0]["label"] == "多角度" and character[0]["roles"][0] == "front"
    assert [one["section"] for one in catalog["sections_by_kind"]["location"]] == ["views", "moods", "details"]
    assert [one["section"] for one in catalog["sections_by_kind"]["pose"]] == ["views", "details"]
    assert catalog["view_slots"]["character"] == ["front", "three_quarter", "side", "back"]
    assert catalog["focus_roles"] == {
        "character": ["outfit", "expression"], "location": ["mood"], "prop": [], "pose": [], "costume": [],
    }
    assert catalog["never_attached"] == ["scene"]
    english = client.get("/api/entities/catalog", headers={"Accept-Language": "en-US"}).json()
    assert english["sections_by_kind"]["character"][2]["label"] == "Outfits"


def test_关键词和配色_归一_写错当场拒() -> None:
    client = fresh_client()
    ws = _workspace(client)
    made = _create(
        client, ws,
        keywords=[" 银发 ", "冷静", "银发", ""],
        palette=[{"hex": "#D9DDE3", "name": " 银白 "}, {"hex": "#2f4b8f"}, {"hex": "#d9dde3", "name": "重复"}],
    )
    assert made["keywords"] == ["银发", "冷静"]
    assert made["palette"] == [{"hex": "#d9dde3", "name": "银白"}, {"hex": "#2f4b8f", "name": ""}]

    eid = made["id"]
    patched = client.patch(f"/api/entities/{eid}", json={"keywords": ["机械义肢"]}).json()
    assert patched["keywords"] == ["机械义肢"] and patched["palette"] == made["palette"], "没写的不动"
    assert client.patch(f"/api/entities/{eid}", json={"palette": [{"hex": "red"}]}).status_code == 422
    too_many = client.patch(f"/api/entities/{eid}", json={"keywords": [f"词{i}" for i in range(25)]})
    assert too_many.status_code == 422 and "24" in too_many.json()["detail"]
    assert client.patch(f"/api/entities/{eid}", json={"palette": []}).json()["palette"] == []


def test_图落在哪一组由角度推出来_组里的名字能改_换角度就是换组() -> None:
    client = fresh_client()
    ws = _workspace(client)
    seed_assets(ws, {"front": "image", "smile": "image", "winter": "image", "street": "image"})
    eid = _create(client, ws)["id"]
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "front"})
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "smile", "role": "expression", "label": " 微笑 "})
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "winter", "role": "outfit", "label": "冬装"})
    got = client.post(f"/api/entities/{eid}/references", json={"asset_id": "street", "role": "scene"}).json()
    rows = {ref["asset_id"]: (ref["section"], ref["role"], ref["label"]) for ref in got["references"]}
    assert rows == {
        "front": ("views", "front", ""),
        "smile": ("expressions", "expression", "微笑"),
        "winter": ("outfits", "outfit", "冬装"),
        "street": ("scenes", "scene", ""),
    }

    renamed = client.patch(f"/api/entities/{eid}/references/smile", json={"label": "大笑"}).json()
    assert {r["asset_id"]: r["label"] for r in renamed["references"]}["smile"] == "大笑"
    moved = client.patch(f"/api/entities/{eid}/references/street", json={"role": "detail"}).json()
    street = next(r for r in moved["references"] if r["asset_id"] == "street")
    assert (street["section"], street["role"]) == ("details", "detail")
    too_long = client.patch(f"/api/entities/{eid}/references/smile", json={"label": "长" * 41})
    assert too_long.status_code == 422
    # 场景没有服装这一组。
    place = client.post("/api/entities", json={"workspace_id": ws, "kind": "location", "name": "天台"}).json()["id"]
    assert client.post(f"/api/entities/{place}/references", json={"asset_id": "winter", "role": "outfit"}).status_code == 422


def test_变体画了一张带名字的表情_母体同组别的名字照样继承() -> None:
    ws = _sheet_workspace()
    parent = _entity(ws, [("front", "front", ""), ("smile", "expression", "微笑")])
    with SessionLocal() as db:
        variant = Entity(workspace_id=ws, kind="character", parent_id=parent, name="少年", prompt="",
                         attributes={}, tags=[], keywords=[], palette=[], lost_references=[])
        db.add(variant)
        db.flush()
        db.add(EntityReference(entity_id=variant.id, asset_id="angry", role="expression", label="生气", position=1))
        db.commit()
        variant_id = variant.id
    expansion = _expand(ws, [variant_id], {variant_id: {"expression": "微笑"}})
    assert _attached(expansion) == ["smile", "front"], "按角色 + 名字合并:变体的「生气」不挤掉母体的「微笑」"


def _entity(ws: str, refs: list[tuple[str, str, str]], *, keywords=(), palette=(), kind="character") -> str:
    with SessionLocal() as db:
        entity = Entity(workspace_id=ws, kind=kind, name="林雾", prompt="银发少女", attributes={}, tags=[],
                        keywords=list(keywords), palette=list(palette), lost_references=[])
        db.add(entity)
        db.flush()
        for position, (asset_id, role, label) in enumerate(refs, start=1):
            db.add(EntityReference(entity_id=entity.id, asset_id=asset_id, role=role, label=label, position=position))
        db.commit()
        return entity.id


def _expand(ws: str, ids: list[str], focus: dict | None = None):
    with SessionLocal() as db:
        return attach_entities(db, ws, ids, source_assets=[], parameters={}, kind="image",
                               capabilities=OPENAI_IMAGE_CAPABILITIES, focus=focus)


def _attached(expansion) -> list[str]:
    return [entry["asset_id"] for entry in expansion.source_assets if entry["role"] == "reference_image"]


def _sheet_workspace() -> str:
    client = fresh_client()
    ws = _workspace(client)
    seed_assets(ws, {name: "image" for name in (
        "smile", "angry", "daily", "winter-front", "winter-back", "front", "three", "pin", "street",
    )})
    return ws


def test_没点名时_只挂多角度和细节_服装表情不挂_场景参考从不挂() -> None:
    ws = _sheet_workspace()
    eid = _entity(ws, [
        ("smile", "expression", "微笑"), ("daily", "outfit", "日常"), ("street", "scene", ""),
        ("pin", "detail", "发卡"), ("three", "three_quarter", ""), ("front", "front", ""),
    ], keywords=["冷静", "机械义肢"], palette=[{"hex": "#d9dde3", "name": "银白"}, {"hex": "#2f4b8f", "name": ""}])
    expansion = _expand(ws, [eid])
    assert _attached(expansion) == ["front", "three", "pin"], "正面 > 斜侧 > 细节"
    assert expansion.receipt[0]["dropped"] == [], "没点名的那几套不是「没挂上」,本来就不在候选里"
    assert expansion.note == "林雾: 银发少女；关键词: 冷静、机械义肢；配色: 银白 #d9dde3, #2f4b8f"


def test_点名一套服装和一个表情_那几张先挂_描述里写着() -> None:
    ws = _sheet_workspace()
    eid = _entity(ws, [
        ("front", "front", ""), ("winter-front", "outfit", "冬装"), ("daily", "outfit", "日常"),
        ("angry", "expression", "生气"), ("smile", "expression", "微笑"), ("winter-back", "outfit", "冬装"),
    ])
    expansion = _expand(ws, [eid], {eid: {"outfit": "冬装", "expression": "生气", "scene": "不算数"}})
    assert _attached(expansion) == ["winter-front", "winter-back", "angry", "front"]
    assert expansion.note == "林雾: 银发少女；造型: 冬装；表情: 生气"
    assert expansion.receipt[0]["focus"] == {"outfit": "冬装", "expression": "生气"}, "点名不了的用途静静丢掉"


def test_点名的那一套不在了_照实记一笔_其余照挂() -> None:
    ws = _sheet_workspace()
    eid = _entity(ws, [("front", "front", "")])
    expansion = _expand(ws, [eid], {eid: {"outfit": "礼服"}})
    assert _attached(expansion) == ["front"]
    assert expansion.receipt[0]["notes"] == ["focus_missing"]


def test_生成接口带着焦点走到回执(monkeypatch: pytest.MonkeyPatch) -> None:
    """AI 工作台那条路:`entity_focus` 跟着 `entity_ids` 一起发,挂上的是冬装那张、描述里写着、回执里记着。"""
    # 只关心「建成什么样」,不真跑(同 test_entity_generation_paths)。
    monkeypatch.setattr(jobs_bus, "_EXECUTION_MODES", {**jobs_bus._EXECUTION_MODES, "ai_generation": "external"})
    client = fresh_client()
    ws = _workspace(client)
    seed_assets(ws, {"front": "image", "winter": "image"})
    eid = _create(client, ws, prompt="银发少女")["id"]
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "front"})
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "winter", "role": "outfit", "label": "冬装"})
    profile = client.post(
        "/api/settings/providers",
        json={"vendor": "bytedance", "name": "火山", "api_key": "sk-test", "base_url": "http://127.0.0.1:1"},
    ).json()["id"]
    client.put(f"/api/settings/providers/{profile}/credential", json={"api_key": "sk-test"})
    with SessionLocal() as db:
        provider_models.upsert(db, db.get(ProviderProfile, profile), "doubao-seedance-2-0-260128",
                               source="manual", capability_ids=["video"])
        db.commit()

    res = client.post("/api/generation/jobs", json={
        "workspace_id": ws, "provider_profile_id": profile, "provider": "bytedance",
        "model": "doubao-seedance-2-0-260128", "kind": "video", "prompt": "站在雪地里",
        "entity_ids": [eid], "entity_focus": {eid: {"outfit": "冬装"}},
    })
    assert res.status_code == 200, res.text
    request = res.json()["generation"]["request"]
    assert request["entities"][0]["focus"] == {"outfit": "冬装"}
    assert request["entities"][0]["attached"] == ["winter", "front"]
    assert request["prompt_notes"] == ["林雾: 银发少女；造型: 冬装"]


def test_迁移_老库补上设定卡三列_老参考图都还在_再跑一次什么都不做() -> None:
    client = fresh_client()
    ws = _workspace(client)
    seed_assets(ws, {"face": "image", "grin": "image"})
    eid = _create(client, ws)["id"]
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "face"})
    client.post(f"/api/entities/{eid}/references", json={"asset_id": "grin", "role": "expression"})

    #: 老库的样子:没有这三列。
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE entities DROP COLUMN keywords"))
        conn.execute(text("ALTER TABLE entities DROP COLUMN palette"))
        conn.execute(text("ALTER TABLE entity_references DROP COLUMN label"))

    _migrate_entities_carry_a_character_sheet()
    _migrate_entities_carry_a_character_sheet()

    got = client.get(f"/api/entities/{eid}").json()
    assert got["keywords"] == [] and got["palette"] == []
    assert [(r["asset_id"], r["section"], r["label"]) for r in got["references"]] == [
        ("face", "views", ""), ("grin", "expressions", ""),
    ], "老的表情图落进「表情」组,名字空着等用户补"
