"""远程访问(ADR 0115)端到端:真的 WebSocket、真的 Noise 握手、真的分帧请求,交给本进程的 API。

两条路都走真的:
- **中转**:Cloud 在这里是一个按同一协议实现的最小假 Cloud(控制通道 + 中转对接)—— 真 Cloud 是另一个项目,它自己的
  `cloud/tests/test_remote_relay.py` 钉着目录、额度和关闭码;这里钉主机这一侧:没见过的设备要在桌面上点「允许」、
  拒绝 / 撤销立刻断开、通道里的请求以这个人的身份执行、远程会话动不了远程访问的设置;
- **局域网**:直接连主机的局域网口。钉的是「局域网里从不弹允许」:认得的公钥直接进,带着扫码口令的新设备进一次,其余 4403。

- **推送事件**:任务和确认卡的变化经控制连接报给 Cloud(假 Cloud 记下来),钉的是报什么、节流、文案只有种类和状态。
- **打洞**(第 5 步):控制通道上收到 `punch` 就问 STUN(假 STUN)、交回候选、朝手机的候选发打洞包;手机用真的 QUIC(aioquic
  客户端)连打洞口,里面是同一套 Noise 与分帧,放行规则和局域网口一样。真的 NAT 穿透在这里测不到(都在回环上)。

Bonjour 换成记录下来的假宣告(不往网里发组播)。
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import ssl
import struct
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
import websockets
from aioquic.asyncio.client import connect as quic_connect
from aioquic.quic.configuration import QuicConfiguration
from websockets.exceptions import ConnectionClosed, InvalidStatus

from app.core.config import settings
from app.core.db import SessionLocal
from app.core import stun
from app.core.noise import Initiator, KeyPair, pairing_code
from app.db.models import AgentMessage, AgentSession, AuthSession, Job, ToolConfirmation, User, now
from app.domain import cloud_binding
from app.domain.remote_access import host as remote_host
from app.domain.remote_access import pairing, seal
from app.domain.remote_access import runtime as runtime_module
from app.domain.remote_access.frames import MAX_PAYLOAD, Frame, FrameType, json_frame
from app.domain.remote_access import punch as punch_module
from app.domain.remote_access.punch import ALPN, PUNCH_PACKET, format_candidate, ipv6_source_toward, parse_candidate
from app.main import app
from tests.util import free_port, fresh_client, until

PREFIX = "/api/cloud/v1"


# ---------------------------------------------------------------- 假 Cloud:只有控制通道和中转对接

@dataclass
class FakeCloud:
    port: int
    control: websockets.ServerConnection | None = None
    host_joins: dict[str, asyncio.Future] = field(default_factory=dict)
    #: 主机经控制连接报上来的事件(推送用)。
    events: list[dict] = field(default_factory=list)

    async def handler(self, socket: websockets.ServerConnection) -> None:
        path = socket.request.path
        if path == f"{PREFIX}/remote/host/control":
            self.control = socket
            with contextlib.suppress(ConnectionClosed):
                async for message in socket:
                    self.events.append(json.loads(message))
        elif path.startswith(f"{PREFIX}/remote/relay/sessions/"):
            joined = self.host_joins.get(path.rsplit("/", 1)[-1])
            if joined is None:
                await socket.close(4404)
                return
            done = asyncio.get_running_loop().create_future()
            joined.set_result((socket, done))
            await done
        elif path == f"{PREFIX}/remote/relay/host":
            await self._relay(socket)

    async def _relay(self, device: websockets.ServerConnection) -> None:
        session = f"s{len(self.host_joins)}"
        self.host_joins[session] = asyncio.get_running_loop().create_future()
        await self.control.send(json.dumps({"type": "connect", "session": session, "device": {"name": "Alice 的 iPhone"}}))
        host_socket, done = await self.host_joins[session]
        await device.send(json.dumps({"type": "ready"}))

        async def forward(source, target) -> int:
            try:
                async for message in source:
                    await target.send(message)
            except ConnectionClosed:
                pass
            return source.close_code or 1000

        tasks = [asyncio.create_task(forward(device, host_socket)), asyncio.create_task(forward(host_socket, device))]
        finished, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        code = next(iter(finished)).result()
        for task in pending:
            task.cancel()
        for socket in (device, host_socket):
            await socket.close(code if 4000 <= code < 5000 else 1000)
        done.set_result(None)


@dataclass
class FakeAdvertiser:
    """记下最近一次宣告了什么,代替 Bonjour。"""

    published: tuple[list[str], list[str], int] | None = None
    closed: bool = False

    async def publish(self, public_keys: list[str], addresses: list[str], port: int) -> None:
        self.published = (public_keys, addresses, port)
        self.closed = False

    async def close(self) -> None:
        self.closed = True


class FakeStun(asyncio.DatagramProtocol):
    """假 STUN:回问的人它的来源地址(和 Cloud 的 `cloud/remote/stun.py` 同一种回复),并记下问过几次。"""

    def __init__(self) -> None:
        self.asked = 0

    def connection_made(self, transport) -> None:
        self.transport = transport

    def datagram_received(self, data: bytes, addr) -> None:
        self.asked += 1
        port = addr[1] ^ (stun.MAGIC_COOKIE >> 16)
        raw = (int(ipaddress.IPv4Address(addr[0])) ^ stun.MAGIC_COOKIE).to_bytes(4, "big")
        attribute = struct.pack("!HHBBH4s", 0x0020, 8, 0, 1, port, raw)
        self.transport.sendto(struct.pack("!HHI12s", 0x0101, len(attribute), stun.MAGIC_COOKIE, data[8:20]) + attribute, addr)


@dataclass
class World:
    loop: asyncio.AbstractEventLoop
    cloud: FakeCloud
    user_id: str
    lan_port: int
    advertiser: FakeAdvertiser
    punch_port: int
    stun: FakeStun

    def run(self, coroutine, timeout: float = 20):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)


@pytest.fixture
def world(monkeypatch) -> Iterator[tuple[World, object]]:
    client = fresh_client()
    monkeypatch.setattr(settings, "local_desktop", True)
    port = free_port()
    monkeypatch.setattr(settings, "cloud_url", f"http://127.0.0.1:{port}{PREFIX}")
    # 在 Cloud 上登记主机走 HTTP,由 Cloud 自己的测试钉着;这里只看通道。
    registered: list[list[str]] = []
    monkeypatch.setattr(runtime_module, "_register", lambda registration, addresses: registered.append(addresses) or True)
    lan_port = free_port()
    monkeypatch.setattr(settings, "remote_lan_port", lan_port)
    punch_port = free_port()
    monkeypatch.setattr(settings, "remote_punch_port", punch_port)
    monkeypatch.setattr(runtime_module, "_unregister_quietly", lambda user_id: None)

    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    cloud = FakeCloud(port)

    async def serve():
        return await websockets.serve(cloud.handler, "127.0.0.1", port)

    server = asyncio.run_coroutine_threadsafe(serve(), loop).result(10)

    async def serve_stun():
        return await loop.create_datagram_endpoint(FakeStun, local_addr=("127.0.0.1", 0))

    stun_transport, fake_stun = asyncio.run_coroutine_threadsafe(serve_stun(), loop).result(10)
    stun_address = "127.0.0.1:%d" % stun_transport.get_extra_info("sockname")[1]
    monkeypatch.setattr(runtime_module, "_stun_address", lambda registration: stun_address)

    with SessionLocal() as db:
        user_id = db.query(User).filter(User.username == "tester").one().id
        cloud_binding.save_login(db, user_id, email="alice@example.com",
                                 token=cloud_binding.DeviceToken(id="tok", secret="mct_test"))
        db.commit()
    advertiser = FakeAdvertiser()
    state = World(loop, cloud, user_id, lan_port, advertiser, punch_port, fake_stun)
    state.run(runtime_module.runtime.start(app, advertiser=advertiser))
    assert client.put("/api/remote-access", json={"enabled": True}).json()["enabled"] is True
    assert until(lambda: cloud.control is not None, timeout=10), "控制连接没连上假 Cloud"
    assert registered and all(address.endswith(f":{lan_port}") for address in registered[-1]), \
        "登记到 Cloud 的局域网地址带着局域网口"
    try:
        yield state, client
    finally:
        state.run(runtime_module.runtime.stop())
        stun_transport.close()
        server.close()
        state.run(server.wait_closed())
        # asyncio.to_thread 的线程池跟着这个循环:不收掉,它的线程会活过这条测试(见 conftest 的线程守卫)。
        state.run(loop.shutdown_default_executor())
        loop.call_soon_threadsafe(loop.stop)
        thread.join(5)


# ---------------------------------------------------------------- 设备那一端

class Device:
    def __init__(self, world: World, keys: KeyPair) -> None:
        self.world, self.keys = world, keys
        self.socket = None
        self.transport = None

    def host_public(self) -> bytes:
        with SessionLocal() as db:
            return remote_host.host_keys(remote_host.host_of(db, self.world.user_id)).public

    def start(self, *, lan: bool = False, hello: dict | None = None) -> None:
        """接上中转(或直连局域网口)、发出握手第一条(载荷是 `hello`)。第二条可能要等主机允许,另外收。"""
        async def go():
            if lan:
                self.socket = await websockets.connect(f"ws://127.0.0.1:{self.world.lan_port}/remote")
            else:
                self.socket = await websockets.connect(f"ws://127.0.0.1:{self.world.cloud.port}{PREFIX}/remote/relay/host")
                assert json.loads(await self.socket.recv()) == {"type": "ready"}
            self._initiator = Initiator(self.keys, self.host_public())
            await self.socket.send(self._initiator.write_message(json.dumps(hello or {}).encode()))
        self.world.run(go())

    def finish(self, timeout: float = 10) -> int | None:
        """收握手第二条。被拒 / 超时就是那个关闭码;握成了回 None。"""
        async def go():
            try:
                reply = await asyncio.wait_for(self.socket.recv(), timeout)
            except ConnectionClosed:
                return self.socket.close_code
            _payload, self.transport = self._initiator.read_message(reply)
            return None
        return self.world.run(go(), timeout + 5)

    def request(self, method: str, path: str, stream: int = 1, *, body: bytes = b"",
                headers: list[list[str]] | None = None) -> tuple[int, bytes]:
        async def go():
            head = {"method": method, "path": path, "headers": headers or [["accept", "application/json"]]}
            await self.socket.send(self.transport.encrypt(json_frame(FrameType.REQUEST_HEAD, stream, head).encode()))
            for offset in range(0, len(body), MAX_PAYLOAD):
                chunk = body[offset:offset + MAX_PAYLOAD]
                await self.socket.send(self.transport.encrypt(Frame(FrameType.REQUEST_BODY, stream, chunk).encode()))
            await self.socket.send(self.transport.encrypt(Frame(FrameType.REQUEST_END, stream).encode()))
            status, received = 0, b""
            while True:
                frame = Frame.decode(self.transport.decrypt(await self.socket.recv()))
                assert frame.stream == stream
                if frame.type is FrameType.RESPONSE_HEAD:
                    status = frame.json()["status"]
                elif frame.type is FrameType.RESPONSE_BODY:
                    received += frame.payload
                elif frame.type is FrameType.RESPONSE_END:
                    return status, received
        return self.world.run(go())

    def wait_closed(self) -> int:
        async def go():
            await self.socket.wait_closed()
            return self.socket.close_code
        return self.world.run(go())


def _pending(client) -> list[dict]:
    return client.get("/api/remote-access").json()["pending"]


# ---------------------------------------------------------------- 用例

def test_没见过的设备要在桌面上点允许__之后以这个人的身份调_API(world) -> None:
    state, client = world
    phone = Device(state, KeyPair.generate())
    phone.start()
    assert until(lambda: len(_pending(client)) == 1, timeout=10), "桌面上应该出现一条待允许"
    request = _pending(client)[0]
    assert request["device_name"] == "Alice 的 iPhone"
    assert request["code"] == pairing_code(phone.host_public(), phone.keys.public), "两端显示同一串配对码"

    assert client.post(f"/api/remote-access/pending/{request['id']}/approve").status_code == 204
    assert phone.finish() is None
    status, body = phone.request("GET", "/api/auth/me")
    assert status == 200 and json.loads(body)["username"] == "tester"
    devices = client.get("/api/remote-access").json()["devices"]
    assert [one["name"] for one in devices] == ["Alice 的 iPhone"]

    # 远程会话不能动远程访问的设置 —— 那只认坐在电脑前的人
    status, _ = phone.request("GET", "/api/remote-access", stream=3)
    assert status == 403


def test_认得的设备直接连上__不再问(world) -> None:
    state, client = world
    keys = KeyPair.generate()
    with SessionLocal() as db:
        remote_host.approve_device(db, state.user_id, name="旧手机", public_key=remote_host.encode_key(keys.public))
        db.commit()
    phone = Device(state, keys)
    phone.start()
    assert phone.finish() is None
    assert _pending(client) == []
    assert phone.request("GET", "/api/auth/me")[0] == 200


def test_桌面上点拒绝__设备收到_4403(world) -> None:
    state, client = world
    phone = Device(state, KeyPair.generate())
    phone.start()
    assert until(lambda: len(_pending(client)) == 1, timeout=10)
    assert client.post(f"/api/remote-access/pending/{_pending(client)[0]['id']}/deny").status_code == 204
    assert phone.finish() == 4403
    assert client.get("/api/remote-access").json()["devices"] == []


def test_撤销设备__它正连着的通道立刻断开_远程会话撤掉(world) -> None:
    state, client = world
    keys = KeyPair.generate()
    with SessionLocal() as db:
        device_id = remote_host.approve_device(db, state.user_id, name="手机", public_key=remote_host.encode_key(keys.public)).id
        db.commit()
    phone = Device(state, keys)
    phone.start()
    assert phone.finish() is None
    assert phone.request("GET", "/api/auth/me")[0] == 200
    assert until(lambda: _remote_sessions() == 1)

    assert client.delete(f"/api/remote-access/devices/{device_id}").status_code == 204
    assert phone.wait_closed() == 4410
    assert until(lambda: _remote_sessions() == 0), "通道关了,远程会话要跟着撤"


def test_大请求体分很多帧送到__素材照样导入(world) -> None:
    """相册里的一张照片就有几 MB:要切成几十帧送过去,主机拼回来交给导入接口。"""
    state, client = world
    keys = KeyPair.generate()
    with SessionLocal() as db:
        remote_host.approve_device(db, state.user_id, name="手机", public_key=remote_host.encode_key(keys.public))
        db.commit()
    workspace = client.post("/api/workspaces", json={"name": "远程"}).json()["id"]
    phone = Device(state, keys)
    phone.start()
    assert phone.finish() is None
    boundary = "mosaelboundary"
    blob = bytes(range(256)) * (3 * 4096)  # 3 MB
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"workspace_id\"\r\n\r\n{workspace}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.png\"\r\n"
            "Content-Type: image/png\r\n\r\n").encode() + blob + f"\r\n--{boundary}--\r\n".encode()
    status, reply = phone.request("POST", "/api/assets/import", body=body,
                                  headers=[["content-type", f"multipart/form-data; boundary={boundary}"]])
    assert status < 500, reply[:300]
    assert phone.request("GET", "/api/auth/me", stream=3)[0] == 200, "大请求之后通道还活着"


def _approve(state: World, keys: KeyPair, name: str = "手机") -> str:
    with SessionLocal() as db:
        device_id = remote_host.approve_device(db, state.user_id, name=name, public_key=remote_host.encode_key(keys.public)).id
        db.commit()
    return device_id


def _pairing_secret(client) -> tuple[str, dict[str, list[str]]]:
    response = client.post("/api/remote-access/pairing")
    assert response.status_code == 200, response.text
    link = urlsplit(response.json()["link"])
    assert f"{link.scheme}://{link.netloc}" == pairing.INVITE_PREFIX
    query = parse_qs(link.query)
    return query["s"][0], query


def test_局域网口__认得的设备直接进__宣告的是这台主机(world) -> None:
    state, client = world
    keys = KeyPair.generate()
    _approve(state, keys)
    phone = Device(state, keys)
    phone.start(lan=True)
    assert phone.finish() is None
    assert phone.request("GET", "/api/auth/me")[0] == 200

    public_keys, _addresses, port = state.advertiser.published
    assert public_keys == [remote_host.encode_key(phone.host_public())]
    assert port == state.lan_port
    endpoints = client.get("/api/remote-access").json()["lan_endpoints"]
    assert all(endpoint.endswith(f":{state.lan_port}") for endpoint in endpoints)


def test_局域网口__没见过的设备直接_4403__桌面上不弹允许(world) -> None:
    state, client = world
    phone = Device(state, KeyPair.generate())
    phone.start(lan=True, hello={"name": "隔壁的手机"})
    assert phone.finish() == 4403
    assert _pending(client) == [], "同一 Wi‑Fi 的任何人都能敲门:局域网里从不弹允许"


def test_扫码口令__新设备进一次__口令用过就作废(world) -> None:
    state, client = world
    secret, query = _pairing_secret(client)
    assert query["k"] == [remote_host.encode_key(Device(state, KeyPair.generate()).host_public())]

    phone = Device(state, KeyPair.generate())
    phone.start(lan=True, hello={"name": "扫码的 iPhone", "pair": secret})
    assert phone.finish() is None
    assert phone.request("GET", "/api/auth/me")[0] == 200
    assert [one["name"] for one in client.get("/api/remote-access").json()["devices"]] == ["扫码的 iPhone"]

    again = Device(state, KeyPair.generate())
    again.start(lan=True, hello={"name": "另一台", "pair": secret})
    assert again.finish() == 4403, "一张二维码只能加一台"


def test_扫码口令__过期就不认(world, monkeypatch) -> None:
    state, client = world
    monkeypatch.setattr(pairing, "OFFER_TTL", timedelta(seconds=-1))
    secret, _query = _pairing_secret(client)
    phone = Device(state, KeyPair.generate())
    phone.start(lan=True, hello={"name": "晚了的手机", "pair": secret})
    assert phone.finish() == 4403


def test_局域网口只认_remote_路径(world) -> None:
    state, _client = world

    async def go():
        with pytest.raises(InvalidStatus) as raised:
            await websockets.connect(f"ws://127.0.0.1:{state.lan_port}/")
        return raised.value.response.status_code
    assert state.run(go()) == 404


def test_关掉远程访问__局域网口跟着关__二维码出不了(world) -> None:
    state, client = world
    assert client.put("/api/remote-access", json={"enabled": False}).status_code == 200
    assert until(lambda: state.advertiser.closed, timeout=10)
    assert client.get("/api/remote-access").json()["lan_endpoints"] == []
    response = client.post("/api/remote-access/pairing")
    assert response.status_code == 409 and "扫码" in response.json()["detail"]


def test_没登录_Cloud_也能打开远程访问() -> None:
    """没有 Cloud 账号的人靠局域网扫码连(ADR 0115 §5)。"""
    client = fresh_client()
    response = client.put("/api/remote-access", json={"enabled": True})
    assert response.status_code == 200 and response.json()["enabled"] is True


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "推送"}).json()["id"]


def _save(*rows) -> None:
    with SessionLocal() as db:
        for row in rows:
            db.merge(row)
        db.commit()


def test_推送事件__任务进度更新活动_做完了带两种语言的通知_不重复(world, monkeypatch) -> None:
    state, client = world
    monkeypatch.setattr(runtime_module, "PROGRESS_INTERVAL_SECONDS", 0.0)
    workspace = _workspace(client)
    _save(Job(id="j-push", workspace_id=workspace, kind="ai_generation", status="running", created_by=state.user_id))
    assert until(lambda: len(state.cloud.events) == 1, timeout=5)
    assert state.cloud.events[0] == {"type": "job", "job": {"id": "j-push", "state": "ongoing"}}

    _save(Job(id="j-push", workspace_id=workspace, kind="ai_generation", status="running", created_by=state.user_id, progress=0.05))
    _save(Job(id="j-push", workspace_id=workspace, kind="ai_generation", status="running", created_by=state.user_id, progress=0.5))
    assert until(lambda: len(state.cloud.events) == 2, timeout=5)
    assert state.cloud.events[1]["job"]["progress"] == 0.5, "涨不到一成的进度不报"

    _save(Job(id="j-push", workspace_id=workspace, kind="ai_generation", status="succeeded", created_by=state.user_id, progress=0.5))
    assert until(lambda: len(state.cloud.events) == 3, timeout=5)
    done = state.cloud.events[2]["job"]
    assert done["state"] == "done" and "progress" not in done
    assert done["alert"] == {"zh": {"title": "AI 生成", "body": "完成了"}, "en": {"title": "AI generation", "body": "Finished"}}

    _save(Job(id="j-push", workspace_id=workspace, kind="ai_generation", status="succeeded", created_by=state.user_id, progress=1.0))
    _save(Job(id="j-other", workspace_id=workspace, kind="ai_generation", status="running", created_by=None))
    _save(Job(id="j-child", workspace_id=workspace, kind="ai_generation", status="running", created_by=state.user_id,
              parent_job_id="j-push"))
    _save(Job(id="j-quiet", workspace_id=workspace, kind="board_write", status="succeeded", created_by=state.user_id))
    assert until(lambda: len(state.cloud.events) == 4, timeout=5)
    assert state.cloud.events[3] == {"type": "job", "job": {"id": "j-quiet", "state": "done"}}, \
        "目录里说不说的任务不带通知;子任务、别人的任务、结束后的补写都不报"


def test_推送事件__确认卡等几秒还待批才报__被放行的不打扰(world, monkeypatch) -> None:
    state, client = world
    monkeypatch.setattr(runtime_module, "CONFIRMATION_GRACE_SECONDS", 0.3)
    workspace = _workspace(client)
    _save(ToolConfirmation(id="c-wait", workspace_id=workspace, tool="t", permission="edit", status="pending"))
    _save(ToolConfirmation(id="c-auto", workspace_id=workspace, tool="t", permission="edit", status="pending"))
    _save(ToolConfirmation(id="c-auto", workspace_id=workspace, tool="t", permission="edit", status="approved"))
    assert until(lambda: len(state.cloud.events) >= 1, timeout=5)
    # 哨兵:晚开的一张卡,宽限期一样长 —— 它的事件到了,先开的那张被放行的卡早就看过了。
    _save(ToolConfirmation(id="c-sentinel", workspace_id=workspace, tool="t", permission="edit", status="pending"))
    assert until(lambda: len(state.cloud.events) >= 2, timeout=5)
    confirmation = {"type": "confirmation", "alert": {
        "zh": {"title": "Mosael", "body": "有一张确认卡等你批"},
        "en": {"title": "Mosael", "body": "A confirmation card is waiting for you"},
    }}
    assert state.cloud.events == [confirmation, confirmation], "被放行的那张不报"


def _phone_opens(state: World, phone: KeyPair, event: dict) -> dict:
    """手机那一面:用自己这次连接的私钥和主机公钥算出同一把钥匙,拆开给自己的那一份。"""
    with SessionLocal() as db:
        host_public = remote_host.host_keys(remote_host.host_of(db, state.user_id)).public
    mine = event["sealed"][remote_host.encode_key(phone.public)]
    return seal.open_sealed(seal.seal_key(phone.private, host_public), mine)


def _allow(state: World, phone: KeyPair) -> None:
    with SessionLocal() as db:
        remote_host.approve_device(db, state.user_id, name="Alice 的 iPhone", public_key=remote_host.encode_key(phone.public))
        db.commit()


def test_通知详情__做完的任务封给每台允许的设备__写着名字_结果_电脑和工作区_点开去那件作品(world) -> None:
    state, client = world
    phone = KeyPair.generate()
    _allow(state, phone)
    workspace = _workspace(client)
    _save(Job(id="j-seal", workspace_id=workspace, kind="ai_generation", status="succeeded", created_by=state.user_id,
              payload={"subject": "橘猫在窗台上晒太阳"}, message_key="jobMsg_generationRetrieving"))
    assert until(lambda: len(state.cloud.events) == 1, timeout=5)
    event = state.cloud.events[0]
    assert event["job"]["alert"]["zh"] == {"title": "AI 生成", "body": "完成了"}, "明文层还是只有种类和状态(拍板 4)"
    assert "橘猫" not in json.dumps(event["job"], ensure_ascii=False) and "推送" not in json.dumps(event["job"], ensure_ascii=False)
    assert list(event["sealed"]) == [remote_host.encode_key(phone.public)]
    detail = _phone_opens(state, phone, event)
    zh = detail["text"]["zh"]
    assert zh["title"] == "橘猫在窗台上晒太阳"
    assert zh["subtitle"].endswith(" · 推送"), "subtitle 写着电脑名和工作区名"
    assert zh["body"].startswith("AI 生成完成 · ")
    assert detail["text"]["en"]["body"].startswith("AI generation finished · ")
    assert detail["thread"] == f"jobs:{workspace}"
    assert detail["link"] == {"to": "work", "workspace": workspace, "job": "j-seal"}


def test_通知详情__确认卡写着哪段对话_卡上那句话__点开去那段对话(world, monkeypatch) -> None:
    state, client = world
    monkeypatch.setattr(runtime_module, "CONFIRMATION_GRACE_SECONDS", 0.1)
    phone = KeyPair.generate()
    _allow(state, phone)
    workspace = _workspace(client)
    _save(AgentSession(id="s-card", workspace_id=workspace, owner_user_id=state.user_id, title="整理素材库"))
    _save(ToolConfirmation(id="c-seal", workspace_id=workspace, session_id="s-card", tool="t", permission="delete",
                           status="pending", summary="删除 3 个素材"))
    assert until(lambda: len(state.cloud.events) == 1, timeout=5)
    detail = _phone_opens(state, phone, state.cloud.events[0])
    assert detail["text"]["zh"]["title"] == "整理素材库"
    assert detail["text"]["zh"]["body"] == "删除 3 个素材"
    assert detail["thread"] == "confirmations"
    assert detail["link"] == {"to": "conversation", "workspace": workspace, "id": "s-card"}


def _turn(workspace: str, user_id: str, session_id: str, *, asked_seconds_ago: float, reply: str = "",
          error: str | None = None) -> None:
    """一轮对话:人问了一句(多久之前)、智能体回了,然后会话从 running 拨回 idle。"""
    _save(AgentSession(id=session_id, workspace_id=workspace, owner_user_id=user_id, title="海报配色", status="running"))
    _save(AgentMessage(id=f"{session_id}-u", session_id=session_id, role="user", content="换个配色",
                       created_at=now() - timedelta(seconds=asked_seconds_ago)),
          AgentMessage(id=f"{session_id}-a", session_id=session_id, role="assistant", content=reply, error=error))
    with SessionLocal() as db:
        db.get(AgentSession, session_id).status = "idle"
        db.commit()


def test_通知详情__跑得久的一轮对话收尾推回复开头__一问一答的短轮次不打扰__出错的总推(world) -> None:
    state, client = world
    phone = KeyPair.generate()
    _allow(state, phone)
    workspace = _workspace(client)
    _turn(workspace, state.user_id, "s-quick", asked_seconds_ago=2, reply="好的")
    _turn(workspace, state.user_id, "s-long", asked_seconds_ago=60, reply="## 改好了\n\n换成了**暖色调**,标题字号加大。")
    assert until(lambda: len(state.cloud.events) == 1, timeout=5)
    event = state.cloud.events[0]
    assert event["type"] == "reply" and event["alert"]["zh"] == {"title": "Mosael", "body": "智能体回复了"}
    detail = _phone_opens(state, phone, event)
    assert detail["text"]["zh"]["title"] == "海报配色"
    assert detail["text"]["zh"]["body"] == "改好了 换成了暖色调,标题字号加大。"
    assert detail["thread"] == "chat:s-long"
    assert detail["link"] == {"to": "conversation", "workspace": workspace, "id": "s-long"}

    with SessionLocal() as db:  # 同一条回复又被拨了一次 idle:不推第二遍
        db.get(AgentSession, "s-long").status = "running"
        db.commit()
        db.get(AgentSession, "s-long").status = "idle"
        db.commit()
    _turn(workspace, state.user_id, "s-broken", asked_seconds_ago=1, error="模型额度用完了")
    assert until(lambda: len(state.cloud.events) == 2, timeout=5)
    assert _phone_opens(state, phone, state.cloud.events[1])["text"]["zh"]["body"] == "这一轮出错了 · 模型额度用完了"
    assert len(state.cloud.events) == 2, "短轮次、重复的那次都没推"


def _remote_sessions() -> int:
    with SessionLocal() as db:
        return db.query(AuthSession).filter(AuthSession.kind == "remote").count()


# ---------------------------------------------------------------- 打洞(第 5 步)

class QuicPhone:
    """经 QUIC 连打洞口的手机:一条双向流,`[长度 2 字节][Noise 消息]`;长度 0 后跟 2 字节关闭码。"""

    def __init__(self, world: World, keys: KeyPair, *, host: str = "127.0.0.1") -> None:
        self.world, self.keys, self.host = world, keys, host
        self.closed_with: int | None = None

    def host_public(self) -> bytes:
        with SessionLocal() as db:
            return remote_host.host_keys(remote_host.host_of(db, self.world.user_id)).public

    async def _recv(self) -> bytes | None:
        length = int.from_bytes(await self.reader.readexactly(2), "big")
        if length == 0:
            self.closed_with = int.from_bytes(await self.reader.readexactly(2), "big")
            return None
        return await self.reader.readexactly(length)

    def _send(self, message: bytes) -> None:
        self.writer.write(len(message).to_bytes(2, "big") + message)

    def connect(self) -> int | None:
        """连上、握手。被拒回关闭码;握成了回 None。"""
        async def go():
            configuration = QuicConfiguration(is_client=True, alpn_protocols=[ALPN], verify_mode=ssl.CERT_NONE)
            self._client = quic_connect(self.host, self.world.punch_port, configuration=configuration)
            self.protocol = await self._client.__aenter__()
            self.reader, self.writer = await self.protocol.create_stream()
            initiator = Initiator(self.keys, self.host_public())
            self._send(initiator.write_message(json.dumps({"name": "QUIC phone"}).encode()))
            reply = await asyncio.wait_for(self._recv(), 10)
            if reply is None:
                return self.closed_with
            _payload, self.transport = initiator.read_message(reply)
            return None
        return self.world.run(go())

    def request(self, method: str, path: str, stream: int = 1, *, body: bytes = b"",
                headers: list[list[str]] | None = None) -> tuple[int, bytes]:
        async def go():
            head = {"method": method, "path": path, "headers": headers or [["accept", "application/json"]]}
            self._send(self.transport.encrypt(json_frame(FrameType.REQUEST_HEAD, stream, head).encode()))
            for offset in range(0, len(body), MAX_PAYLOAD):
                chunk = body[offset:offset + MAX_PAYLOAD]
                self._send(self.transport.encrypt(Frame(FrameType.REQUEST_BODY, stream, chunk).encode()))
                await self.writer.drain()
            self._send(self.transport.encrypt(Frame(FrameType.REQUEST_END, stream).encode()))
            status, received = 0, b""
            while True:
                frame = Frame.decode(self.transport.decrypt(await self._recv()))
                if frame.type is FrameType.RESPONSE_HEAD:
                    status = frame.json()["status"]
                elif frame.type is FrameType.RESPONSE_BODY:
                    received += frame.payload
                elif frame.type is FrameType.RESPONSE_END:
                    return status, received
        return self.world.run(go())

    def wait_closed(self) -> int | None:
        async def go():
            while await asyncio.wait_for(self._recv(), 10) is not None:
                pass
            return self.closed_with
        return self.world.run(go())

    def close(self) -> None:
        self.world.run(self._client.__aexit__(None, None, None))


def test_打洞__控制通道上收到_punch_就交回候选__并朝手机的候选发打洞包(world) -> None:
    state, _client = world

    class Phone(asyncio.DatagramProtocol):
        def __init__(self) -> None:
            self.received: list[bytes] = []

        def datagram_received(self, data: bytes, addr) -> None:
            self.received.append(data)

    async def phone_socket():
        return await state.loop.create_datagram_endpoint(Phone, local_addr=("127.0.0.1", 0))

    transport, phone = state.run(phone_socket())
    phone_address = "127.0.0.1:%d" % transport.get_extra_info("sockname")[1]
    try:
        state.run(state.cloud.control.send(json.dumps({
            "type": "punch", "session": "p1", "device": {"name": "phone"},
            "candidates": [phone_address, "not-an-address", "10.0.0.1:0"],
        })))
        assert until(lambda: any(event.get("type") == "punch" for event in state.cloud.events), timeout=5)
        answer = next(event for event in state.cloud.events if event.get("type") == "punch")
        assert answer["session"] == "p1"
        assert answer["candidates"][0] == f"127.0.0.1:{state.punch_port}", \
            "第一个候选是从打洞口自己问 STUN 问出来的地址(回环上就是它自己)"
        assert state.stun.asked >= 1
        assert until(lambda: PUNCH_PACKET in phone.received, timeout=5), "主机朝手机的候选发打洞包"
        assert not any(candidate.startswith("[") for candidate in answer["candidates"]), \
            "手机没报 IPv6,主机也不报:这条路要两头都有"
    finally:
        transport.close()


def test_打洞__IPv6_的候选从_IPv6_口发打洞包__IPv4_的照旧(world, monkeypatch) -> None:
    """两个地址族各一个口:手机报来的 `[ip]:端口` 从 IPv6 口打过去,`ip:端口` 从 IPv4 口。门是按「这个口 ↔ 那个地址」开的。

    主机的公网 IPv6 只报朝手机发包时的源地址(回环上没有公网地址,这里替系统答一个)。
    """
    state, _client = world
    monkeypatch.setattr(punch_module, "ipv6_source_toward", lambda destination: "2409:8a28::7")

    class Phone(asyncio.DatagramProtocol):
        def __init__(self) -> None:
            self.received: list[tuple[bytes, int]] = []

        def datagram_received(self, data: bytes, addr) -> None:
            self.received.append((data, addr[1]))

    async def phone_sockets():
        v6 = await state.loop.create_datagram_endpoint(Phone, local_addr=("::1", 0))
        v4 = await state.loop.create_datagram_endpoint(Phone, local_addr=("127.0.0.1", 0))
        return v6, v4

    (v6_transport, v6_phone), (v4_transport, v4_phone) = state.run(phone_sockets())
    try:
        state.run(state.cloud.control.send(json.dumps({
            "type": "punch", "session": "p6", "device": {"name": "phone"},
            "candidates": ["[::1]:%d" % v6_transport.get_extra_info("sockname")[1],
                           "127.0.0.1:%d" % v4_transport.get_extra_info("sockname")[1]],
        })))
        assert until(lambda: (PUNCH_PACKET, state.punch_port) in v6_phone.received, timeout=5), \
            "IPv6 的候选从同端口号的 IPv6 口打过去"
        assert until(lambda: (PUNCH_PACKET, state.punch_port) in v4_phone.received, timeout=5)
        answer = next(event for event in state.cloud.events if event.get("session") == "p6")
        assert [c for c in answer["candidates"] if c.startswith("[")] == [f"[2409:8a28::7]:{state.punch_port}"], \
            "只报打洞包出去的那个 IPv6 源地址:门只在它上面开"
    finally:
        v6_transport.close()
        v4_transport.close()


def test_打洞口__经_IPv6_也能进来握手(world) -> None:
    state, _client = world
    keys = KeyPair.generate()
    _approve(state, keys)
    phone = QuicPhone(state, keys, host="::1")
    try:
        assert phone.connect() is None
        assert phone.request("GET", "/api/auth/me")[0] == 200
    finally:
        phone.close()


def test_IPv6_源地址__不是公网地址就不报() -> None:
    assert ipv6_source_toward("::1") is None, "回环不是公网地址"
    assert ipv6_source_toward("fe80::1") is None


def test_候选地址__IPv6_带方括号__两种写法来回一致() -> None:
    assert parse_candidate("[2409:8a28::1]:47615") == ("2409:8a28::1", 47615)
    assert parse_candidate("203.0.113.7:47615") == ("203.0.113.7", 47615)
    assert format_candidate("2409:8a28::1", 47615) == "[2409:8a28::1]:47615"
    assert format_candidate("203.0.113.7", 47615) == "203.0.113.7:47615"
    assert parse_candidate("[::]:47615") is None and parse_candidate("[2409::1]:0") is None
    assert parse_candidate("2409::1") is None, "没写端口(最后一段被当成端口)不能混过去"


def test_打洞口__认得的公钥经_QUIC_进来调_API__撤销就带_4410_断开(world) -> None:
    state, client = world
    keys = KeyPair.generate()
    device_id = _approve(state, keys)
    phone = QuicPhone(state, keys)
    try:
        assert phone.connect() is None
        status, body = phone.request("GET", "/api/auth/me")
        assert status == 200 and json.loads(body)["username"] == "tester"
        assert client.delete(f"/api/remote-access/devices/{device_id}").status_code == 204
        assert phone.wait_closed() == 4410, "关闭码在流里带给手机"
    finally:
        phone.close()


def test_打洞口__没见过的公钥_4403__不弹允许(world) -> None:
    state, client = world
    phone = QuicPhone(state, KeyPair.generate())
    try:
        assert phone.connect() == 4403
        assert _pending(client) == [], "打洞这条路和局域网一样,从不在桌面上弹「允许」"
    finally:
        phone.close()


def test_打洞口__几MB的上传经_QUIC_分帧送到__之后通道还活着(world) -> None:
    """QUIC 有自己的流量控制:几 MB 的照片切成几十帧连着写,主机那头按 drain 的节奏收,拼回来交给导入接口。"""
    state, client = world
    keys = KeyPair.generate()
    _approve(state, keys)
    workspace = client.post("/api/workspaces", json={"name": "打洞"}).json()["id"]
    phone = QuicPhone(state, keys)
    try:
        assert phone.connect() is None
        boundary = "mosaelboundary"
        blob = bytes(range(256)) * (3 * 4096)  # 3 MB
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"workspace_id\"\r\n\r\n{workspace}\r\n"
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"big.png\"\r\n"
                "Content-Type: image/png\r\n\r\n").encode() + blob + f"\r\n--{boundary}--\r\n".encode()
        status, reply = phone.request("POST", "/api/assets/import", body=body,
                                      headers=[["content-type", f"multipart/form-data; boundary={boundary}"]])
        assert status < 500, reply[:300]
        assert phone.request("GET", "/api/auth/me", stream=3)[0] == 200
    finally:
        phone.close()
