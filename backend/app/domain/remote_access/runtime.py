"""远程访问的常驻部分(ADR 0115 §2、§4):局域网口、打洞口,以及每个开着远程访问、登录着 Cloud 的人一条到 Cloud 的控制连接。

- 局域网口(`lan.LanListener`)和打洞口(`punch.PunchPort`):本机有一个人开着远程访问就开;
- 控制连接:收到 `connect` 就应邀接上中转(`relay.serve_invitation`),收到 `punch` 就交回打洞口的候选地址并开始打洞;
- 几条路上的通道都记在同一个 `Channels` 里,撤销设备时按设备 id 断开;
- 任务、确认卡、智能体回复的变化(`notify`)经控制连接报给 Cloud,Cloud 推给同账号的手机(ADR 0115 §7、ADR 0121)。

**全在后端的事件循环里**(`start` 在 lifespan 里被调用,记下那个循环)。路由在线程池里改了开关,经 `ensure` /
`disconnect_device` 把事交回循环 —— 跨线程只有这两个入口;`lan_endpoints` 只读一份不可变的快照。

控制连接每次连上之前先在 Cloud 上登记一遍主机(名字、公钥):重新登录 Cloud 换了设备令牌、Cloud 那边的登记被删掉,
下一次重连自己就补上。连不上就退避重试(1 秒起,最长 60 秒);Cloud 说令牌无效就停下,等用户重新登录。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Callable
from enum import StrEnum

import websockets
from websockets.exceptions import ConnectionClosed, InvalidStatus

from app.core import outbound_proxy
from app.core.unit_of_work import unit_of_work
from app.core.outbound_guard import Origin
from app.domain import cloud_binding
from app.domain.remote_access import host, notify
from app.domain.remote_access.channel import AsgiApp, Channels
from app.domain.remote_access.lan import Advertiser, LanListener
from app.domain.remote_access.punch import MAX_CANDIDATES, PunchPort
from app.domain.remote_access.relay import Invitation, cloud_websocket_url, serve_invitation

logger = logging.getLogger(__name__)

_BACKOFF_START = 1.0
_BACKOFF_MAX = 60.0
#: 进度事件的节流:进度至少涨这么多、离上一条至少这么久才再报一条(状态变了不受限)。
#: 实时活动的远程更新有预算,报得太勤 Apple 会悄悄丢掉。
PROGRESS_STEP = 0.1
PROGRESS_INTERVAL_SECONDS = 10.0
#: 新开的确认卡等这么久再看一眼:被自动放行(同会话允许、自动驾驶)的卡这时已经不是待批了,不去打扰人。
CONFIRMATION_GRACE_SECONDS = 5.0
#: 一轮对话跑了至少这么久才推回复(ADR 0121 §3、待拍板 3):坐在电脑前一问一答的那几轮不打扰手机。出错的轮次总是推。
REPLY_MIN_SECONDS = 20.0
#: 节流记录最多留这么多条(结束的任务也留着,挡住重复的「做完了」),满了丢掉最旧的一半。
_MARKS_KEPT = 1000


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
        self._channels = Channels()
        self._lan: LanListener | None = None
        self._punch: PunchPort | None = None
        #: 局域网口此刻的 `ip:端口`(循环里写、路由线程里读;整份替换,不原地改)。
        self._lan_endpoints: tuple[str, ...] = ()
        #: 两次开关挨得很近时,别让两次同步同时去开、关这两个口。
        self._ports_lock = asyncio.Lock()
        self._state: dict[str, Connection] = {}
        #: 在线的控制连接(按本地用户)。flush 钩子在别的线程里只读「谁在线」,整份替换,不原地改。
        self._controls: dict[str, websockets.ClientConnection] = {}
        #: 每个任务上一条报出去的 (状态, 进度, 时刻):给进度节流,也挡住结束之后的重复通知。
        self._job_marks: dict[str, tuple[str, float, float]] = {}
        #: 每段对话上一条推出去的回复(消息 id):会话被重复拨回 idle 时不推第二遍。
        self._replied: dict[str, str] = {}

    # ------------------------------------------------------------ 生命周期(在循环里调用)

    async def start(self, app: AsgiApp, *, advertiser: Advertiser | None = None) -> None:
        """`advertiser` 只给测试换掉 Bonjour(不往网里发组播)。"""
        self._loop = asyncio.get_running_loop()
        self._app = app
        self._lan = LanListener(app, self._channels, advertiser)
        self._punch = PunchPort(app, self._channels)
        notify.install(self)
        await self._sync_ports()
        user_ids = await asyncio.to_thread(_cloud_host_user_ids)
        for user_id in user_ids:
            self._supervise_cloud(user_id)
        if user_ids:
            logger.info("remote access: control connection(s) for %d user(s)", len(user_ids))

    async def stop(self) -> None:
        notify.uninstall()
        tasks = list(self._supervisors.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._supervisors.clear()
        if self._lan is not None:
            await self._lan.stop()
            self._lan = None
            self._lan_endpoints = ()
        if self._punch is not None:
            await self._punch.stop()
            self._punch = None
        self._loop = None

    # ------------------------------------------------------------ 线程安全的入口(路由调用)

    def ensure(self, user_id: str) -> None:
        """开关改了 / Cloud 重新登录了:按库里的现状开或关局域网口、这个人的控制连接。"""
        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(self._ensure(user_id), self._loop)

    def disconnect_device(self, device_id: str) -> None:
        """设备被撤销:它正连着的通道立刻断开(远程会话随通道关闭撤掉)。"""
        if self._loop is not None:
            asyncio.run_coroutine_threadsafe(self._disconnect(device_id), self._loop)

    def connection(self, user_id: str) -> Connection:
        return self._state.get(user_id, Connection.OFF)

    def is_online(self, user_id: str) -> bool:
        """这个人的控制连接在线吗(flush 钩子用它挑要报的任务;在线才有手机能收到推送)。"""
        return user_id in self._controls

    def report(self, changes: notify.Changes) -> None:
        """提交之后报上来的任务 / 确认卡 / 对话变化(任意线程)。"""
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._report, changes)

    def lan_endpoints(self) -> list[str]:
        """局域网口此刻能被连到的 `ip:端口`(编进二维码、给设置页看);没在监听是空的。"""
        return list(self._lan_endpoints)

    # ------------------------------------------------------------ 循环里的实现

    async def _ensure(self, user_id: str) -> None:
        await self._sync_ports()
        self._supervise_cloud(user_id)

    async def _sync_ports(self) -> None:
        assert self._lan is not None and self._punch is not None
        async with self._ports_lock:
            public_keys = await asyncio.to_thread(_enabled_public_keys)
            await self._lan.sync(public_keys)
            await self._punch.sync(bool(public_keys))
            self._lan_endpoints = tuple(self._lan.endpoints())

    def _supervise_cloud(self, user_id: str) -> None:
        running = self._supervisors.get(user_id)
        if running is not None and not running.done():
            running.cancel()  # 重来一遍:新开关、新令牌都从库里重新读
        self._supervisors[user_id] = asyncio.create_task(self._supervise(user_id))

    async def _disconnect(self, device_id: str) -> None:
        await self._channels.close_device(device_id)

    def _report(self, changes: notify.Changes) -> None:
        for change in changes.jobs:
            if not self._worth_reporting(change):
                continue
            event = notify.job_event(change)
            if "alert" in event["job"]:
                asyncio.create_task(self._send_sealed(change.user_id, event, lambda change=change: notify.sealed_job(change)))
            else:
                asyncio.create_task(self._send(change.user_id, event))
        for card in changes.cards:
            asyncio.create_task(self._confirm_later(card))
        for turn in changes.turns:
            asyncio.create_task(self._reply(turn))

    def _worth_reporting(self, change: notify.JobChange) -> bool:
        """状态变了就报;同一状态下的进度按 `PROGRESS_STEP` / `PROGRESS_INTERVAL_SECONDS` 节流。"""
        state = notify.state_of(change.status)
        moment = time.monotonic()
        last = self._job_marks.get(change.job_id)
        if last is not None and last[0] == state:
            if state != "ongoing":
                return False  # 结束之后又写了一下(进度补成 1、记了耗时):不再通知第二遍
            if change.progress - last[1] < PROGRESS_STEP or moment - last[2] < PROGRESS_INTERVAL_SECONDS:
                return False
        self._job_marks[change.job_id] = (state, change.progress, moment)
        if len(self._job_marks) > _MARKS_KEPT:
            for job_id in sorted(self._job_marks, key=lambda key: self._job_marks[key][2])[: len(self._job_marks) // 2]:
                del self._job_marks[job_id]
        return True

    async def _confirm_later(self, card: notify.CardOpened) -> None:
        await asyncio.sleep(CONFIRMATION_GRACE_SECONDS)
        users = await asyncio.to_thread(notify.waiting_for, card.card_id, list(self._controls))
        for user_id in users:
            await self._send_sealed(user_id, notify.confirmation_event(),
                                    lambda user_id=user_id: notify.sealed_confirmation(card.card_id, user_id))

    async def _reply(self, turn: notify.TurnEnded) -> None:
        """一轮对话收尾:跑得够久、或出错了才推;同一条回复只推一次。"""
        notice = await asyncio.to_thread(notify.reply_notice, turn.session_id)
        if notice is None or self._replied.get(turn.session_id) == notice.message_id:
            return
        if not notice.failed and notice.seconds < REPLY_MIN_SECONDS:
            return
        self._replied[turn.session_id] = notice.message_id
        if len(self._replied) > _MARKS_KEPT:
            for session_id in list(self._replied)[: len(self._replied) // 2]:
                del self._replied[session_id]
        await self._send(notice.user_id, notice.event)

    async def _send_sealed(self, user_id: str, event: dict, sealed: Callable[[], dict[str, str]]) -> None:
        """带通知的事件:先在线程里读库、封好密封层再发。封不成(库出错)就只发明文层 —— 通知不能因为详情丢掉。"""
        try:
            sealed_for = await asyncio.to_thread(sealed)
        except Exception:  # noqa: BLE001 —— 详情是锦上添花
            logger.exception("could not seal the notification detail")
            sealed_for = {}
        await self._send(user_id, {**event, "sealed": sealed_for} if sealed_for else event)

    async def _send(self, user_id: str, message: dict) -> None:
        control = self._controls.get(user_id)
        if control is None:
            return
        with contextlib.suppress(ConnectionClosed, OSError):
            await control.send(json.dumps(message, ensure_ascii=False))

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
                    if not await asyncio.to_thread(_register, registration, self.lan_endpoints()):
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
                self._controls = {**self._controls, user_id: control}
                stun_address = await asyncio.to_thread(_stun_address, registration)
                try:
                    async for message in control:
                        self._on_control(user_id, registration, stun_address, message)
                finally:
                    self._controls = {key: value for key, value in self._controls.items() if key != user_id}

    def _on_control(self, user_id: str, registration: host.Registration, stun_address: str | None,
                    message: str | bytes) -> None:
        """控制通道上 Cloud 发来的一条:`connect`(接中转)或 `punch`(打洞);别的不认。"""
        value = _json_object(message)
        if value is None or not isinstance(value.get("session"), str):
            return
        if value.get("type") == "connect":
            device = value.get("device") if isinstance(value.get("device"), dict) else {}
            invitation = Invitation(session=value["session"], device_name=str(device.get("name") or "")[:80])
            asyncio.create_task(self._open(user_id, invitation, registration.device_token))
        elif value.get("type") == "punch" and isinstance(value.get("candidates"), list):
            asyncio.create_task(self._answer_punch(user_id, value["session"], stun_address,
                                                   value["candidates"][:MAX_CANDIDATES]))

    async def _answer_punch(self, user_id: str, session: str, stun_address: str | None, candidates: list) -> None:
        if self._punch is None:
            return
        mine = await self._punch.answer(stun_address, [str(candidate) for candidate in candidates])
        await self._send(user_id, {"type": "punch", "session": session, "candidates": mine})

    async def _open(self, user_id: str, invitation: Invitation, device_token: str) -> None:
        assert self._app is not None
        try:
            await serve_invitation(self._app, self._channels, user_id, invitation, device_token)
        except (OSError, ConnectionClosed, InvalidStatus, TimeoutError) as error:
            logger.info("remote access channel ended: %s", type(error).__name__)
        except Exception:  # noqa: BLE001 —— 一条通道的意外只结束这一条
            logger.exception("remote access channel failed")


def _json_object(message: str | bytes) -> dict | None:
    try:
        value = json.loads(message)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


# ---------------------------------------------------------------- 同步的小用例(在线程里跑)

def _cloud_host_user_ids() -> list[str]:
    with unit_of_work() as db:
        return host.cloud_host_user_ids(db)


def _enabled_public_keys() -> list[str]:
    with unit_of_work() as db:
        return [host.public_key(row) for row in host.enabled_hosts(db)]


def _registration(user_id: str) -> host.Registration | None:
    with unit_of_work() as db:
        return host.registration(db, user_id)


def _register(registration: host.Registration, addresses: list[str]) -> bool:
    """在 Cloud 上登记这台主机(连同局域网地址,同一 Wi‑Fi 的手机拿去直连)。令牌无效回 False(要重新登录 Cloud);别的失败抛出,交给退避重试。"""
    reply = cloud_binding.request_json(
        "PUT", "/remote/host",
        {"name": registration.name, "public_key": registration.public_key, "addresses": addresses},
        device_token=registration.device_token,
    )
    if reply.status == 401:
        return False
    if reply.status >= 400:
        raise cloud_binding.CloudUnavailable(f"remote host registration answered {reply.status}")
    return True


def _stun_address(registration: host.Registration) -> str | None:
    """Cloud 让打洞时问哪个 STUN(`GET /remote/traversal`)。Cloud 关掉了打洞、或问不到,回 None:只报局域网地址。"""
    try:
        reply = cloud_binding.request_json("GET", "/remote/traversal", device_token=registration.device_token)
    except (cloud_binding.CloudUnavailable, cloud_binding.CloudBindingError):
        return None
    stun = reply.body.get("stun") if reply.status == 200 and isinstance(reply.body, dict) else None
    return stun if isinstance(stun, str) and stun else None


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
