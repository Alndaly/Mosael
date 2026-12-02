"""局域网直连那条路(ADR 0115 §4–§5):同一个 Wi‑Fi(或同一个 tailnet)里,手机不经 Cloud 直接连这台电脑。

- **只在有人打开远程访问时监听**,只接受路径 `/remote` 上的 WebSocket,之后只认 Noise 握手 —— 这个口上没有明文 HTTP。
- **谁能进来**:局域网里谁都能敲门,所以这里**从不在桌面上弹「允许」**(那会让同一 Wi‑Fi 的任何人刷屏):
  只放行已经允许过的公钥,或者带着桌面二维码里那串一次性口令的新设备(`pairing.py`)。其余一律 4403。
- **怎么被找到**:Bonjour 宣告 `_mosael._tcp`,TXT 里带主机公钥(`pk`,手机按公钥认自己那台)和 `ip:端口`(`a`,手机直接连,
  不再走一遍服务解析 —— 本机的 mDNS 守护进程只在回环网卡上看得到这条服务,解析在那儿会卡住,实测);同时把地址报给 Cloud 的
  主机目录、编进二维码。地址变了(换网络、DHCP 续租)由每分钟一次的巡检补上。
"""

from __future__ import annotations

import asyncio
import contextlib
import http
import ipaddress
import logging
import socket
from typing import Protocol

import ifaddr
import zeroconf
from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.http11 import Request, Response
from zeroconf.asyncio import AsyncZeroconf

from app.core.config import settings
from app.core.noise import KeyPair
from app.core.unit_of_work import unit_of_work
from app.domain.remote_access import host, pairing
from app.domain.remote_access.channel import CLOSE_DENIED, SOCKET_MAX_SIZE, AsgiApp, Channel, Channels, Knock, Refused

logger = logging.getLogger(__name__)

#: 手机连的路径。别的路径一律 404 —— 这个口不是网站。
LAN_PATH = "/remote"
SERVICE_TYPE = "_mosael._tcp.local."
#: 报给手机的地址最多几条(一台电脑的网卡、虚拟网卡加起来通常不超过这个数)。
MAX_ADDRESSES = 8
#: 多久巡检一次本机地址。
ADDRESS_CHECK_SECONDS = 60.0


def local_addresses() -> list[str]:
    """本机能被同网段设备连到的 IPv4:去掉回环和链路本地(169.254),tailnet 的 100.64/10 照样算 —— 那也是「同一个网」。"""
    found: list[str] = []
    for adapter in ifaddr.get_adapters():
        for ip in adapter.ips:
            if not ip.is_IPv4:
                continue
            address = ipaddress.IPv4Address(ip.ip)
            if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
                continue
            if str(address) not in found:
                found.append(str(address))
    return found[:MAX_ADDRESSES]


class LanGate:
    """局域网这条路的放行规则:找本机所有开着远程访问的主机;认得的公钥放行,带着有效扫码口令的记下放行,其余拒绝。"""

    def candidates(self) -> list[tuple[str, KeyPair]]:
        with unit_of_work() as db:
            return [(row.user_id, host.host_keys(row)) for row in host.enabled_hosts(db)]

    async def admit(self, knock: Knock) -> str:
        known = await asyncio.to_thread(_known_device, knock.user_id, knock.device_key)
        if known is not None:
            return known
        secret = knock.hello.pair_secret
        if secret is not None and pairing.redeem(knock.user_id, secret):
            return await asyncio.to_thread(_remember, knock.user_id, knock.device_key, knock.hello.name)
        raise Refused(CLOSE_DENIED)


def _known_device(user_id: str, device_key: str) -> str | None:
    with unit_of_work() as db:
        device = host.device_by_key(db, user_id, device_key)
        return device.id if device else None


def _remember(user_id: str, device_key: str, name: str) -> str:
    with unit_of_work() as db:
        return host.approve_device(db, user_id, name=name, public_key=device_key).id


# ---------------------------------------------------------------- 被找到:Bonjour

class Advertiser(Protocol):
    """在本网段宣告「这几台主机在这个口上」。真实现是 Bonjour;测试换成记录下来的假实现,不往网里发组播。"""

    async def publish(self, public_keys: list[str], addresses: list[str], port: int) -> None: ...

    async def close(self) -> None: ...


