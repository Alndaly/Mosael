"""不经 Cloud 的路上谁能进来(ADR 0115 §4–§5):局域网口(`lan.py`)和打洞口(`punch.py`)共用这一条规则。

这两个口任何人都能敲门(同一个 Wi‑Fi 的人;能打到这个 UDP 口的人),所以**从不在桌面上弹「允许」**(那会让谁都能刷屏):

- 认得的公钥 → 放行;
- 不认得、但握手里带着有效的扫码口令(`pairing.py`)→ 记下这台设备、放行;
- 其余一律 4403。经 Cloud 选中的电脑第一次连接正是这一种:手机退到中转,在那里点「允许」。

候选主机是本机所有开着远程访问的人:握手第一条消息是加密给其中一把主机公钥的,解得开的那把就是要找的人。
"""

from __future__ import annotations

import asyncio

from app.core.noise import KeyPair
from app.core.unit_of_work import unit_of_work
from app.domain.remote_access import host, pairing
from app.domain.remote_access.channel import CLOSE_DENIED, Knock, Refused


class DirectGate:
    def candidates(self) -> list[tuple[str, KeyPair]]:
        with unit_of_work() as db:
            return [(row.user_id, host.host_keys(row)) for row in host.enabled_hosts(db)]

    async def admit(self, knock: Knock) -> str:
        known = await asyncio.to_thread(_known_device, knock.user_id, knock.device_key)
        if known is not None:
            return known
        secret = knock.hello.pair_secret
        if secret is not None and pairing.redeem(knock.user_id, secret):
            return await asyncio.to_thread(_remember, knock.user_id, knock.device_key, knock.hello.name)
        raise Refused(CLOSE_DENIED)


def _known_device(user_id: str, device_key: str) -> str | None:
    with unit_of_work() as db:
        device = host.device_by_key(db, user_id, device_key)
        return device.id if device else None


def _remember(user_id: str, device_key: str, name: str) -> str:
    with unit_of_work() as db:
        return host.approve_device(db, user_id, name=name, public_key=device_key).id
