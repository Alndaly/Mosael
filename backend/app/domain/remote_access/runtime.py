"""远程访问的常驻部分(ADR 0115 §2):每个开着远程访问的人一条到 Cloud 的控制连接,收到邀请就开一条通道。

**全在后端的事件循环里**(`start` 在 lifespan 里被调用,记下那个循环)。路由在线程池里改了开关,经 `ensure` /
`disconnect_device` 把事交回循环 —— 跨线程只有这两个入口。

控制连接每次连上之前先在 Cloud 上登记一遍主机(名字、公钥):重新登录 Cloud 换了设备令牌、Cloud 那边的登记被删掉,
下一次重连自己就补上。连不上就退避重试(1 秒起,最长 60 秒);Cloud 说令牌无效就停下,等用户重新登录。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections import defaultdict
from enum import StrEnum

import websockets
from websockets.exceptions import ConnectionClosed, InvalidStatus

from app.core import outbound_proxy
from app.core.unit_of_work import unit_of_work
from app.core.outbound_guard import Origin
from app.domain import cloud_binding
from app.domain.remote_access import host
from app.domain.remote_access.channel import CLOSE_REVOKED, AsgiApp, Channel, Invitation, cloud_websocket_url

logger = logging.getLogger(__name__)

_BACKOFF_START = 1.0
_BACKOFF_MAX = 60.0


class Connection(StrEnum):
    """控制连接此刻的样子,给设置页的那一行字用。"""

    OFF = "off"
    CONNECTING = "connecting"
    ONLINE = "online"
    #: Cloud 说设备令牌无效(在官网吊销了、或登出了):要重新登录 Cloud。
    SIGNED_OUT = "signed_out"


class _Runtime:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._app: AsgiApp | None = None
        self._supervisors: dict[str, asyncio.Task] = {}
        self._channels: dict[str, set[Channel]] = defaultdict(set)
        self._state: dict[str, Connection] = {}

    # ------------------------------------------------------------ 生命周期(在循环里调用)

    async def start(self, app: AsgiApp) -> None:
        self._loop = asyncio.get_running_loop()
        self._app = app
        user_ids = await asyncio.to_thread(_enabled_user_ids)
        for user_id in user_ids:
            self._ensure(user_id)
        if user_ids:
            logger.info("remote access: control connection(s) for %d user(s)", len(user_ids))

    async def stop(self) -> None:
        tasks = list(self._supervisors.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._supervisors.clear()

    # ------------------------------------------------------------ 线程安全的入口(路由调用)

    def ensure(self, user_id: str) -> None:
        """开关改了 / Cloud 重新登录了:按库里的现状开或关这个人的控制连接。"""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._ensure, user_id)

    def disconnect_device(self, device_id: str) -> None:
        """设备被撤销:它正连着的通道立刻断开(远程会话随通道关闭撤掉)。"""
        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(self._disconnect(device_id), self._loop)

    def connection(self, user_id: str) -> Connection:
        return self._state.get(user_id, Connection.OFF)

    # ------------------------------------------------------------ 循环里的实现

    def _ensure(self, user_id: str) -> None:
        running = self._supervisors.get(user_id)
        if running is not None and not running.done():
            running.cancel()  # 重来一遍:新开关、新令牌都从库里重新读
        self._supervisors[user_id] = asyncio.create_task(self._supervise(user_id))

    async def _disconnect(self, device_id: str) -> None:
        for channels in self._channels.values():
            for channel in list(channels):
                if channel.device_id == device_id:
                    await channel.close(CLOSE_REVOKED)

    async def _supervise(self, user_id: str) -> None:
        backoff = _BACKOFF_START
        try:
            while True:
                registration = await asyncio.to_thread(_registration, user_id)
                if registration is None:
                    await asyncio.to_thread(_unregister_quietly, user_id)
                    self._state[user_id] = Connection.OFF
                    return
                self._state[user_id] = Connection.CONNECTING
                try:
                    if not await asyncio.to_thread(_register, registration):
                        self._state[user_id] = Connection.SIGNED_OUT
                        return
                    await self._listen(user_id, registration)
                    backoff = _BACKOFF_START
                except (OSError, ConnectionClosed, InvalidStatus, TimeoutError, cloud_binding.CloudUnavailable) as error:
                    logger.info("remote access control connection dropped: %s", type(error).__name__)
                self._state[user_id] = Connection.CONNECTING
                await asyncio.sleep(backoff)
                backoff = min(_BACKOFF_MAX, backoff * 2)
        except asyncio.CancelledError:
            self._state[user_id] = Connection.OFF
            raise

    async def _listen(self, user_id: str, registration: host.Registration) -> None:
        url = cloud_websocket_url("/remote/host/control")
        headers = {"Authorization": f"Bearer {registration.device_token}"}
        with outbound_proxy.ticket(Origin.CONFIGURED) as issued:
            async with websockets.connect(url, additional_headers=headers, proxy=issued.url, open_timeout=15,
                                          ping_interval=20, compression=None) as control:
                self._state[user_id] = Connection.ONLINE
                async for message in control:
                    invitation = _invitation(message)
                    if invitation is not None:
                        asyncio.create_task(self._open(user_id, invitation, registration.device_token))

    async def _open(self, user_id: str, invitation: Invitation, device_token: str) -> None:
        assert self._app is not None
        channel = Channel(self._app, user_id, invitation)
        self._channels[user_id].add(channel)
        try:
            await channel.run(device_token)
        except (OSError, ConnectionClosed, InvalidStatus, TimeoutError) as error:
            logger.info("remote access channel ended: %s", type(error).__name__)
        except Exception:  # noqa: BLE001 —— 一条通道的意外只结束这一条
            logger.exception("remote access channel failed")
        finally:
            self._channels[user_id].discard(channel)


def _invitation(message: str | bytes) -> Invitation | None:
    try:
        value = json.loads(message)
    except ValueError:
        return None
    if not isinstance(value, dict) or value.get("type") != "connect" or not isinstance(value.get("session"), str):
        return None
    device = value.get("device") if isinstance(value.get("device"), dict) else {}
    return Invitation(session=value["session"], device_name=str(device.get("name") or "")[:80])


# ---------------------------------------------------------------- 同步的小用例(在线程里跑)

def _enabled_user_ids() -> list[str]:
    with unit_of_work() as db:
        return host.enabled_user_ids(db)


def _registration(user_id: str) -> host.Registration | None:
    with unit_of_work() as db:
        return host.registration(db, user_id)


def _register(registration: host.Registration) -> bool:
    """在 Cloud 上登记这台主机。令牌无效回 False(要重新登录 Cloud);别的失败抛出,交给退避重试。"""
    reply = cloud_binding.request_json(
        "PUT", "/remote/host", {"name": registration.name, "public_key": registration.public_key},
        device_token=registration.device_token,
    )
    if reply.status == 401:
        return False
    if reply.status >= 400:
        raise cloud_binding.CloudUnavailable(f"remote host registration answered {reply.status}")
    return True


def _unregister_quietly(user_id: str) -> None:
    """关掉远程访问时从 Cloud 上撤下登记。尽力而为:撤不掉也只是手机列表里多一台连不上的电脑。"""
    with unit_of_work() as db:
        login = cloud_binding.load_login(db, user_id)
        token = login.device_token if login else None
    if token is None:
        return
    with contextlib.suppress(cloud_binding.CloudUnavailable, cloud_binding.CloudBindingError):
        cloud_binding.request_json("DELETE", "/remote/host", device_token=token)


runtime = _Runtime()
