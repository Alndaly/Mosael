"""打洞直连那条路(ADR 0115 第 5 步):不在同一个网里时,经 Cloud 交换一次地址,打通一个 UDP 洞,在上面跑 QUIC。

**一个 UDP 口三件事**(按数据报的第一个字节分,RFC 7983):
- STUN 回复 → 交给正在等的那次询问(`stun.py`)。必须从这个口自己问:NAT 给这个口开的映射才是要报给手机的公网地址;
- QUIC 包 → aioquic 的服务端;
- 其余(对面的打洞包、噪声)→ 丢掉。

**一次打洞**(`PunchPort.answer`,控制通道上收到 `punch` 时):重新问一次 STUN(顺便续上 NAT 映射)→ 把自己的候选
(公网地址 + 局域网地址)交回去 → 每 100 毫秒朝手机的每个候选发一个打洞包,发 3 秒:在自己的 NAT 上给它开门。
手机从同一个口朝这些候选起 QUIC,它的 Initial 重发在它那头的 NAT 上开门;两扇门都开了,握手就过来了。

**QUIC 上的东西**:手机开的第一条双向流,里面一条接一条 `[长度 2 字节][Noise 消息]`(`QuicPipe`),和 WebSocket 里的一帧一一对应,
之后交给同一个 `Channel`。证书每次启动现生成、自签,手机不验 —— 两头是谁由 Noise 认。谁能进来:`DirectGate`(从不弹「允许」)。

**往哪儿发打洞包**:地址是手机经 Cloud 报来的,和「部署配的服务回给我们的地址」同一级(`Origin.CONFIGURED`):
桌面版照发,多人共用的部署只发公网地址 —— 不让同账号的一台设备借主机往它所在的内网喷包。
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import ipaddress
import logging
import socket
from functools import partial

from aioquic.asyncio.protocol import QuicConnectionProtocol
from aioquic.asyncio.server import QuicServer
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.connection import QuicConnection
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.core import outbound_guard, stun
from app.core.config import settings
from app.core.outbound_guard import Origin
from app.domain.remote_access.channel import AsgiApp, Channel, Channels
from app.domain.remote_access.direct import DirectGate
from app.domain.remote_access.lan import local_addresses
from app.domain.remote_access.pipe import PipeClosed

logger = logging.getLogger(__name__)

ALPN = "mosael-remote/1"
#: 打洞包:第一个字节 0、不带 STUN 魔数,两头都认得出「这不是 STUN 也不是 QUIC」直接丢掉。
PUNCH_PACKET = b"\x00\x00mosael-punch"
PUNCH_INTERVAL_SECONDS = 0.1
PUNCH_SECONDS = 3.0
#: 一次 STUN 询问最多等这么久(分两次发,丢一个包还有第二次)。
STUN_TIMEOUT_SECONDS = 0.8
#: 一方最多报几个候选。
MAX_CANDIDATES = 8
#: 没有任何包来往这么久就断开(手机每 15 秒一个保活)。
IDLE_TIMEOUT_SECONDS = 60.0
#: 关掉一条流之后,多等这一会儿再关整条连接:让关闭码和最后几帧送到对面。
CLOSE_GRACE_SECONDS = 1.0
_LENGTH_BYTES = 2


def parse_candidate(text: object) -> tuple[str, int] | None:
    """`ip:端口`(IPv4)→ (ip, 端口);形状不对回 None。"""
    if not isinstance(text, str):
        return None
    address, _, port = text.rpartition(":")
    try:
        ip = ipaddress.IPv4Address(address)
        number = int(port)
    except ValueError:
        return None
    if not 0 < number < 65536 or ip.is_unspecified or ip.is_multicast:
        return None
    return str(ip), number


def _may_punch(address: str) -> bool:
    if not outbound_guard.checks(Origin.CONFIGURED):
        return True
    return outbound_guard.blocked_reason(ipaddress.ip_address(address)) is None


# ---------------------------------------------------------------- QUIC 流 → 管子

class QuicPipe:
    """一条 QUIC 双向流上的消息:`[长度 2 字节大端][消息]`;长度 0 后面跟 2 字节关闭码,表示对面带着这个码关了。"""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader = reader
        self._writer = writer
        self._closed = False

    async def recv(self) -> bytes:
        try:
            length = int.from_bytes(await self._reader.readexactly(_LENGTH_BYTES), "big")
            if length == 0:
                raise PipeClosed  # 对面的关闭码只对手机有用;主机这头知道「走了」就够了
            return await self._reader.readexactly(length)
        except (asyncio.IncompleteReadError, ConnectionError) as error:
            raise PipeClosed from error

    async def send(self, message: bytes) -> None:
        if self._closed or self._writer.is_closing():
            raise PipeClosed
        try:
            self._writer.write(len(message).to_bytes(_LENGTH_BYTES, "big") + message)
            await self._writer.drain()
        except ConnectionError as error:
            raise PipeClosed from error

    async def close(self, code: int) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(ConnectionError, RuntimeError):
            self._writer.write(bytes(_LENGTH_BYTES) + code.to_bytes(2, "big"))
            self._writer.write_eof()
            await self._writer.drain()


# ---------------------------------------------------------------- 一个口三件事

class _HostProtocol(QuicConnectionProtocol):
    """一条 QUIC 连接。对面开的流交给 `on_stream`(带上这条连接,好在通道结束时关掉它)。"""

    def __init__(self, quic: QuicConnection, stream_handler: object = None, *, on_stream) -> None:
        super().__init__(quic, stream_handler=lambda reader, writer: on_stream(self, reader, writer))


class _Endpoint(QuicServer):
    """打洞口上的数据报分拣:STUN 回复、QUIC 包、其余丢掉。"""

    def __init__(self, *, configuration: QuicConfiguration, on_stream, on_stun) -> None:
        super().__init__(configuration=configuration, create_protocol=partial(_HostProtocol, on_stream=on_stream))
        self._on_stun = on_stun

    def datagram_received(self, data: bytes | str, addr: tuple) -> None:
        if not isinstance(data, bytes) or not data:
            return
        if stun.is_stun(data):
            self._on_stun(data)
        elif data[0] & 0x40:
            super().datagram_received(data, addr)

    def send_to(self, data: bytes, address: tuple[str, int]) -> None:
        if self._transport is not None:
            self._transport.sendto(data, address)

    @property
    def port(self) -> int:
        assert self._transport is not None
        return self._transport.get_extra_info("sockname")[1]


class PunchPort:
    """打洞口的整个生命周期:有人开着远程访问就开,一个都没有就关。只在后端的事件循环里用。"""

    def __init__(self, app: AsgiApp, channels: Channels) -> None:
        self._app = app
        self._channels = channels
        self._endpoint: _Endpoint | None = None
        self._stun_waiting: dict[bytes, asyncio.Future[str | None]] = {}
        #: 正在跑的通道和打洞:留着引用(不被回收),关口时一起收掉。
        self._tasks: set[asyncio.Task] = set()
        self._served: set[_HostProtocol] = set()

    @property
    def port(self) -> int | None:
        return self._endpoint.port if self._endpoint is not None else None

    async def sync(self, enabled: bool) -> None:
        if enabled and self._endpoint is None:
            self._endpoint = await self._open()
            logger.info("remote access: punch port on UDP %d", self._endpoint.port)
        elif not enabled:
            await self.stop()

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._endpoint is not None:
            self._endpoint.close()
            self._endpoint = None
        self._served.clear()

    async def answer(self, stun_address: str | None, device_candidates: list[str]) -> list[str]:
        """一次打洞:交回自己的候选,并开始朝手机的候选发打洞包。口没开着回空的(手机就去走中转)。"""
        endpoint = self._endpoint
        if endpoint is None:
            return []
        reflexive = await self._reflexive(endpoint, stun_address) if stun_address else None
        port = endpoint.port
        mine = ([reflexive] if reflexive else []) + [f"{ip}:{port}" for ip in await asyncio.to_thread(local_addresses)]
        targets = [
            parsed for candidate in device_candidates[:MAX_CANDIDATES]
            if (parsed := parse_candidate(candidate)) is not None and _may_punch(parsed[0])
        ]
        if targets:
            self._keep(asyncio.create_task(self._punch(endpoint, targets)))
        return list(dict.fromkeys(mine))[:MAX_CANDIDATES]

    # ------------------------------------------------------------ 内部

    async def _open(self) -> _Endpoint:
        configuration = QuicConfiguration(is_client=False, alpn_protocols=[ALPN], idle_timeout=IDLE_TIMEOUT_SECONDS)
        configuration.certificate, configuration.private_key = _self_signed()
        loop = asyncio.get_running_loop()

        def endpoint() -> _Endpoint:
            return _Endpoint(configuration=configuration, on_stream=self._on_stream, on_stun=self._on_stun)

        try:
            _transport, protocol = await loop.create_datagram_endpoint(
                endpoint, local_addr=("0.0.0.0", settings.remote_punch_port))
        except OSError as error:
            logger.info("remote access: UDP port %d unavailable (%s), using a system-assigned port",
                        settings.remote_punch_port, error)
            _transport, protocol = await loop.create_datagram_endpoint(endpoint, local_addr=("0.0.0.0", 0))
        return protocol

    async def _reflexive(self, endpoint: _Endpoint, stun_address: str) -> str | None:
        """从打洞口问一次 STUN:外面看到的这个口是哪个 `ip:端口`。问不到回 None(只报局域网地址)。"""
        host, _, port = stun_address.rpartition(":")
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, int(port), family=socket.AF_INET, type=socket.SOCK_DGRAM)
        except (OSError, ValueError):
            return None
        if not infos:
            return None
        target = infos[0][4][:2]
        transaction, request = stun.binding_request()
        answer: asyncio.Future[str | None] = loop.create_future()
        self._stun_waiting[transaction] = answer
        try:
            for _ in range(2):
                endpoint.send_to(request, target)
                with contextlib.suppress(TimeoutError):
                    return await asyncio.wait_for(asyncio.shield(answer), STUN_TIMEOUT_SECONDS / 2)
            return None
        finally:
            self._stun_waiting.pop(transaction, None)

    def _on_stun(self, datagram: bytes) -> None:
        waiting = self._stun_waiting.get(stun.transaction_of(datagram))
        if waiting is not None and not waiting.done():
            waiting.set_result(stun.mapped_address(datagram))

    async def _punch(self, endpoint: _Endpoint, targets: list[tuple[str, int]]) -> None:
        for _ in range(round(PUNCH_SECONDS / PUNCH_INTERVAL_SECONDS)):
            for target in targets:
                endpoint.send_to(PUNCH_PACKET, target)
            await asyncio.sleep(PUNCH_INTERVAL_SECONDS)

    def _on_stream(self, protocol: _HostProtocol, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """一条连接只认对面开的第一条双向流;别的流不理。"""
        if protocol in self._served or not writer.can_write_eof():
            return
        self._served.add(protocol)
        self._keep(asyncio.create_task(self._serve(protocol, QuicPipe(reader, writer))))

    async def _serve(self, protocol: _HostProtocol, pipe: QuicPipe) -> None:
        try:
            with self._channels.tracking(Channel(self._app, pipe, DirectGate())) as channel:
                await channel.serve()
        except Exception:  # noqa: BLE001 —— 一条通道的意外只结束这一条
            logger.exception("remote access punched channel failed")
        finally:
            self._served.discard(protocol)
            asyncio.get_running_loop().call_later(CLOSE_GRACE_SECONDS, protocol.close)

    def _keep(self, task: asyncio.Task) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


def _self_signed() -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    """QUIC 要一张证书;两头是谁由里面的 Noise 认,所以这张只是自签的、每次启动现生成的。"""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "mosael-host")])
    now = datetime.datetime.now(datetime.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=365))
        .sign(key, hashes.SHA256())
    )
    return certificate, key
