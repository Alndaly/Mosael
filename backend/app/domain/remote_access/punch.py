"""打洞直连那条路(ADR 0115 第 5 步):不在同一个网里时,经 Cloud 交换一次地址,打通一个 UDP 洞,在上面跑 QUIC。

**一个 UDP 口三件事**(按数据报的第一个字节分,RFC 7983):
- STUN 回复 → 交给正在等的那次询问(`stun.py`)。必须从这个口自己问:NAT 给这个口开的映射才是要报给手机的公网地址;
- QUIC 包 → aioquic 的服务端;
- 其余(对面的打洞包、噪声)→ 丢掉。

**一次打洞**(`PunchPort.answer`,控制通道上收到 `punch` 时):重新问一次 STUN(顺便续上 NAT 映射)→ 把自己的候选
(公网地址 + 局域网地址)交回去 → 每 100 毫秒朝手机的每个候选发一个打洞包,发 3 秒:在自己的 NAT 上给它开门。
手机从同一个口朝这些候选起 QUIC,它的 Initial 重发在它那头的 NAT 上开门;两扇门都开了,握手就过来了。

**两个地址族各一个口,同一个端口号**:IPv4 口走上面那套(STUN 问公网地址、穿 NAT);IPv6 口直接报本机的公网 IPv6 ——
两头都有 IPv6 时中间没有地址转换,只有路由器上的有状态防火墙,同样的「先朝对面发一个包」就能开门。
防火墙的门是按「本机哪个地址 ↔ 对面哪个地址」开的,而一张网卡上常挂着好几个公网 IPv6(一个固定的、几个轮换的临时地址),
打洞包只会从系统挑的那一个出去 —— 所以**只报系统朝手机发包时会用的那个源地址**(`ipv6_source_toward`),
报了别的,手机朝它连,包就挡在路由器上(实测:报三个时手机连到了没开门的那个,一个包也进不来)。
手机运营商的 IPv4 NAT 常是每连一个新目标换一个端口的那种(实测中国移动 5G:5854 → 5855),碰上家里只认端口的路由器就打不通;
IPv6 这条路不经过它。候选地址 IPv4 写 `ip:端口`,IPv6 写 `[ip]:端口`。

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
    """候选地址 → (ip, 端口);形状不对回 None。IPv4 写 `ip:端口`,IPv6 写 `[ip]:端口`(和 URL 里的写法一样)。"""
    if not isinstance(text, str):
        return None
    address, _, port = text.rpartition(":")
    if address.startswith("[") and address.endswith("]"):
        address = address[1:-1]
    try:
        ip = ipaddress.ip_address(address)
        number = int(port)
    except ValueError:
        return None
    if not 0 < number < 65536 or ip.is_unspecified or ip.is_multicast:
        return None
    return str(ip), number


def format_candidate(ip: str, port: int) -> str:
    """`parse_candidate` 的反面:IPv6 加方括号。"""
    return f"[{ip}]:{port}" if ":" in ip else f"{ip}:{port}"


def ipv6_source_toward(destination: str) -> str | None:
    """系统朝 `destination` 发 IPv6 包时用哪个本机地址;不是公网地址(链路本地、ULA —— 包括 tailnet 的 fd7a:: —— 都不算)、
    或者根本没有去那儿的路,回 None。

    UDP 的 `connect` 不发包,只让系统选好路由和源地址;`getsockname` 读出来的就是打洞包会从哪个地址出去。
    """
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect((destination, 9))
        except OSError:
            return None
        source = ipaddress.IPv6Address(probe.getsockname()[0].split("%", 1)[0])
    return str(source) if source.is_global else None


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
        #: 一个地址族一个口(`AF_INET` / `AF_INET6`),同一个端口号。没有 IPv6 的机器上只有 IPv4 那个。
        self._endpoints: dict[socket.AddressFamily, _Endpoint] = {}
        self._stun_waiting: dict[bytes, asyncio.Future[str | None]] = {}
        #: 正在跑的通道和打洞:留着引用(不被回收),关口时一起收掉。
        self._tasks: set[asyncio.Task] = set()
        self._served: set[_HostProtocol] = set()

    async def sync(self, enabled: bool) -> None:
        if enabled and not self._endpoints:
            self._endpoints = await self._open()
            logger.info("remote access: punch port on UDP %s",
                        ", ".join(f"{family.name} {endpoint.port}" for family, endpoint in self._endpoints.items()))
        elif not enabled:
            await self.stop()

    async def stop(self) -> None:
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for endpoint in self._endpoints.values():
            endpoint.close()
        self._endpoints = {}
        self._served.clear()

    async def answer(self, stun_address: str | None, device_candidates: list[str]) -> list[str]:
        """一次打洞:交回自己的候选,并开始朝手机的候选发打洞包。口没开着回空的(手机就去走中转)。

        自己的候选按「从外面最可能连得进来」排:STUN 问出的 IPv4 公网地址、公网 IPv6、局域网 IPv4。
        公网 IPv6 只报朝手机发包时的源地址(手机没报 IPv6 就不报):门只在那个地址上开。
        手机的候选按地址族分给两个口,各从各的口发打洞包 —— 门是按「这个口 ↔ 那个地址」开的。
        """
        if not self._endpoints:
            return []
        v4 = self._endpoints.get(socket.AF_INET)
        v6 = self._endpoints.get(socket.AF_INET6)
        targets: list[tuple[_Endpoint, tuple[str, int]]] = []
        for candidate in device_candidates[:MAX_CANDIDATES]:
            parsed = parse_candidate(candidate)
            if parsed is None or not _may_punch(parsed[0]):
                continue
            endpoint = v6 if ":" in parsed[0] else v4
            if endpoint is not None:
                targets.append((endpoint, parsed))

        mine: list[str] = []
        if v4 is not None and stun_address and (reflexive := await self._reflexive(v4, stun_address)):
            mine.append(reflexive)
        if v6 is not None:
            phone_v6 = [address for endpoint, (address, _) in targets if endpoint is v6]
            sources = await asyncio.gather(*(asyncio.to_thread(ipv6_source_toward, address) for address in phone_v6))
            mine += [format_candidate(source, v6.port) for source in sources if source]
        if v4 is not None:
            mine += [f"{ip}:{v4.port}" for ip in await asyncio.to_thread(local_addresses)]
        if targets:
            self._keep(asyncio.create_task(self._punch(targets)))
        return list(dict.fromkeys(mine))[:MAX_CANDIDATES]

    # ------------------------------------------------------------ 内部

    async def _open(self) -> dict[socket.AddressFamily, _Endpoint]:
        """开 IPv4 口(配置的端口,被占了就让系统挑),再在同一个端口号上开 IPv6 口;开不了 IPv6 就只有 IPv4。"""
        configuration = QuicConfiguration(is_client=False, alpn_protocols=[ALPN], idle_timeout=IDLE_TIMEOUT_SECONDS)
        configuration.certificate, configuration.private_key = _self_signed()
        loop = asyncio.get_running_loop()

        def endpoint() -> _Endpoint:
            return _Endpoint(configuration=configuration, on_stream=self._on_stream, on_stun=self._on_stun)

        try:
            _transport, v4 = await loop.create_datagram_endpoint(
                endpoint, local_addr=("0.0.0.0", settings.remote_punch_port))
        except OSError as error:
            logger.info("remote access: UDP port %d unavailable (%s), using a system-assigned port",
                        settings.remote_punch_port, error)
            _transport, v4 = await loop.create_datagram_endpoint(endpoint, local_addr=("0.0.0.0", 0))
        endpoints: dict[socket.AddressFamily, _Endpoint] = {socket.AF_INET: v4}
        try:
            _transport, endpoints[socket.AF_INET6] = await loop.create_datagram_endpoint(
                endpoint, sock=_ipv6_only_socket(v4.port))
        except OSError as error:
            logger.info("remote access: no IPv6 punch port (%s)", error)
        return endpoints

    async def _reflexive(self, endpoint: _Endpoint, stun_address: str) -> str | None:
        """从 IPv4 打洞口问一次 STUN:外面看到的这个口是哪个 `ip:端口`。问不到回 None(只报本机地址)。"""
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

    async def _punch(self, targets: list[tuple[_Endpoint, tuple[str, int]]]) -> None:
        for _ in range(round(PUNCH_SECONDS / PUNCH_INTERVAL_SECONDS)):
            for endpoint, target in targets:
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


def _ipv6_only_socket(port: int) -> socket.socket:
    """只收 IPv6 的 UDP 口(`IPV6_V6ONLY`):和同端口号的 IPv4 口并排开,不抢它的包。端口被占就让系统挑。"""
    sock = socket.socket(socket.AF_INET6, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try:
            sock.bind(("::", port))
        except OSError:
            sock.bind(("::", 0))
    except OSError:
        sock.close()
        raise
    sock.setblocking(False)
    return sock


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
