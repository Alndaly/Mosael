"""远程通道不能做「在这台机器上放代码 / 扩大权限」的那几类事。

ADR 0115:手机连上后和这个人坐在电脑前一样 —— 唯独部署级写操作只认本机登录态。这里用一条
真的 `kind="remote"` 会话来钉:普通工作区照常可用,部署管理、本机服务、插件包安装一律 403。
"""
from __future__ import annotations

from app.core.db import SessionLocal
from app.core.security import mint_remote_session
from tests.util import fresh_client, user_id


def test_a_remote_session_cannot_change_the_deployment() -> None:
    client = fresh_client()
    with SessionLocal() as db:
        token = mint_remote_session(db, user_id())
    client.headers["Authorization"] = f"Bearer {token}"

    # 普通内容操作仍然同权。
    assert client.get("/api/workspaces").status_code == 200

    # 部署管理、本机服务、插件包安装/扫描:只认坐在电脑前的登录态。
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/plugins/instances/whatever/local-service").status_code == 403
    assert client.post("/api/plugins/scan").status_code == 403
    assert client.post("/api/plugins/install", json={"url": "https://example.com/x.zip"}).status_code == 403
