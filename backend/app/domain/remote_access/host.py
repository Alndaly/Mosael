"""这台电脑作为主机的那一面(ADR 0115 §1–§2):密钥、开关、在 Cloud 上登记、已允许的设备。

都是同步的数据库用例,路由和通道(经 `asyncio.to_thread`)共用。通道本身在 `channel.py`,控制连接在 `runtime.py`。
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.noise import KeyPair
from app.db.models import CloudLogin, RemoteDevice, RemoteHost, now
from app.domain import cloud_binding
from app.domain.remote_access.errors import RemoteAccessError


def encode_key(raw: bytes) -> str:
    """公钥 → base64url 无填充(Cloud 和 iOS 端都用这个形状)。"""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def decode_key(text: str) -> bytes:
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as error:
        raise ValueError("not a base64url key") from error
    if len(raw) != 32:
        raise ValueError("key is not 32 bytes")
    return raw


# ---------------------------------------------------------------- 主机

def host_of(db: Session, user_id: str) -> RemoteHost:
    """这个人的主机那一行;第一次用时生成密钥。密钥一旦生成就不换 —— 换了,已绑定的手机都要重新握一遍。"""
    row = db.get(RemoteHost, user_id)
    if row is None:
        row = RemoteHost(user_id=user_id, private_key=KeyPair.generate().private.hex(), enabled=False, auto_approve=False)
        db.add(row)
        db.flush()
    return row


@dataclass(frozen=True)
class Switches:
    enabled: bool
    auto_approve: bool


def switches(db: Session, user_id: str) -> Switches:
    """只读:没打开过远程访问的人没有主机那一行(密钥在第一次打开时才生成),按「关着」答。"""
    row = db.get(RemoteHost, user_id)
    return Switches(enabled=bool(row and row.enabled), auto_approve=bool(row and row.auto_approve))


def host_keys(row: RemoteHost) -> KeyPair:
    return KeyPair.from_private(bytes.fromhex(row.private_key))


def enabled_hosts(db: Session) -> list[RemoteHost]:
    """开着远程访问的主机:局域网口据此监听、宣告,并逐把试着解握手。"""
    return list(db.scalars(select(RemoteHost).where(RemoteHost.enabled.is_(True))))


def public_key(row: RemoteHost) -> str:
    return encode_key(host_keys(row).public)


def cloud_host_user_ids(db: Session) -> list[str]:
    """开着远程访问、而且登录着 Cloud 的那几个人:后端启动时为他们各连一条控制通道。"""
    return list(db.scalars(
        select(RemoteHost.user_id).where(RemoteHost.enabled.is_(True)).join(
            CloudLogin, CloudLogin.user_id == RemoteHost.user_id
        )
    ))


def set_switches(db: Session, user_id: str, *, enabled: bool | None, auto_approve: bool | None) -> RemoteHost:
    """改开关。不要求登录 Cloud:没有 Cloud 也能在局域网里扫码连(ADR 0115 §5);登录着 Cloud 时同账号的设备还能经中转连。

    局域网口和在 Cloud 上登记 / 撤销登记都由 `runtime` 负责:它按库里的开关开关局域网口,控制连接每次连上之前都先登记一遍。
    这里只改对象、不出网(提交由入口层做),开关因此立即生效、不被网络拖住。
    """
    row = host_of(db, user_id)
    if enabled is not None:
        row.enabled = enabled
    if auto_approve is not None:
        row.auto_approve = auto_approve
    db.flush()
    return row


@dataclass(frozen=True)
class Registration:
    """控制连接要的那几样:Cloud 的设备令牌、主机名、主机公钥(局域网地址由 `runtime` 在登记时补上)。"""

    device_token: str
    name: str
    public_key: str


def registration(db: Session, user_id: str) -> Registration | None:
    """开着、登录着 Cloud 才有;否则 None(控制连接据此停下)。"""
    row = db.get(RemoteHost, user_id)
    login = cloud_binding.load_login(db, user_id)
    if row is None or not row.enabled or login is None:
        return None
    return Registration(
        device_token=login.device_token,
        name=cloud_binding.device_name(),
        public_key=public_key(row),
    )


# ---------------------------------------------------------------- 设备

def devices(db: Session, user_id: str) -> list[RemoteDevice]:
    return list(db.scalars(
        select(RemoteDevice).where(RemoteDevice.user_id == user_id).order_by(RemoteDevice.approved_at.desc())
    ))


def device_by_key(db: Session, user_id: str, public_key: str) -> RemoteDevice | None:
    return db.scalar(select(RemoteDevice).where(RemoteDevice.user_id == user_id, RemoteDevice.public_key == public_key))


def approve_device(db: Session, user_id: str, *, name: str, public_key: str) -> RemoteDevice:
    """记下一台被允许的设备(点了「允许」,或开着「同账号自动允许」)。同一把公钥再来就是更新名字。"""
    device = device_by_key(db, user_id, public_key)
    if device is None:
        device = RemoteDevice(user_id=user_id, public_key=public_key, name=name[:80] or "?")
        db.add(device)
    else:
        device.name = name[:80] or device.name
    db.flush()
    return device


def revoke_device(db: Session, user_id: str, device_id: str) -> RemoteDevice:
    device = db.get(RemoteDevice, device_id)
    if device is None or device.user_id != user_id:
        raise RemoteAccessError(404, "remoteErr_deviceNotFound")
    db.delete(device)
    db.flush()
    return device


def touch_device(db: Session, device_id: str) -> None:
    device = db.get(RemoteDevice, device_id)
    if device is not None:
        device.last_seen_at = now()
        db.flush()
