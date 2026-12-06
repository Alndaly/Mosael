"""主机目录与中转用量(ADR 0115):谁能被同账号的设备连、它的公钥是什么、这个月中转了多少。

Cloud 在设备互连里只做三件事:**目录**(这里)、**信令**与**转发**(`cloud/remote/hub.py`)。它只登记主机的公钥,
看不到通道里的任何内容;设备的公钥它根本不需要知道(在握手的第一条消息里,由主机自己认)。
"""

from __future__ import annotations

import base64
import binascii
import ipaddress
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from cloud.config import CloudConfig
from cloud.errors import CloudError
from cloud.models import CloudDeviceToken, CloudRelayUsage, CloudRemoteHost, CloudSubscription, CloudUser, now

NAME_MAX = 80
KEY_BYTES = 32
#: 主机报的局域网地址最多存几条;每条是 `IPv4:端口`。
ADDRESSES_MAX = 8


def decode_public_key(value: str) -> bytes:
    """base64url(无填充)的 X25519 公钥 → 32 字节;形状不对就 400。"""
    text = value.strip()
    try:
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as error:
        raise CloudError(400, "remote_key_invalid") from error
    if len(raw) != KEY_BYTES:
        raise CloudError(400, "remote_key_invalid")
    return raw


def clean_addresses(values: list[str]) -> list[str]:
    """只留形状对的 `IPv4:端口` / `[IPv6]:端口`(去重、最多 `ADDRESSES_MAX` 条);形状不对的整条丢掉 —— 它们只是直连的候选,不是必需的。

    IPv6 是打洞的另一条路(ADR 0115 第 5 步):手机运营商的 IPv4 NAT 打不穿时,两头的公网 IPv6 之间没有地址转换。
    """
    cleaned: list[str] = []
    for value in values:
        address, _, port = value.strip().rpartition(":")
        bracketed = address.startswith("[") and address.endswith("]")
        try:
            ip = ipaddress.ip_address(address[1:-1] if bracketed else address)
            number = int(port)
        except ValueError:
            continue
        if (ip.version == 6) != bracketed:
            continue  # IPv6 必须带方括号,IPv4 不能带:两头按这个写法拆
        text = f"[{ip}]:{number}" if ip.version == 6 else f"{ip}:{number}"
        if 0 < number < 65536 and text not in cleaned:
            cleaned.append(text)
    return cleaned[:ADDRESSES_MAX]


def register(db: Session, token: CloudDeviceToken, *, name: str, public_key: str, addresses: list[str],
             at: datetime | None = None) -> CloudRemoteHost:
    """把这枚设备令牌登记成主机;已登记就更新名字、公钥和局域网地址(主机换了密钥,手机下次连时会按新公钥握手)。"""
    cleaned = name.strip()
    if not cleaned or len(cleaned) > NAME_MAX:
        raise CloudError(400, "remote_name_invalid", max=NAME_MAX)
    decode_public_key(public_key)
    moment = at or now()
    host = host_of(db, token)
    if host is None:
        host = CloudRemoteHost(user_id=token.user_id, device_token_id=token.id, created_at=moment)
        db.add(host)
    host.name = cleaned
    host.public_key = public_key.strip()
    host.addresses = clean_addresses(addresses)
    host.updated_at = moment
    db.commit()
    return host


def unregister(db: Session, token: CloudDeviceToken) -> None:
    host = host_of(db, token)
    if host is not None:
        db.delete(host)
        db.commit()


def host_of(db: Session, token: CloudDeviceToken) -> CloudRemoteHost | None:
    return db.scalar(select(CloudRemoteHost).where(CloudRemoteHost.device_token_id == token.id))


def reachable_host(db: Session, token: CloudDeviceToken, host_id: str) -> CloudRemoteHost:
    """这枚令牌能连的那台主机:同账号、不是它自己。别人的主机和不存在的一样回 404。"""
    host = db.get(CloudRemoteHost, host_id)
    if host is None or host.user_id != token.user_id or host.device_token_id == token.id:
        raise CloudError(404, "remote_host_not_found")
    return host


def hosts_for(db: Session, token: CloudDeviceToken) -> list[CloudRemoteHost]:
    """同账号下的主机,不含发问的这台自己。最近更新的在前。"""
    return list(db.scalars(
        select(CloudRemoteHost)
        .where(CloudRemoteHost.user_id == token.user_id, CloudRemoteHost.device_token_id != token.id)
        .order_by(CloudRemoteHost.updated_at.desc())
    ))


def mark_seen(db: Session, host_id: str, *, at: datetime | None = None) -> None:
    host = db.get(CloudRemoteHost, host_id)
    if host is not None:
        host.last_seen_at = at or now()
        db.commit()


def host_view(host: CloudRemoteHost, *, online: bool) -> dict[str, object]:
    return {
        "id": host.id,
        "name": host.name,
        "public_key": host.public_key,
        "addresses": list(host.addresses),
        "online": online,
        "last_seen_at": host.last_seen_at.isoformat() if host.last_seen_at else None,
    }


# ---------------------------------------------------------------- 中转用量

def _month(at: datetime) -> str:
    return at.strftime("%Y-%m")


@dataclass(frozen=True)
class RelayAllowance:
    limit: int
    used: int

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self.used)


def allowance(db: Session, user: CloudUser, config: CloudConfig, *, at: datetime | None = None) -> RelayAllowance:
    """这个月还能中转多少字节。有生效中的订阅用订阅额度。"""
    moment = at or now()
    subscribed = db.scalar(
        select(CloudSubscription.id).where(
            CloudSubscription.user_id == user.id,
            CloudSubscription.status == "active",
            CloudSubscription.ends_at > moment,
        ).limit(1)
    ) is not None
    limit = config.relay_monthly_bytes_subscribed if subscribed else config.relay_monthly_bytes_free
    usage = db.get(CloudRelayUsage, (user.id, _month(moment)))
    return RelayAllowance(limit=limit, used=usage.bytes if usage else 0)


def add_usage(db: Session, user_id: str, count: int, *, at: datetime | None = None) -> None:
    if count <= 0:
        return
    month = _month(at or now())
    usage = db.get(CloudRelayUsage, (user_id, month))
    if usage is None:
        db.add(CloudRelayUsage(user_id=user_id, month=month, bytes=count))
    else:
        usage.bytes += count
    db.commit()
