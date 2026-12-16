"""智能体删资产库条目与 3D 场景:卡片说清后果，拒绝不完整或不安全的删除。

维护者反馈:智能体说「工作区里没有可删除资产库条目(entity)或 3D 场景的能力」。
这里补上 delete_entities / delete_scenes，并沿用素材/项目删除的 destroy 确认卡。
"""

from __future__ import annotations

from tests.util import fresh_client


def _workspace(client):
    return client.post("/api/workspaces", json={"name": "W"}).json()["id"]


def test_删资产库条目_有变体时先拒_带变体一次删掉() -> None:
    client = fresh_client()
    ws = _workspace(client)
    parent = client.post("/api/entities", json={"workspace_id": ws, "kind": "character", "name": "张三"}).json()
    variant = client.post(f"/api/entities/{parent['id']}/variants", json={"name": "冬装"}).json()

    refused = client.post(
        "/api/confirmations",
        json={"workspace_id": ws, "tool": "delete_entities", "payload": {"entity_ids": [parent["id"]]}},
    )
    assert refused.status_code == 422
    assert "1 个变体" in refused.text

    card = client.post(
        "/api/confirmations",
        json={
            "workspace_id": ws,
            "tool": "delete_entities",
            "payload": {"entity_ids": [parent["id"]], "with_variants": True},
        },
    ).json()
    assert card["permission"] == "destroy"
    assert "张三" in card["summary"]
    assert "1 个变体" in card["summary"]
    approved = client.post(f"/api/confirmations/{card['id']}/approve").json()
    assert approved["status"] == "executed", approved.get("error")
    assert approved["result"]["deleted_variants"] == 1
    assert client.get(f"/api/entities/{parent['id']}").status_code == 404
    assert client.get(f"/api/entities/{variant['id']}").status_code == 404


def test_删资产库条目_被画板或工作流引用时开卡前就拒() -> None:
    client = fresh_client()
    ws = _workspace(client)
    entity = client.post("/api/entities", json={"workspace_id": ws, "kind": "character", "name": "被引用的张三"}).json()
    board = client.post("/api/boards", json={"workspace_id": ws, "name": "分镜板"}).json()
    saved = client.patch(
        f"/api/boards/{board['id']}",
        json={
            "workspace_id": ws,
            "base_revision": board.get("revision", 0),
            "canvas": {"items": [{"id": "i1", "kind": "entity", "entity_id": entity["id"], "x": 0, "y": 0}]},
        },
    )
    assert saved.status_code in (200, 201), saved.text
    refused = client.post(
        "/api/confirmations",
        json={"workspace_id": ws, "tool": "delete_entities", "payload": {"entity_ids": [entity["id"]]}},
    )
    assert refused.status_code == 422
    assert "分镜板" in refused.text
    assert client.get(f"/api/entities/{entity['id']}").status_code == 200


def test_删3D场景_开卡批准后消失_被画板引用时不开口() -> None:
    client = fresh_client()
    ws = _workspace(client)
    scene = client.post("/api/scenes", json={"workspace_id": ws, "name": "老街夜景"}).json()
    card = client.post(
        "/api/confirmations",
        json={"workspace_id": ws, "tool": "delete_scenes", "payload": {"scene_ids": [scene["id"]]}},
    ).json()
    assert card["permission"] == "destroy"
    assert "老街夜景" in card["summary"]
    approved = client.post(f"/api/confirmations/{card['id']}/approve").json()
    assert approved["status"] == "executed", approved.get("error")
    assert client.get(f"/api/scenes/{scene['id']}?workspace_id={ws}").status_code == 404

    used = client.post("/api/scenes", json={"workspace_id": ws, "name": "主场景"}).json()
    board = client.post("/api/boards", json={"workspace_id": ws, "name": "分镜板"}).json()
    saved = client.patch(
        f"/api/boards/{board['id']}",
        json={
            "workspace_id": ws,
            "base_revision": board.get("revision", 0),
            "canvas": {"items": [{"id": "i1", "kind": "scene", "scene_id": used["id"], "x": 0, "y": 0}]},
        },
    )
    assert saved.status_code in (200, 201), saved.text
    refused = client.post(
        "/api/confirmations",
        json={"workspace_id": ws, "tool": "delete_scenes", "payload": {"scene_ids": [used["id"]]}},
    )
    assert refused.status_code == 422
    assert "分镜板" in refused.text
    assert client.get(f"/api/scenes/{used['id']}?workspace_id={ws}").status_code == 200
