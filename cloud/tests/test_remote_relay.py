"""设备互连(ADR 0115):主机登记与目录、控制通道、中转的配对与转发、关闭码、记账与额度。

用真的 WebSocket(TestClient 在同一个事件循环里跑 app):主机连控制通道 → 设备发起中转 → 主机按邀请接上 →
双向搬二进制帧。帧的内容在这里是任意字节 —— Cloud 本来就不解析它(真实场景里是 Noise 消息)。
"""

from __future__ import annotations

import base64
import os
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from conftest import PASSWORD, api, build_app, login, rows, signed_in

HOST_KEY = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()


def _token(client: TestClient, name: str) -> str:
    response = client.post(api("/device-tokens"), json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["secret"]


def _bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def pair(client):
    """同一个账号下两枚设备令牌:一台 Mac(主机)、一部 iPhone(设备)。"""
    signed_in(client)
    mac, phone = _token(client, "工作室的 Mac"), _token(client, "Alice 的 iPhone")
    client.cookies.clear()
    response = client.put(api("/remote/host"), json={
        "name": "工作室的 Mac", "public_key": HOST_KEY,
        "addresses": ["192.168.1.20:47615", "not an address", "192.168.1.20:47615", "100.101.2.3:47615", "10.0.0.1:99999"],
    }, headers=_bearer(mac))
    assert response.status_code == 200, response.text
    return mac, phone, response.json()["host"]["id"]


def test_同账号的设备看得到主机_看不到自己_看不到别人的(client, pair):
    mac, phone, host_id = pair
    listed = client.get(api("/remote/hosts"), headers=_bearer(phone)).json()["hosts"]
    assert [(h["id"], h["name"], h["public_key"], h["online"]) for h in listed] == [(host_id, "工作室的 Mac", HOST_KEY, False)]
    assert listed[0]["addresses"] == ["192.168.1.20:47615", "100.101.2.3:47615"], "局域网地址去重、丢掉形状不对的"
    assert client.get(api("/remote/hosts"), headers=_bearer(mac)).json()["hosts"] == [], "主机自己不出现在自己的列表里"

    signed_in(client, email="bob@example.com")
    stranger = _token(client, "Bob 的 iPhone")
    client.cookies.clear()
    assert client.get(api("/remote/hosts"), headers=_bearer(stranger)).json()["hosts"] == []


def test_吊销令牌会断开已经连着的控制通道(client, pair):
    """只删令牌行不够:已经握过手的控制连接会一直活到对端自己断开。"""
    mac, _phone, _host = pair
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        assert client.delete(api("/device-tokens/current"), headers=_bearer(mac)).status_code == 204
        with pytest.raises(WebSocketDisconnect):
            control.receive_json()


def test_只认设备令牌_公钥形状不对就拒(client, pair):
    mac, _phone, _host = pair
    assert client.get(api("/remote/hosts")).status_code == 401
    bad = client.put(api("/remote/host"), json={"name": "Mac", "public_key": "not-a-key", "addresses": []}, headers=_bearer(mac))
    assert bad.status_code == 400 and bad.json()["error"] == "remote_key_invalid"


def test_控制通道连着就在线_设备发起中转_双向转发_拒绝的关闭码传给设备(client, pair, db_path):
    mac, phone, host_id = pair
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        assert client.get(api("/remote/hosts"), headers=_bearer(phone)).json()["hosts"][0]["online"] is True
        with client.websocket_connect(api(f"/remote/relay/{host_id}"), headers=_bearer(phone)) as device:
            invite = control.receive_json()
            assert invite["type"] == "connect" and invite["device"]["name"] == "Alice 的 iPhone"
            with client.websocket_connect(api(f"/remote/relay/sessions/{invite['session']}"), headers=_bearer(mac)) as host:
                assert device.receive_json() == {"type": "ready"}
                device.send_bytes(b"noise message 1")
                assert host.receive_bytes() == b"noise message 1"
                host.send_bytes(b"noise message 2")
                assert device.receive_bytes() == b"noise message 2"
                host.close(4403)  # 主机上点了「拒绝」
            with pytest.raises(WebSocketDisconnect) as closed:
                device.receive_bytes()
            assert closed.value.code == 4403
    assert rows(db_path, "SELECT bytes FROM cloud_relay_usage") == [(len(b"noise message 1") + len(b"noise message 2"),)]
    assert rows(db_path, "SELECT last_seen_at IS NOT NULL FROM cloud_remote_hosts") == [(1,)]


def test_主机不在线_中转直接以_4404_关闭(client, pair):
    _mac, phone, host_id = pair
    with client.websocket_connect(api(f"/remote/relay/{host_id}"), headers=_bearer(phone)) as device:
        with pytest.raises(WebSocketDisconnect) as closed:
            device.receive_json()
    assert closed.value.code == 4404


def test_会话号只能被受邀的那台主机接上(client, pair):
    mac, phone, host_id = pair
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        with client.websocket_connect(api(f"/remote/relay/{host_id}"), headers=_bearer(phone)):
            session = control.receive_json()["session"]
            # 设备令牌不是主机 → 不能冒充主机接这条中转
            with pytest.raises(WebSocketDisconnect) as closed:
                with client.websocket_connect(api(f"/remote/relay/sessions/{session}"), headers=_bearer(phone)):
                    pass
            assert closed.value.code == 4404


def test_本月额度用完_中转以_4429_关闭(config, sender):
    app = build_app(replace(config, relay_monthly_bytes_free=10), sender)
    with TestClient(app) as client:
        signed_in(client)
        mac, phone = _token(client, "Mac"), _token(client, "iPhone")
        client.cookies.clear()
        host_id = client.put(api("/remote/host"), json={"name": "Mac", "public_key": HOST_KEY, "addresses": []},
                             headers=_bearer(mac)).json()["host"]["id"]
        with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
            with client.websocket_connect(api(f"/remote/relay/{host_id}"), headers=_bearer(phone)) as device:
                session = control.receive_json()["session"]
                with client.websocket_connect(api(f"/remote/relay/sessions/{session}"), headers=_bearer(mac)):
                    device.receive_json()
                    device.send_bytes(b"x" * 11)
                    with pytest.raises(WebSocketDisconnect) as closed:
                        device.receive_bytes()
                    assert closed.value.code == 4429
            # 下一条:本月已经用过头,连都不让连
            with pytest.raises(WebSocketDisconnect) as closed:
                with client.websocket_connect(api(f"/remote/relay/{host_id}"), headers=_bearer(phone)):
                    pass
            assert closed.value.code == 4429


def test_吊销主机的设备令牌_主机跟着从账号下消失(client, pair, db_path):
    mac, phone, _host = pair
    assert client.delete(api("/device-tokens/current"), headers=_bearer(mac)).status_code == 204
    assert client.get(api("/remote/hosts"), headers=_bearer(phone)).json()["hosts"] == []
    assert rows(db_path, "SELECT COUNT(*) FROM cloud_remote_hosts") == [(0,)]


def test_改密码会断开已经连着的控制通道(client, pair):
    """删令牌行不等于断线:已经握过手的连接要当场关掉。"""
    mac, _phone, _host = pair
    login(client)  # pair 建完主机后清掉了 cookie;改密码要浏览器会话
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        response = client.post(
            api("/me/password"),
            json={"current_password": PASSWORD, "new_password": "New-Password-1"},
        )
        assert response.status_code == 200, response.text
        with pytest.raises(WebSocketDisconnect):
            control.receive_json()
