"""智能体从提出到确认后执行的完整路径。测试发布只认领队列，不向外发送。"""
from __future__ import annotations

import pytest

from tests.util import fresh_client, insert_asset, worker_client


def _workspace(client, name="工作区"):
    return client.post("/api/workspaces", json={"name": name}).json()["id"]


def _call(client, name, **args):
    response = client.post(f"/api/agent/tools/{name}", json={"arguments": args})
    assert response.status_code == 200 and "result" in response.json(), response.text
    return response.json()["result"]


def _approve(client, opened):
    assert opened["status"] == "pending", opened
    result = client.post(f"/api/confirmations/{opened['confirmation_id']}/approve").json()
    assert result["status"] == "executed", result.get("error") or result
    return result["result"]


def _account(client, ws):
    return client.post("/api/publish/accounts", json={
        "workspace_id": ws, "platform": "xiaohongshu", "name": "示例", "config": {},
    }).json()["id"]


def test_publish_keeps_order_options_tags_and_waits_for_approval():
    client = fresh_client()
    ws = _workspace(client)
    account = _account(client, ws)
    images = [insert_asset(ws, kind="image", name=name, file_key=f"media/{name}.jpg") for name in ("one", "two")]
    opened = _call(client, "publish_asset", workspace_id=ws, account_id=account, asset_ids=images[::-1],
                   content_kind="image-text", title="图文", body="正文", tags=["旅行", "城市"],
                   options={"original": True, "visibility": "private"})
    assert "private" in opened["summary"] and "示例" in opened["summary"]
    assert client.get("/api/publish/tasks", params={"workspace_id": ws}).json() == []
    result = _approve(client, opened)
    task, = client.get("/api/publish/tasks", params={"workspace_id": ws}).json()
    assert task["id"] == result["task_id"]
    assert task["asset_ids"] == images[::-1]
    assert task["tags"] == ["旅行", "城市"]
    handed = worker_client().post("/api/publish/worker/claim", json={"worker": "mock", "exclude_accounts": []}).json()["task"]
    assert handed["options"] == {"original": True, "visibility": "private"}


@pytest.mark.parametrize("case", ["empty", "mixed", "wrong-workspace", "wrong-kind", "two-covers", "bad-option"])
def test_publish_rejects_invalid_input_without_partial_post(case):
    client = fresh_client()
    ws = _workspace(client)
    other = _workspace(client, "其他工作区")
    account = _account(client, ws)
    image = insert_asset(ws, kind="image", name="封面", file_key="media/cover.jpg")
    foreign = insert_asset(other, kind="image", name="外部", file_key="media/out.jpg")
    args = {
        "empty": {"asset_ids": [image, " "]},
        "mixed": {"asset_id": image, "asset_ids": [image]},
        "wrong-workspace": {"asset_ids": [image, foreign]},
        "wrong-kind": {"asset_ids": [image], "content_kind": "video"},
        "two-covers": {"asset_ids": [image, image], "content_kind": "article"},
        "bad-option": {"asset_ids": [image], "options": {"visibility": "unknown"}},
    }[case]
    args.setdefault("content_kind", "image-text")
    response = client.post("/api/agent/tools/publish_asset", json={"arguments": {
        "workspace_id": ws, "account_id": account, "title": "非法输入", **args,
    }}).json()
    assert "error" in response, response
    assert client.get("/api/publish/tasks", params={"workspace_id": ws}).json() == []
