"""打洞直连(ADR 0115 第 5 步)在 Cloud 这一侧:STUN 应答、`GET /remote/traversal`、`POST /remote/punch/{host}` 的地址交换。

Cloud 只递两张写着地址的纸条:设备的候选经控制通道交给主机,主机交回自己的,原样带回给设备。打洞本身和之后的 QUIC
不经过 Cloud(在主机的 `backend/tests/test_remote_access.py` 里测)。
"""

from __future__ import annotations

import base64
import ipaddress
import os
import socket
import struct
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from cloud.remote import hub, stun
from conftest import api, build_app, signed_in

HOST_KEY = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode()


def _bearer(secret: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {secret}"}


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _request() -> tuple[bytes, bytes]:
    transaction = os.urandom(12)
    return transaction, struct.pack("!HHI12s", 0x0001, 0, stun.MAGIC_COOKIE, transaction)


def _mapped(reply: bytes) -> str:
    """读回复里的 XOR-MAPPED-ADDRESS(测试自己解一遍,不借被测的代码)。"""
    kind, length, cookie, _transaction = struct.unpack_from("!HHI12s", reply)
    assert (kind, cookie, length) == (0x0101, stun.MAGIC_COOKIE, 12)
    attribute, size, _zero, family, port, raw = struct.unpack_from("!HHBBH4s", reply, 20)
    assert (attribute, size, family) == (0x0020, 8, 1)
    ip = ipaddress.IPv4Address(int.from_bytes(raw, "big") ^ stun.MAGIC_COOKIE)
    return f"{ip}:{port ^ (stun.MAGIC_COOKIE >> 16)}"


def test_STUN_回复问的人它从外面看到的地址__别的报文不理():
    transaction, request = _request()
    reply = stun.binding_response(request, ("203.0.113.7", 51820))
    assert reply is not None and reply[8:20] == transaction, "事务号原样带回,问的人靠它认出这一次"
    assert _mapped(reply) == "203.0.113.7:51820"
    assert stun.binding_response(b"\x00\x00mosael-punch", ("203.0.113.7", 1)) is None, "打洞包不是 STUN"
    assert stun.binding_response(request[:4] + b"\x00" * 16, ("203.0.113.7", 1)) is None, "没有魔数的不理"
    assert stun.binding_response(request, ("2001:db8::1", 1)) is None, "只答 IPv4"


@pytest.fixture
def punching(config, sender):
    """开着 STUN 的 Cloud(lifespan 真的去占一个 UDP 口),同账号一台主机、一部手机。"""
    port = _free_udp_port()
    app = build_app(replace(config, stun_port=port, public_url="http://127.0.0.1:3000"), sender)
    with TestClient(app) as client:
        signed_in(client)
        secrets = [client.post(api("/device-tokens"), json={"name": name}).json()["secret"] for name in ("Mac", "iPhone")]
        client.cookies.clear()
        mac, phone = secrets
        host_id = client.put(api("/remote/host"), json={"name": "Mac", "public_key": HOST_KEY, "addresses": []},
                             headers=_bearer(mac)).json()["host"]["id"]
        yield client, port, mac, phone, host_id


def test_traversal_告诉设备去哪儿问_STUN__那个口真的在答(punching):
    client, port, _mac, phone, _host = punching
    assert client.get(api("/remote/traversal"), headers=_bearer(phone)).json() == {"stun": f"127.0.0.1:{port}"}
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.settimeout(3)
        probe.bind(("127.0.0.1", 0))
        _transaction, request = _request()
        probe.sendto(request, ("127.0.0.1", port))
        reply, _ = probe.recvfrom(1024)
        assert _mapped(reply) == "127.0.0.1:%d" % probe.getsockname()[1]


def test_打洞__设备的候选递给主机__主机的候选带回给设备(punching):
    client, _port, mac, phone, host_id = punching
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        with ThreadPoolExecutor(1) as pool:
            asked = pool.submit(client.post, api(f"/remote/punch/{host_id}"), headers=_bearer(phone),
                                json={"candidates": ["198.51.100.4:60228", "not an address", "[2409:8a28::7]:60228",
                                                      "2409:8a28::7:60228", "192.168.1.9:60228"]})
            offer = control.receive_json()
            assert offer["type"] == "punch" and offer["device"]["name"] == "iPhone"
            assert offer["candidates"] == ["198.51.100.4:60228", "[2409:8a28::7]:60228", "192.168.1.9:60228"], \
                "形状不对的候选丢掉;IPv6 带方括号的留下,不带的分不清端口,丢掉"
            control.send_json({"type": "punch", "session": offer["session"], "candidates": ["203.0.113.7:47615", "[2409:8a28::1]:47615", "bad"]})
            answer = asked.result(10)
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"candidates": ["203.0.113.7:47615", "[2409:8a28::1]:47615"]}


def test_打洞__主机不在线_404__没按时答_504(punching, monkeypatch):
    client, _port, mac, phone, host_id = punching
    offline = client.post(api(f"/remote/punch/{host_id}"), headers=_bearer(phone), json={"candidates": []})
    assert offline.status_code == 404 and offline.json()["error"] == "remote_host_not_found"

    monkeypatch.setattr(hub, "PUNCH_ANSWER_TIMEOUT_SECONDS", 0.2)
    with client.websocket_connect(api("/remote/host/control"), headers=_bearer(mac)) as control:
        silent = client.post(api(f"/remote/punch/{host_id}"), headers=_bearer(phone), json={"candidates": []})
        assert control.receive_json()["type"] == "punch", "主机收到了,只是没答"
    assert silent.status_code == 504 and silent.json()["error"] == "remote_punch_timeout"


def test_没开打洞的_Cloud__traversal_是_null__punch_回_409(client):
    signed_in(client)
    phone = client.post(api("/device-tokens"), json={"name": "iPhone"}).json()["secret"]
    client.cookies.clear()
    assert client.get(api("/remote/traversal"), headers=_bearer(phone)).json() == {"stun": None}
    refused = client.post(api("/remote/punch/whatever"), headers=_bearer(phone), json={"candidates": []})
    assert refused.status_code == 409 and refused.json()["error"] == "remote_punch_off"
