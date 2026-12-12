"""设备互连的接口(ADR 0115 §2、§4、§7、第 5 步):主机登记、主机列表、控制通道、中转、打洞的地址交换、手机的推送令牌。

一律只认设备令牌(`Authorization: Bearer mct_…`):主机和手机都是「登录了 Cloud 的设备」,浏览器会话在这里不算。
WebSocket 不经 HTTP 中间件(同源闸、CSRF),认人在每个处理函数的开头自己做。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from fastapi import APIRouter, Request, Response, WebSocket
from pydantic import BaseModel, Field
from starlette.websockets import WebSocketDisconnect

from cloud.api.deps import DbSession, Hub
from cloud.domain import device_tokens, push_tokens, remote_hosts
from cloud.gateway.deps import CurrentDevice
from cloud.errors import CloudError
from cloud.models import CloudDeviceToken, CloudUser
from cloud.remote.hub import CLOSE_NOT_FOUND, CLOSE_QUOTA, CLOSE_TIMEOUT, CLOSE_UNAUTHORIZED, PunchTimedOut, RelayHub
from cloud.remote.quota import RelayQuota
from cloud.remote.push import PushRelay

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/remote", tags=["remote"])

#: Cloud 单进程;中转额度按账号在这一个进程里共享,避免两条并发连接各拿「剩余全额」。
relay_quota = RelayQuota()


def _hub(socket: WebSocket) -> RelayHub:
    return socket.app.state.relay_hub


class HostIn(BaseModel):
    name: str = Field(min_length=1, max_length=512)
    public_key: str = Field(min_length=1, max_length=128)
    #: 局域网地址(`ip:端口`),同一 Wi‑Fi 的手机拿去直连;形状不对的条目丢掉。
    addresses: list[str] = Field(max_length=32)


@router.put("/host")
def register_host(body: HostIn, device: CurrentDevice, db: DbSession) -> dict[str, object]:
    """把这台设备登记成主机(「允许我的其他设备连接」打开时)。重复调用就是更新名字 / 公钥 / 局域网地址。"""
    host = remote_hosts.register(db, device.token, name=body.name, public_key=body.public_key, addresses=body.addresses)
    return {"host": remote_hosts.host_view(host, online=False)}


@router.delete("/host", status_code=204)
def unregister_host(device: CurrentDevice, db: DbSession) -> Response:
    remote_hosts.unregister(db, device.token)
    return Response(status_code=204)


class AlertTokenIn(BaseModel):
    token: str = Field(min_length=1, max_length=200)
    #: `sandbox`(开发版)| `production`
    environment: str
    #: 手机的界面语言;主机写好的两种文案里挑哪一份。
    locale: str = Field(min_length=1, max_length=35)
    #: 这次连接的设备公钥(base64url):主机按它封通知详情,Cloud 按它挑出给这台的那一份(ADR 0121)。
    seal_key: str = Field(min_length=1, max_length=64)


class ActivityTokenIn(BaseModel):
    job_id: str = Field(min_length=1, max_length=64)
    token: str = Field(min_length=1, max_length=200)
    environment: str
    #: 活动的标题和图标(手机自己的语言、自己的图标名):远程更新要整份带上 content-state。
    title: str = Field(max_length=200)
    symbol: str = Field(max_length=120)


@router.put("/push/alert", status_code=204)
def register_alert_token(body: AlertTokenIn, device: CurrentDevice, db: DbSession) -> Response:
    """这台设备收通知(任务做完、有确认卡等批、智能体回复)的 APNs 令牌。"""
    push_tokens.register_alert(db, device.token, apns_token=body.token, environment=body.environment, locale=body.locale,
                               seal_key=body.seal_key)
    return Response(status_code=204)


@router.delete("/push/alert", status_code=204)
def unregister_alert_token(device: CurrentDevice, db: DbSession) -> Response:
    push_tokens.unregister_alert(db, device.token)
    return Response(status_code=204)


@router.put("/push/activity", status_code=204)
def register_activity_token(body: ActivityTokenIn, device: CurrentDevice, db: DbSession) -> Response:
    """一件实时活动的更新令牌:App 在后台时,任务进度经它推到锁屏和灵动岛。"""
    push_tokens.register_activity(db, device.token, job_id=body.job_id, apns_token=body.token,
                                  environment=body.environment, title=body.title, symbol=body.symbol)
    return Response(status_code=204)


class PunchIn(BaseModel):
    #: 设备自己的候选地址(`ip:端口`):STUN 问出来的公网地址在前,本机地址在后。形状不对的条目丢掉。
    candidates: list[str] = Field(max_length=32)


@router.get("/traversal")
def traversal(request: Request, _device: CurrentDevice) -> dict[str, object]:
    """打洞时去哪儿问 STUN(`host:port`);这台 Cloud 没开打洞时是 null。"""
    return {"stun": request.app.state.stun_address}


@router.post("/punch/{host_id}")
async def punch(host_id: str, body: PunchIn, request: Request, device: CurrentDevice, db: DbSession,
                hub: Hub) -> dict[str, object]:
    """把设备的候选地址递给主机、带回主机的(第 5 步)。之后两头直接打洞,打不穿的手机自己去走中转。

    等主机答的那几秒不占数据库连接:查完「这台主机是不是它能连的」就关掉会话(用到的字段都已读出)。"""
    if request.app.state.stun_address is None:
        raise CloudError(409, "remote_punch_off")
    remote_hosts.reachable_host(db, device.token, host_id)
    device_view = {"id": device.token.id, "name": device.token.name}
    db.close()
    try:
        answer = await hub.punch(host_id, device_view, remote_hosts.clean_addresses(body.candidates))
    except PunchTimedOut as error:
        raise CloudError(504, "remote_punch_timeout") from error
    if answer is None:
        raise CloudError(404, "remote_host_not_found")
    return {"candidates": remote_hosts.clean_addresses(answer)}


@router.get("/hosts")
def list_hosts(device: CurrentDevice, db: DbSession, hub: Hub) -> dict[str, object]:
    return {"hosts": [remote_hosts.host_view(host, online=hub.online(host.id))
                      for host in remote_hosts.hosts_for(db, device.token)]}


# ---------------------------------------------------------------- WebSocket

def _authenticate(socket: WebSocket) -> tuple[CloudDeviceToken, CloudUser] | None:
    scheme, _, value = socket.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    with socket.app.state.db.session() as db:
        token = device_tokens.authenticate(db, value.strip())
        if token is None:
            return None
        user = db.get(CloudUser, token.user_id)
        if user is None or user.banned_at is not None:
            return None
        db.expunge_all()
        return token, user


@router.websocket("/host/control")
async def host_control(socket: WebSocket) -> None:
    """主机的控制通道。连着就算在线;Cloud 经它下发 `{"type":"connect",…}`。

    主机发来的文本:`punch` 是打洞时交回的候选地址(交给等着的那次 `POST /punch`);任务 / 确认卡事件交给 `PushRelay`
    推给同账号的手机;认不出的(心跳)只用来保活。
    """
    identity = _authenticate(socket)
    if identity is None:
        await socket.close(CLOSE_UNAUTHORIZED)
        return
    token, _user = identity
    with socket.app.state.db.session() as db:
        host = remote_hosts.host_of(db, token)
        host_id = host.id if host else None
    if host_id is None:
        await socket.close(CLOSE_NOT_FOUND)
        return
    await socket.accept()
    hub = _hub(socket)
    relay: PushRelay = socket.app.state.push_relay
    with hub.track(token.id, socket):
        await hub.attach_host(host_id, socket)
        try:
            while True:
                message = await socket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                if message.get("text"):
                    with contextlib.suppress(ValueError):
                        event = json.loads(message["text"])
                        if isinstance(event, dict) and event.get("type") == "punch":
                            candidates = event.get("candidates")
                            hub.answer_punch(host_id, str(event.get("session")),
                                             [str(one) for one in candidates] if isinstance(candidates, list) else [])
                        else:
                            await relay.handle(user_id=token.user_id, host_device=token.id, message=event)
        except WebSocketDisconnect:
            pass
        finally:
            hub.detach_host(host_id, socket)
            with socket.app.state.db.session() as db:
                remote_hosts.mark_seen(db, host_id)


@router.websocket("/relay/{host_id}")
async def device_relay(socket: WebSocket, host_id: str) -> None:
    """设备发起一条到主机的中转。主机接上后发 `{"type":"ready"}`,此后双向只搬二进制帧。"""
    identity = _authenticate(socket)
    if identity is None:
        await socket.close(CLOSE_UNAUTHORIZED)
        return
    token, user = identity
    with socket.app.state.db.session() as db:
        try:
            remote_hosts.reachable_host(db, token, host_id)
        except CloudError:
            await socket.close(CLOSE_NOT_FOUND)
            return
        allowance = remote_hosts.allowance(db, user, socket.app.state.config)
    if allowance.remaining <= 0:
        await socket.close(CLOSE_QUOTA)
        return
    lease = relay_quota.begin(user.id, allowance)
    if lease is None:
        await socket.close(CLOSE_QUOTA)
        return
    hub = _hub(socket)
    moved = 0

    def count(size: int) -> None:
        nonlocal moved
        moved += size

    try:
        await socket.accept()
        with hub.track(token.id, socket):
            session = await hub.invite(host_id, {"id": token.id, "name": token.name})
            if session is None:
                await socket.close(CLOSE_NOT_FOUND)
                return
            host_socket = await hub.wait_for_host(session)
            if host_socket is None:
                await socket.close(CLOSE_TIMEOUT)
                return
            await socket.send_json({"type": "ready"})
            await hub.pipe(
                session, socket, host_socket,
                charge=lambda size: relay_quota.charge(user.id, size),
                on_bytes=count,
            )
    finally:
        try:
            with socket.app.state.db.session() as db:
                remote_hosts.add_usage(db, user.id, moved)
        finally:
            relay_quota.finish(lease)


@router.websocket("/relay/sessions/{session}")
async def host_join(socket: WebSocket, session: str) -> None:
    """主机应邀接上一条中转。转发由设备那一侧的处理协程做,这里等它结束。"""
    identity = _authenticate(socket)
    if identity is None:
        await socket.close(CLOSE_UNAUTHORIZED)
        return
    token, _user = identity
    with socket.app.state.db.session() as db:
        host = remote_hosts.host_of(db, token)
        host_id = host.id if host else None
    if host_id is None:
        await socket.close(CLOSE_NOT_FOUND)
        return
    await socket.accept()
    hub = _hub(socket)
    with hub.track(token.id, socket):
        finished = hub.join(session, host_id, socket)
        if finished is None:
            await socket.close(CLOSE_NOT_FOUND)
            return
        with contextlib.suppress(asyncio.CancelledError):
            await finished.wait()
