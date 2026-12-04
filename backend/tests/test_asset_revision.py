"""素材库修订号:桌面端靠它发现另一台设备刚传了素材。"""

from __future__ import annotations

from tests.util import fresh_client


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "同步"}).json()["id"]


def test_上传素材会改变修订号() -> None:
    client = fresh_client()
    workspace = _workspace(client)
    before = client.get("/api/assets/revision", params={"workspace_id": workspace}).json()
    assert before["count"] == 0

    client.post(
        "/api/assets/import",
        data={"workspace_id": workspace},
        files={"file": ("hello.txt", b"hello", "text/plain")},
    ).raise_for_status()
    after = client.get("/api/assets/revision", params={"workspace_id": workspace}).json()
    assert after["count"] == 1
    assert after["latest"]
    assert after["latest"] != before["latest"]
