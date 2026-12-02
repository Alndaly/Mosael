"""待允许的连接请求(ADR 0115 §3):第一次见到某把公钥的设备,先在桌面上问一句「允许吗」。

请求只活在内存里、两分钟有效 —— 它是「此刻有台手机在等」,不是要跨重启保存的记录。
等待的一方是通道协程(在后端的事件循环里),拍板的一方是路由(在线程池里):结果经 `call_soon_threadsafe` 交回循环。
"""

from __future__ import annotations

import asyncio
import secrets
import threading
from dataclasses import dataclass, field
from datetime import datetime

from app.db.models import now
from app.domain.remote_access.errors import RemoteAccessError

#: 等桌面上点「允许」最多等这么久;过了就当拒绝(通道以 4408 关闭,手机上说「电脑上没有人确认」)。
APPROVAL_TIMEOUT_SECONDS = 120.0


@dataclass
class PendingApproval:
    id: str
    user_id: str
    device_name: str
    public_key: str
    #: 六位配对码(「123 456」):手机上同时显示同一串,两边对得上才说明公钥没被换过。
    code: str
    requested_at: datetime
    _decision: asyncio.Future[bool] = field(repr=False, default=None)  # type: ignore[assignment]
    _loop: asyncio.AbstractEventLoop = field(repr=False, default=None)  # type: ignore[assignment]


_pending: dict[str, PendingApproval] = {}
_lock = threading.Lock()


async def ask(user_id: str, *, device_name: str, public_key: str, code: str,
              timeout: float = APPROVAL_TIMEOUT_SECONDS) -> bool | None:
    """开一条待允许,等桌面上拍板。允许 → True,拒绝 → False,超时 → None。"""
    loop = asyncio.get_running_loop()
    request = PendingApproval(
        id=secrets.token_urlsafe(12), user_id=user_id, device_name=device_name, public_key=public_key, code=code,
        requested_at=now(), _decision=loop.create_future(), _loop=loop,
    )
    with _lock:
        _pending[request.id] = request
    try:
        return await asyncio.wait_for(asyncio.shield(request._decision), timeout)
    except TimeoutError:
        return None
    finally:
        with _lock:
            _pending.pop(request.id, None)


def pending_for(user_id: str) -> list[PendingApproval]:
    with _lock:
        return sorted((one for one in _pending.values() if one.user_id == user_id), key=lambda one: one.requested_at)


def decide(user_id: str, request_id: str, *, allow: bool) -> PendingApproval:
    """桌面上点了「允许」或「拒绝」。请求已经过期 / 被处理 / 不是这个人的,一律 404。"""
    with _lock:
        request = _pending.get(request_id)
        if request is None or request.user_id != user_id or request._decision.done():
            raise RemoteAccessError(404, "remoteErr_requestGone")
    request._loop.call_soon_threadsafe(_settle, request._decision, allow)
    return request


def _settle(decision: asyncio.Future[bool], allow: bool) -> None:
    if not decision.done():
        decision.set_result(allow)
