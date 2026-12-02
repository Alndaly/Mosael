"""扫码配对的一次性口令(ADR 0115 §5):没有 Cloud 账号、或者就在电脑旁边时,用二维码把手机加进来。

桌面上点「用手机扫码添加」→ 出一串口令(五分钟有效、用一次就作废),和主机公钥、局域网地址一起编进二维码。
手机扫到后直接走局域网握手,把口令放在握手第一条消息的加密载荷里;口令对得上,就等于桌面上点了「允许」——
出二维码的那个人就坐在电脑前。

口令只活在内存里:它是「此刻屏幕上那张二维码」,后端重启了二维码也该失效。每个人同一时刻只有一张有效的二维码,
再点一次就换一张。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

from app.db.models import now

#: 一张二维码的有效期。
OFFER_TTL = timedelta(minutes=5)
#: 二维码里的链接:手机的系统相机扫到也能直接打开 App(iOS 登记了 `mosael` 这个 URL scheme)。
INVITE_PREFIX = "mosael://pair"


@dataclass(frozen=True)
class Offer:
    secret: str
    expires_at: datetime


@dataclass(frozen=True)
class _Stored:
    digest: bytes
    expires_at: datetime


_offers: dict[str, _Stored] = {}
_lock = threading.Lock()


def _digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode()).digest()


def offer(user_id: str) -> Offer:
    """给这个人出一张新的二维码口令;上一张随之作废。"""
    issued = Offer(secret=secrets.token_urlsafe(16), expires_at=now() + OFFER_TTL)
    with _lock:
        _offers[user_id] = _Stored(digest=_digest(issued.secret), expires_at=issued.expires_at)
    return issued


def redeem(user_id: str, secret: str) -> bool:
    """手机带着口令来了:对得上、没过期就作废它并放行。对不上不作废 —— 128 位的口令猜不中,别让乱试的人把正经的那张作废掉。"""
    with _lock:
        stored = _offers.get(user_id)
        if stored is None:
            return False
        if stored.expires_at <= now():
            _offers.pop(user_id, None)
            return False
        if not hmac.compare_digest(stored.digest, _digest(secret)):
            return False
        _offers.pop(user_id, None)
        return True


def invite_link(*, public_key: str, addresses: list[str], secret: str, host_name: str) -> str:
    """二维码的内容:主机公钥(`k`)、局域网地址(`a`,逗号分隔)、口令(`s`)、给人看的电脑名(`n`)。"""
    query = urlencode({"v": "1", "k": public_key, "a": ",".join(addresses), "s": secret, "n": host_name})
    return f"{INVITE_PREFIX}?{query}"
