"""本月中转额度的并发占用。

此前每条中转在**连接建立时**读一次 `allowance.remaining`,把这一个月剩下的全部字节当成自己的
预算;用量要到断开才写回。同一账号同时开两条,两条都看到「还剩全额」,能在写回之前一起把额度
用穿。

这里把「已经用掉多少」放进一个进程内共享计数器:每条连接每搬一帧先 `charge`,超了当场以
`CLOSE_QUOTA` 关掉。Cloud 现在是单进程(relay hub 也在这个进程里),所以这个计数器就是全局的;
多进程时需要换成共享存储。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass

from cloud.domain.remote_hosts import RelayAllowance


@dataclass
class Lease:
    user_id: str
    quota: "RelayQuota"


class RelayQuota:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._used: dict[str, int] = {}
        self._limit: dict[str, int] = {}
        self._active: dict[str, int] = {}

    def begin(self, user_id: str, allowance: RelayAllowance) -> Lease | None:
        """一条中转开始。第一条活跃连接以数据库里的 `used` 为基线;后来者共用同一个计数器。

        额度已经用完就交回 None —— 在 `accept()` 之前拒绝,和此前「连都不让连」的行为一致。
        """
        with self._lock:
            if self._active.get(user_id, 0) == 0:
                self._used[user_id] = allowance.used
                self._limit[user_id] = allowance.limit
            if self._used.get(user_id, 0) >= self._limit.get(user_id, 0):
                return None
            self._active[user_id] = self._active.get(user_id, 0) + 1
        return Lease(user_id=user_id, quota=self)

    def charge(self, user_id: str, count: int) -> bool:
        """这一帧还搬得动吗。搬得动就记进共享用量;搬不动返回 False(调用方以额度关闭码断开)。"""
        if count <= 0:
            return True
        with self._lock:
            used = self._used.get(user_id, 0)
            limit = self._limit.get(user_id, 0)
            if used + count > limit:
                return False
            self._used[user_id] = used + count
            return True

    def finish(self, lease: Lease) -> None:
        with self._lock:
            active = self._active.get(lease.user_id, 0) - 1
            if active <= 0:
                self._active.pop(lease.user_id, None)
                self._used.pop(lease.user_id, None)
                self._limit.pop(lease.user_id, None)
            else:
                self._active[lease.user_id] = active
