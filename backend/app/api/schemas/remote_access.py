"""远程访问(ADR 0115)的出入参:设置页那一块「允许我的其他设备连接」。领域在 domain/remote_access。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from app.api.schemas.base import ApiModel


class RemoteDeviceOut(ApiModel):
    id: str
    name: str
    last_seen_at: datetime | None = None


class RemoteApprovalOut(ApiModel):
    """一台第一次连进来、正在等桌面上点「允许」的设备。"""

    id: str
    device_name: str
    #: 六位配对码(「123 456」),手机上同时显示同一串。
    code: str


class RemoteAccessOut(ApiModel):
    enabled: bool
    auto_approve: bool
    #: 到 Cloud 的控制连接此刻的样子。
    connection: Literal["off", "connecting", "online", "signed_out"]
    #: 手机列表里显示的这台电脑的名字。
    host_name: str
    #: 局域网口此刻的 `ip:端口`;没在监听是空的。同一 Wi‑Fi 的手机直连这些地址。
    lan_endpoints: list[str]
    devices: list[RemoteDeviceOut]
    pending: list[RemoteApprovalOut]


class RemotePairingOut(ApiModel):
    """扫码添加的二维码:`link` 就是二维码的内容(`mosael://pair?…`),过了 `expires_at` 或用过一次就作废。"""

    link: str
    expires_at: datetime


class RemoteAccessIn(ApiModel):
    enabled: bool | None = None
    auto_approve: bool | None = None
