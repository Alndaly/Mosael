"""一条远程通道(ADR 0115 §3–§4):Noise 握手、放行、远程会话、把通道里的请求交给本进程的 API。

**不管字节从哪条路来**:经 Cloud 中转(`relay.py`)、局域网直连(`lan.py`)、打洞直连(`punch.py`)拿到的都是一条
`Pipe`,交给同一个 `Channel`;几条路不同的只有「谁能进来」,由各自的 `Gate` 决定。

**请求不出进程**:通道里的每条请求直接按 ASGI 调用交给后端自己的应用(和 uvicorn 调它是同一个入口),
中间件、鉴权、权限一条不少;不走回环 HTTP,也就没有一条「本机回连」需要在出站闸上开口子,流式响应(SSE)天然就是流式。

身份:设备带来的 `Authorization` / `Cookie` / `Origin` / `Host` 一律丢掉,换成这条通道自己的远程会话令牌
(`kind = "remote"`,通道建立时铸、关闭时撤)。设备手上从来没有这份令牌 —— 它的凭据是那把被允许过的公钥。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable, Generator
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import unquote

from app.core.config import settings
from app.core.noise import MAX_MESSAGE, KeyPair, NoiseError, Responder, Transport, pairing_code
from app.core.security import find_session, mint_remote_session, renew_if_stale, revoke_session
from app.core.unit_of_work import unit_of_work
from app.domain.remote_access import host
from app.domain.remote_access.frames import MAX_PAYLOAD, Frame, FrameError, FrameType, json_frame
from app.domain.remote_access.pipe import Pipe, PipeClosed

logger = logging.getLogger(__name__)

#: 关闭码,和 Cloud(cloud/remote/hub.py)、iOS 端同一套。
CLOSE_DENIED = 4403
CLOSE_TIMEOUT = 4408
CLOSE_PROTOCOL = 4400
CLOSE_REVOKED = 4410

#: 通道开着的时候多久续一次远程会话。会话 TTL 是 30 分钟、续期阈值是 15 分钟;10 分钟一拍
#: 足够在阈值内醒来,又不会每小时写几十次库。
REMOTE_SESSION_RENEW_SECONDS = 10 * 60

#: 一条 WebSocket 消息的上限(中转、局域网口):一条 Noise 消息再留一点余量。**不开 permessage-deflate**(`compression=None`):
#: 密文是随机字节,压不动,压缩反而让满帧变大、越过上限被对面以 1009 关掉(实测:65535 字节的帧压成 65698)。
SOCKET_MAX_SIZE = MAX_MESSAGE + 1024

#: 设备的第一条握手消息最多等这么久。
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


# ---------------------------------------------------------------- 握手读出来的东西与放行规则

@dataclass(frozen=True)
class Hello:
    """设备在握手第一条消息的加密载荷里带的:它的名字;扫码配对时还有二维码里那串一次性口令。"""

    name: str = ""
    pair_secret: str | None = None

    @classmethod
    def parse(cls, payload: bytes) -> Hello:
        """载荷是 JSON `{"name", "pair"}`,两样都可以没有;读不懂就当什么都没带(放行与否由公钥决定)。"""
        try:
            value = json.loads(payload) if payload else {}
        except ValueError:
            return cls()
        if not isinstance(value, dict):
            return cls()
        secret = value.get("pair")
        return cls(name=str(value.get("name") or "")[:80], pair_secret=secret if isinstance(secret, str) else None)


@dataclass(frozen=True)
class Knock:
    """读完握手第一条消息知道的:找的是谁的主机、设备公钥、它带的 `Hello`、两端都显示的配对码。"""

    user_id: str
    device_key: str
    hello: Hello
    code: str


class Refused(Exception):
    """不放行,带关闭码(拒绝 4403、没人确认 4408)。"""

    def __init__(self, code: int) -> None:
        super().__init__(code)
        self.code = code


class Gate(Protocol):
    """一条路的放行规则。`candidates` 在线程里跑(要读库),`admit` 在循环里跑(可能要等桌面上点「允许」)。"""

    def candidates(self) -> list[tuple[str, KeyPair]]:
        """这条路上可能被找的主机:(本地用户, 主机密钥)。握手第一条消息是加密给其中一把的,解得开的那把就是。"""
        ...

    async def admit(self, knock: Knock) -> str:
        """放行就回设备 id(第一次来的顺手记下);不放行抛 `Refused`。"""
        ...


# ---------------------------------------------------------------- 通道

class Channel:
    """一条通道。`close()` 给撤销设备用:立刻断开,远程会话随之撤掉。"""

    def __init__(self, app: AsgiApp, pipe: Pipe, gate: Gate) -> None:
        self._app = app
        self._pipe = pipe
        self._gate = gate
        self.user_id: str | None = None
        self.device_id: str | None = None

    async def close(self, code: int) -> None:
        await self._pipe.close(code)

    async def serve(self) -> None:
        pipe = self._pipe
        try:
            first = await asyncio.wait_for(pipe.recv(), FIRST_MESSAGE_TIMEOUT)
        except TimeoutError:
            await pipe.close(CLOSE_TIMEOUT)
            return
        except PipeClosed:
            return
        candidates = await asyncio.to_thread(self._gate.candidates)
        opened = _read_first(first, candidates)
        if opened is None:
            await pipe.close(CLOSE_PROTOCOL)
            return
        knock, responder = opened
        self.user_id = knock.user_id
        try:
            device_id = await self._gate.admit(knock)
        except Refused as refused:
            await pipe.close(refused.code)
            return
        self.device_id = device_id
        reply, transport = responder.write_message(b"")
        try:
            await pipe.send(reply)
        except PipeClosed:
            return
        token = await asyncio.to_thread(_open_session, knock.user_id, device_id)
        #: 通道开着但半小时没有一次 /api 请求,不等于人走了:续着会话,别让下一次请求撞 401
        #: (iOS 把 401 当成「电脑不认这部手机了」,会清掉设备 key 重新配对)。
        keeper = asyncio.create_task(_keep_session(token))
        try:
            await _Mux(self._app, pipe, transport, token).run()
        finally:
            keeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await keeper
            await asyncio.to_thread(_close_session, token)


def _read_first(message: bytes, candidates: list[tuple[str, KeyPair]]) -> tuple[Knock, Responder] | None:
    """用候选的主机密钥逐把试着解握手第一条消息(一台电脑上开着远程访问的人通常只有一个)。"""
    for user_id, keys in candidates:
        responder = Responder(keys)
        try:
            payload = responder.read_message(message)
        except NoiseError:
            continue
        knock = Knock(
            user_id=user_id, device_key=host.encode_key(responder.remote_static), hello=Hello.parse(payload),
            code=pairing_code(keys.public, responder.remote_static),
        )
        return knock, responder
    return None


def _open_session(user_id: str, device_id: str) -> str:
    with unit_of_work() as db:
        host.touch_device(db, device_id)
        return mint_remote_session(db, user_id)


def _close_session(token: str) -> None:
    with unit_of_work() as db:
        revoke_session(db, token)


def _renew_session(token: str) -> bool:
    """把这条通道的远程会话往后续一次。会话已经被撤 / 过期删掉了就交回 False。"""
    with unit_of_work() as db:
        session = find_session(db, token)
        if session is None:
            return False
        renew_if_stale(db, session)
        return True


async def _keep_session(token: str) -> None:
    while True:
        await asyncio.sleep(REMOTE_SESSION_RENEW_SECONDS)
        if not await asyncio.to_thread(_renew_session, token):
            return


class Channels:
    """正连着的通道(两条路的都在这)。撤销设备时按设备 id 找到它、立刻断开。只在后端的事件循环里用。"""

    def __init__(self) -> None:
        self._open: set[Channel] = set()

    @contextlib.contextmanager
    def tracking(self, channel: Channel) -> Generator[Channel]:
        self._open.add(channel)
        try:
            yield channel
        finally:
            self._open.discard(channel)

    async def close_device(self, device_id: str) -> None:
        for channel in list(self._open):
            if channel.device_id == device_id:
                await channel.close(CLOSE_REVOKED)


class _Mux:
    """通道里的多路复用:按流号把帧拼成一条条 ASGI 请求,把响应切回帧。"""

    def __init__(self, app: AsgiApp, pipe: Pipe, transport: Transport, token: str) -> None:
        self._app = app
        self._pipe = pipe
        self._transport = transport
        self._token = token
        self._send_lock = asyncio.Lock()
        self._bodies: dict[int, asyncio.Queue[bytes | None]] = {}
        self._tasks: dict[int, asyncio.Task] = {}
        self._slots = asyncio.Semaphore(MAX_CONCURRENT_STREAMS)

    async def run(self) -> None:
        try:
            while True:
                message = await self._pipe.recv()
                try:
                    frame = Frame.decode(self._transport.decrypt(message))
                    self._accept(frame)
                except (NoiseError, FrameError):
                    await self._pipe.close(CLOSE_PROTOCOL)
                    return
        except PipeClosed:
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
            await self._pipe.send(self._transport.encrypt(frame.encode()))

    async def _dispatch(self, stream: int, head: dict, body: asyncio.Queue[bytes | None]) -> None:
        try:
            async with self._slots:
                await self._call_app(stream, head, body)
        except asyncio.CancelledError:
            raise
        except PipeClosed:
            pass
        except Exception:  # noqa: BLE001 —— 一条请求的意外不该拖垮整条通道;告诉设备这条流断了
            logger.exception("remote request on stream %d failed", stream)
            with contextlib.suppress(PipeClosed):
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
