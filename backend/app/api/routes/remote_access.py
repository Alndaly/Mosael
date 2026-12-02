"""远程访问的设置接口(ADR 0115):开关、待允许的设备、已允许的设备、扫码添加的二维码。

**全部只认坐在电脑前的人**(`require_local_login`):手机经远程通道连进来时和登录态同权,唯独不能把电脑的门开得更大。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import DbSession
from app.api.deps.auth import require_local_login
from app.api.schemas.remote_access import RemoteAccessIn, RemoteAccessOut, RemotePairingOut
from app.db.models import User
from app.domain import cloud_binding
from app.domain.remote_access import approvals, host, pairing
from app.domain.remote_access.errors import RemoteAccessError
from app.domain.remote_access.runtime import runtime

router = APIRouter(prefix="/remote-access", tags=["remote-access"])

LocalUser = Annotated[User, Depends(require_local_login)]


def _state(db, user: User) -> RemoteAccessOut:
    switches = host.switches(db, user.id)
    return RemoteAccessOut(
        enabled=switches.enabled,
        auto_approve=switches.auto_approve,
        connection=runtime.connection(user.id).value,
        host_name=cloud_binding.device_name(),
        lan_endpoints=runtime.lan_endpoints(),
        devices=[{"id": one.id, "name": one.name, "last_seen_at": one.last_seen_at} for one in host.devices(db, user.id)],
        pending=[{"id": one.id, "device_name": one.device_name, "code": one.code} for one in approvals.pending_for(user.id)],
    )


@router.get("", response_model=RemoteAccessOut)
def remote_access_state(user: LocalUser, db: DbSession) -> RemoteAccessOut:
    return _state(db, user)


@router.put("", response_model=RemoteAccessOut)
def update_remote_access(body: RemoteAccessIn, user: LocalUser, db: DbSession) -> RemoteAccessOut:
    host.set_switches(db, user.id, enabled=body.enabled, auto_approve=body.auto_approve)
    db.commit()
    runtime.ensure(user.id)
    return _state(db, user)


@router.post("/pairing", response_model=RemotePairingOut)
def offer_pairing(user: LocalUser, db: DbSession) -> RemotePairingOut:
    """出一张扫码添加的二维码(五分钟、用一次):主机公钥 + 局域网地址 + 一次性口令。上一张随之作废。"""
    endpoints = runtime.lan_endpoints()
    if not host.switches(db, user.id).enabled or not endpoints:
        raise RemoteAccessError(409, "remoteErr_lanOff")
    issued = pairing.offer(user.id)
    link = pairing.invite_link(public_key=host.public_key(host.host_of(db, user.id)), addresses=endpoints,
                               secret=issued.secret, host_name=cloud_binding.device_name())
    return RemotePairingOut(link=link, expires_at=issued.expires_at)


@router.post("/pending/{request_id}/approve", status_code=204)
def approve_device(request_id: str, user: LocalUser) -> Response:
    approvals.decide(user.id, request_id, allow=True)
    return Response(status_code=204)


@router.post("/pending/{request_id}/deny", status_code=204)
def deny_device(request_id: str, user: LocalUser) -> Response:
    approvals.decide(user.id, request_id, allow=False)
    return Response(status_code=204)


@router.delete("/devices/{device_id}", status_code=204)
def revoke_device(device_id: str, user: LocalUser, db: DbSession) -> Response:
    """撤销一台设备:删掉它的公钥,它正连着的通道立刻断开。"""
    host.revoke_device(db, user.id, device_id)
    db.commit()
    runtime.disconnect_device(device_id)
    return Response(status_code=204)
