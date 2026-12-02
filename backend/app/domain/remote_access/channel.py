"""一条远程通道(ADR 0115 §3–§4):接上 Cloud 的中转、Noise 握手、必要时等桌面上点「允许」,然后把通道里的请求
交给本进程的 API。

**请求不出进程**:通道里的每条请求直接按 ASGI 调用交给后端自己的应用(和 uvicorn 调它是同一个入口),
中间件、鉴权、权限一条不少;不走回环 HTTP,也就没有一条「本机回连」需要在出站闸上开口子,流式响应(SSE)天然就是流式。

身份:设备带来的 `Authorization` / `Cookie` / `Origin` / `Host` 一律丢掉,换成这条通道自己的远程会话令牌
(`kind = "remote"`,通道建立时铸、关闭时撤)。设备手上从来没有这份令牌 —— 它的凭据是那把被允许过的公钥。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from urllib.parse import unquote

import websockets
from websockets.exceptions import ConnectionClosed

from app.core import outbound_proxy
from app.core.config import settings
from app.core.unit_of_work import unit_of_work
from app.core.noise import MAX_MESSAGE, NoiseError, Responder, pairing_code
from app.core.outbound_guard import Origin
from app.core.security import mint_remote_session, revoke_session
from app.domain.remote_access import approvals, host
from app.domain.remote_access.frames import MAX_PAYLOAD, Frame, FrameError, FrameType, json_frame

logger = logging.getLogger(__name__)

#: 关闭码,和 Cloud(cloud/remote/hub.py)、iOS 端同一套。
CLOSE_DENIED = 4403
CLOSE_TIMEOUT = 4408
CLOSE_PROTOCOL = 4400
CLOSE_REVOKED = 4410

#: 一条 WebSocket 消息的上限:一条 Noise 消息再留一点余量。**不开 permessage-deflate**(`compression=None`):
#: 密文是随机字节,压不动,压缩反而让满帧变大、越过上限被对面以 1009 关掉(实测:65535 字节的帧压成 65698)。
_SOCKET_MAX_SIZE = MAX_MESSAGE + 1024

#: 接上中转后,设备的第一条握手消息最多等这么久。
FIRST_MESSAGE_TIMEOUT = 30.0
#: 一条通道上同时在跑的请求上限:一屏的缩略图并发进来时排队,不把后端的线程池一次占满。
MAX_CONCURRENT_STREAMS = 12
#: 设备带来、要丢掉的请求头:身份与来源由主机重新给;逐跳头不跨通道。
_DROPPED_HEADERS = frozenset({
    "authorization", "cookie", "host", "origin", "referer", "connection", "upgrade", "keep-alive",
    "transfer-encoding", "te", "trailer", "proxy-authorization", "x-forwarded-for", "x-forwarded-host",
    "x-forwarded-proto",
})

AsgiApp = Callable[[dict, Callable[[], Awaitable[dict]], Callable[[dict], Awaitable[None]]], Awaitable[None]]


def cloud_websocket_url(path: str) -> str:
    """Cloud 的 HTTP 根地址换成 WebSocket 的(http → ws、https → wss)。"""
    base = settings.cloud_url.strip().rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base.removeprefix("https://")
    elif base.startswith("http://"):
        base = "ws://" + base.removeprefix("http://")
    return f"{base}{path}"


@dataclass
class Invitation:
    """控制通道下发的「有设备要连」。设备名是 Cloud 报的(它的设备令牌名),只用来给人看。"""

    session: str
    device_name: str


class Channel:
    """一条已接上中转的通道。`close()` 给撤销设备用:立刻断开、撤掉远程会话。"""

    def __init__(self, app: AsgiApp, user_id: str, invitation: Invitation) -> None:
        self._app = app
        self.user_id = user_id
        self.invitation = invitation
        self.device_id: str | None = None
        self._socket: websockets.ClientConnection | None = None

    async def close(self, code: int) -> None:
        if self._socket is not None:
            with contextlib.suppress(ConnectionClosed, OSError):
                await self._socket.close(code)

    async def run(self, device_token: str) -> None:
        url = cloud_websocket_url(f"/remote/relay/sessions/{self.invitation.session}")
        with outbound_proxy.ticket(Origin.CONFIGURED) as issued:
            async with websockets.connect(
                url, additional_headers={"Authorization": f"Bearer {device_token}"}, proxy=issued.url,
                max_size=_SOCKET_MAX_SIZE, compression=None, open_timeout=15, ping_interval=20,
            ) as socket:
                self._socket = socket
                await self._serve(socket)

    async def _serve(self, socket: websockets.ClientConnection) -> None:
        try:
            first = await asyncio.wait_for(socket.recv(), FIRST_MESSAGE_TIMEOUT)
        except TimeoutError:
            await socket.close(CLOSE_TIMEOUT)
            return
        if not isinstance(first, bytes):
            await socket.close(CLOSE_PROTOCOL)
            return
        keys = await asyncio.to_thread(self._host_keys)
        responder = Responder(keys)
        try:
            responder.read_message(first)
        except NoiseError:
            await socket.close(CLOSE_PROTOCOL)
            return
        device_key = host.encode_key(responder.remote_static)
        device_id = await self._admit(device_key, pairing_code(keys.public, responder.remote_static))
        if device_id is None:
            return
        self.device_id = device_id
        reply, transport = responder.write_message(b"")
        await socket.send(reply)
        token = await asyncio.to_thread(self._open_session, device_id)
        try:
            await _Mux(self._app, socket, transport, token).run()
        finally:
            await asyncio.to_thread(self._close_session, token)

    async def _admit(self, device_key: str, code: str) -> str | None:
        """认得这把公钥就放行;不认得,开着「同账号自动允许」就记下放行,否则在桌面上问。拒绝 / 超时就关掉通道。"""
        known, auto_approve = await asyncio.to_thread(self._lookup, device_key)
        if known is not None:
            return known
        if not auto_approve:
            decision = await approvals.ask(
                self.user_id, device_name=self.invitation.device_name, public_key=device_key, code=code,
            )
            if decision is not True:
                assert self._socket is not None
                await self._socket.close(CLOSE_DENIED if decision is False else CLOSE_TIMEOUT)
                return None
        return await asyncio.to_thread(self._remember, device_key)

    # ------------------------------------------------------------ 同步的数据库小用例(在线程里跑)

    def _host_keys(self):
        with unit_of_work() as db:
            return host.host_keys(host.host_of(db, self.user_id))

    def _lookup(self, device_key: str) -> tuple[str | None, bool]:
        with unit_of_work() as db:
            device = host.device_by_key(db, self.user_id, device_key)
            return (device.id if device else None), host.host_of(db, self.user_id).auto_approve

    def _remember(self, device_key: str) -> str:
        with unit_of_work() as db:
            return host.approve_device(db, self.user_id, name=self.invitation.device_name, public_key=device_key).id

    def _open_session(self, device_id: str) -> str:
        with unit_of_work() as db:
            host.touch_device(db, device_id)
            return mint_remote_session(db, self.user_id)

    def _close_session(self, token: str) -> None:
        with unit_of_work() as db:
            revoke_session(db, token)


class _Mux:
    """通道里的多路复用:按流号把帧拼成一条条 ASGI 请求,把响应切回帧。"""

    def __init__(self, app: AsgiApp, socket, transport, token: str) -> None:
        self._app = app
        self._socket = socket
        self._transport = transport
        self._token = token
        self._send_lock = asyncio.Lock()
        self._bodies: dict[int, asyncio.Queue[bytes | None]] = {}
        self._tasks: dict[int, asyncio.Task] = {}
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_STREAMS)

    async def run(self) -> None:
        try:
            async for message in self._socket:
                if not isinstance(message, bytes):
                    continue
                try:
                    frame = Frame.decode(self._transport.decrypt(message))
                    self._accept(frame)
                except (NoiseError, FrameError):
                    await self._socket.close(CLOSE_PROTOCOL)
                    return
        except ConnectionClosed:
            pass
        finally:
            for task in self._tasks.values():
                task.cancel()
            await asyncio.gather(*self._tasks.values(), return_exceptions=True)

    def _accept(self, frame: Frame) -> None:
        stream = frame.stream
        if frame.type is FrameType.REQUEST_HEAD:
            if stream in self._tasks:
                raise FrameError("stream reused")
            head = frame.json()
            body: asyncio.Queue[bytes | None] = asyncio.Queue()
            self._bodies[stream] = body
            self._tasks[stream] = asyncio.create_task(self._dispatch(stream, head, body))
        elif frame.type is FrameType.REQUEST_BODY:
            if stream in self._bodies:
                self._bodies[stream].put_nowait(frame.payload)
        elif frame.type is FrameType.REQUEST_END:
            if stream in self._bodies:
                self._bodies[stream].put_nowait(None)
        elif frame.type is FrameType.RESET:
            task = self._tasks.get(stream)
            if task is not None:
                task.cancel()
        else:
            raise FrameError(f"unexpected frame {frame.type.name} from the device")

    async def _send(self, frame: Frame) -> None:
        #: 加密和发送必须在同一把锁里:Noise 的计数器按发出的顺序走,两条流交错加密会让对面解不开。
        async with self._send_lock:
            await self._socket.send(self._transport.encrypt(frame.encode()))

    async def _dispatch(self, stream: int, head: dict, body: asyncio.Queue[bytes | None]) -> None:
        try:
            async with self._slots:
                await self._call_app(stream, head, body)
        except asyncio.CancelledError:
            raise
        except ConnectionClosed:
            pass
        except Exception:  # noqa: BLE001 —— 一条请求的意外不该拖垮整条通道;告诉设备这条流断了
            logger.exception("remote request on stream %d failed", stream)
            with contextlib.suppress(ConnectionClosed):
                await self._send(json_frame(FrameType.RESET, stream, {"reason": "internal_error"}))
        finally:
            self._bodies.pop(stream, None)
            self._tasks.pop(stream, None)

    async def _call_app(self, stream: int, head: dict, body: asyncio.Queue[bytes | None]) -> None:
        method = str(head.get("method") or "GET").upper()
        target = str(head.get("path") or "/")
        path, _, query = target.partition("?")
        if not path.startswith("/api/"):
            await self._send(json_frame(FrameType.RESPONSE_HEAD, stream, {"status": 404, "headers": []}))
            await self._send(Frame(FrameType.RESPONSE_END, stream))
            return
        headers = [
            (str(name).lower().encode("latin-1"), str(value).encode("latin-1"))
            for name, value in head.get("headers") or []
            if str(name).lower() not in _DROPPED_HEADERS
        ]
        headers += [
            (b"host", f"127.0.0.1:{settings.backend_port}".encode()),
            (b"authorization", f"Bearer {self._token}".encode()),
        ]
        scope = {
            "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
            "path": unquote(path), "raw_path": path.encode("latin-1"), "query_string": query.encode("latin-1"),
            "root_path": "", "headers": headers, "client": ("127.0.0.1", 0),
            "server": ("127.0.0.1", settings.backend_port), "state": {},
        }
        finished = False

        async def receive() -> dict:
            nonlocal finished
            if finished:
                # 请求体已经读完:之后只在客户端断开时才回来(流式响应靠它知道该停了)。
                await asyncio.Event().wait()
            chunk = await body.get()
            if chunk is None:
                finished = True
                return {"type": "http.request", "body": b"", "more_body": False}
            return {"type": "http.request", "body": chunk, "more_body": True}

        async def send(message: dict) -> None:
            if message["type"] == "http.response.start":
                await self._send(json_frame(FrameType.RESPONSE_HEAD, stream, {
                    "status": message["status"],
                    "headers": [[name.decode("latin-1"), value.decode("latin-1")] for name, value in message.get("headers", [])],
                }))
            elif message["type"] == "http.response.body":
                payload = message.get("body", b"")
                for offset in range(0, len(payload), MAX_PAYLOAD):
                    await self._send(Frame(FrameType.RESPONSE_BODY, stream, payload[offset:offset + MAX_PAYLOAD]))
                if not message.get("more_body", False):
                    await self._send(Frame(FrameType.RESPONSE_END, stream))

        await self._app(scope, receive, send)
