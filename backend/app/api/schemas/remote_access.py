"""远程访问(ADR 0115)的出入参:设置页那一块「允许我的其他设备连接」。领域在 domain/remote_access。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from app.api.schemas.base import ApiModel


class RemoteDeviceOut(ApiModel):
    id: str
    name: str
    approved_at: datetime
    last_seen_at: datetime | None = None


class RemoteApprovalOut(ApiModel):
    """一台第一次连进来、正在等桌面上点「允许」的设备。"""

    id: str
    device_name: str
    #: 六位配对码(「123 456」),手机上同时显示同一串。
    code: str
    requested_at: datetime


class RemoteAccessOut(ApiModel):
    enabled: bool
    auto_approve: bool
    #: 登录了 MosaelCloud 才能打开(手机靠同一个账号找到这台电脑)。
    cloud_signed_in: bool
    #: 到 Cloud 的控制连接此刻的样子。
    connection: Literal["off", "connecting", "online", "signed_out"]
    #: 手机列表里显示的这台电脑的名字。
    host_name: str
    devices: list[RemoteDeviceOut]
    pending: list[RemoteApprovalOut]


class RemoteAccessIn(ApiModel):
    enabled: bool | None = None
    auto_approve: bool | None = None
