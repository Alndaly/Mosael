"""经 MosaelCloud 中转的那条路(ADR 0115 §4):控制通道下发邀请 → 主机应邀接上中转 → 交给 `Channel`。

**谁能进来**:Cloud 已经认过设备令牌(同一个账号),所以第一次见到的公钥可以在桌面上问一句「允许吗」;
开着「同账号自动允许」就直接记下。认得的公钥直接放行。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import websockets

from app.core import outbound_proxy
from app.core.config import settings
from app.core.noise import KeyPair
from app.core.outbound_guard import Origin
from app.core.unit_of_work import unit_of_work
from app.domain.remote_access import approvals, host
from app.domain.remote_access.channel import (
    CLOSE_DENIED, CLOSE_TIMEOUT, SOCKET_MAX_SIZE, AsgiApp, Channel, Channels, Knock, Refused,
)
from app.domain.remote_access.pipe import WebSocketPipe


def cloud_websocket_url(path: str) -> str:
    """Cloud 的 HTTP 根地址换成 WebSocket 的(http → ws、https → wss)。"""
    base = settings.cloud_url.strip().rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base.removeprefix("https://")
    elif base.startswith("http://"):
        base = "ws://" + base.removeprefix("http://")
    return f"{base}{path}"


@dataclass(frozen=True)
class Invitation:
    """控制通道下发的「有设备要连」。设备名是 Cloud 报的(它的设备令牌名),只用来给人看。"""

    session: str
    device_name: str


class RelayGate:
    """中转这条路的放行规则:只找邀请里那个人的主机;认得的放行,不认得的问桌面(或按「同账号自动允许」记下)。"""

    def __init__(self, user_id: str, invitation: Invitation) -> None:
        self._user_id = user_id
        self._invitation = invitation

    def candidates(self) -> list[tuple[str, KeyPair]]:
        with unit_of_work() as db:
            return [(self._user_id, host.host_keys(host.host_of(db, self._user_id)))]

    async def admit(self, knock: Knock) -> str:
        known, auto_approve = await asyncio.to_thread(self._lookup, knock.device_key)
        if known is not None:
            return known
        name = self._invitation.device_name or knock.hello.name
        if not auto_approve:
            decision = await approvals.ask(knock.user_id, device_name=name, public_key=knock.device_key, code=knock.code)
            if decision is not True:
                raise Refused(CLOSE_DENIED if decision is False else CLOSE_TIMEOUT)
        return await asyncio.to_thread(self._remember, knock.device_key, name)

    def _lookup(self, device_key: str) -> tuple[str | None, bool]:
        with unit_of_work() as db:
            device = host.device_by_key(db, self._user_id, device_key)
            return (device.id if device else None), host.host_of(db, self._user_id).auto_approve

    def _remember(self, device_key: str, name: str) -> str:
        with unit_of_work() as db:
            return host.approve_device(db, self._user_id, name=name, public_key=device_key).id


async def serve_invitation(app: AsgiApp, channels: Channels, user_id: str, invitation: Invitation,
                           device_token: str) -> None:
    """应邀接上那条中转,跑完这条通道。"""
    url = cloud_websocket_url(f"/remote/relay/sessions/{invitation.session}")
    with outbound_proxy.ticket(Origin.CONFIGURED) as issued:
        async with websockets.connect(
            url, additional_headers={"Authorization": f"Bearer {device_token}"}, proxy=issued.url,
            max_size=SOCKET_MAX_SIZE, compression=None, open_timeout=15, ping_interval=20,
        ) as socket:
            with channels.tracking(Channel(app, WebSocketPipe(socket), RelayGate(user_id, invitation))) as channel:
                await channel.serve()