class BonjourAdvertiser:
    """每台主机(每把主机公钥)一条 `_mosael._tcp` 服务,TXT 里带协议版本 `v`、`pk`(base64url 公钥)和 `a`(逗号分隔的 `ip:端口`)。

    组播发不出去(没有网卡、被系统拦了)只记一条日志:手机还有 Cloud 登记的地址和二维码里的地址可用。
    """

    def __init__(self) -> None:
        self._zeroconf: AsyncZeroconf | None = None
        self._services: dict[str, zeroconf.ServiceInfo] = {}

    async def publish(self, public_keys: list[str], addresses: list[str], port: int) -> None:
        try:
            if self._zeroconf is None:
                self._zeroconf = AsyncZeroconf(ip_version=zeroconf.IPVersion.V4Only)
            wanted = {key: _service_info(key, addresses, port) for key in public_keys}
            for key in list(self._services):
                if key not in wanted:
                    await self._zeroconf.async_unregister_service(self._services.pop(key))
            for key, info in wanted.items():
                current = self._services.get(key)
                if current is None:
                    await self._zeroconf.async_register_service(info, allow_name_change=True)
                elif current.addresses != info.addresses or current.port != info.port:
                    await self._zeroconf.async_update_service(info)
                self._services[key] = info
        except (OSError, zeroconf.Error) as error:
            logger.warning("remote access: Bonjour advertising failed (%s); LAN discovery falls back to known addresses", error)

    async def close(self) -> None:
        if self._zeroconf is None:
            return
        with contextlib.suppress(OSError, zeroconf.Error):
            await self._zeroconf.async_unregister_all_services()
            await self._zeroconf.async_close()
        self._zeroconf = None
        self._services.clear()


def _service_info(public_key: str, addresses: list[str], port: int) -> zeroconf.ServiceInfo:
    label = f"mosael-{public_key[:8].lower().replace('_', '-')}"
    return zeroconf.ServiceInfo(
        SERVICE_TYPE, f"{label}.{SERVICE_TYPE}", port=port, server=f"{label}.local.",
        addresses=[socket.inet_aton(address) for address in addresses],
        properties={"v": "1", "pk": public_key, "a": ",".join(f"{address}:{port}" for address in addresses)},
    )


# ---------------------------------------------------------------- 监听

class LanListener:
    """局域网口的整个生命周期:有开着的主机就监听并宣告,一台都没有就关掉。只在后端的事件循环里用。"""

    def __init__(self, app: AsgiApp, channels: Channels, advertiser: Advertiser | None = None) -> None:
        self._app = app
        self._channels = channels
        self._advertiser = advertiser or BonjourAdvertiser()
        self._server: Server | None = None
        self._public_keys: list[str] = []
        self._addresses: list[str] = []
        self._watch: asyncio.Task | None = None

    @property
    def port(self) -> int | None:
        if self._server is None:
            return None
        return self._server.sockets[0].getsockname()[1]

    def endpoints(self) -> list[str]:
        """手机能试的 `ip:端口`;没在监听就是空的。"""
        port = self.port
        return [f"{address}:{port}" for address in self._addresses] if port is not None else []

    async def sync(self, public_keys: list[str]) -> None:
        """按此刻开着远程访问的主机开、关、改宣告。"""
        self._public_keys = public_keys
        if not public_keys:
            await self.stop()
            return
        if self._server is None:
            self._server = await self._listen()
            self._watch = asyncio.create_task(self._watch_addresses())
            logger.info("remote access: LAN listener on port %d", self.port)
        self._addresses = await asyncio.to_thread(local_addresses)
        await self._advertiser.publish(self._public_keys, self._addresses, self.port or 0)

    async def stop(self) -> None:
        if self._watch is not None:
            self._watch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch
            self._watch = None
        await self._advertiser.close()
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
        self._addresses = []

    async def _listen(self) -> Server:
        options = dict(
            process_request=_only_remote_path, max_size=SOCKET_MAX_SIZE, compression=None, ping_interval=20,
            server_header=None,
        )
        try:
            return await serve(self._handle, "0.0.0.0", settings.remote_lan_port, **options)
        except OSError as error:
            logger.info("remote access: port %d unavailable (%s), using a system-assigned port",
                        settings.remote_lan_port, error)
            return await serve(self._handle, "0.0.0.0", 0, **options)

    async def _handle(self, connection: ServerConnection) -> None:
        with self._channels.tracking(Channel(self._app, connection, LanGate())) as channel:
            try:
                await channel.serve()
            except Exception:  # noqa: BLE001 —— 一条通道的意外只结束这一条
                logger.exception("remote access LAN channel failed")

    async def _watch_addresses(self) -> None:
        while True:
            await asyncio.sleep(ADDRESS_CHECK_SECONDS)
            addresses = await asyncio.to_thread(local_addresses)
            if addresses != self._addresses:
                self._addresses = addresses
                await self._advertiser.publish(self._public_keys, addresses, self.port or 0)


def _only_remote_path(connection: ServerConnection, request: Request) -> Response | None:
    if request.path != LAN_PATH:
        return connection.respond(http.HTTPStatus.NOT_FOUND, "")
    return None
