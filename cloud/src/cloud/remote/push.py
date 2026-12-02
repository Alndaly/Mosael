"""主机报来的事件 → 推给同账号的手机(ADR 0115 §7)。

主机经控制通道发两种事件(文本帧,JSON):

- `{"type": "job", "job": {"id", "state": "ongoing"|"done"|"failed", "progress": 0..1|null, "alert": 文案|null}}`
  —— 有这个任务的实时活动令牌就更新(结束时推 end 并删掉令牌);带 `alert` 就给每台设备发一条通知;
- `{"type": "confirmation", "alert": 文案}` —— 有确认卡等批。

文案 = `{"zh": {"title", "body"}, "en": {...}}`,主机写好(它认得任务种类),这里按令牌登记的语言挑一份。
**Cloud 不往推送里添任何东西**:内容默认只有任务种类和状态(拍板 4),标题、文件名不经过这里。
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any

from cloud.db import Database
from cloud.domain import push_tokens
from cloud.models import CloudPushToken
from cloud.remote.apns import Outcome, Push, PushSender, PushType

logger = logging.getLogger(__name__)

STATES = frozenset({"ongoing", "done", "failed"})
#: 结束的那一下在锁屏上留多久(和 App 自己结束活动时一样)。
DISMISS_AFTER_SECONDS = 30
#: 远程更新多久没来就算过期:任务进度由主机节流着报,十几分钟一条也是正常的。
STALE_AFTER_SECONDS = 15 * 60
TITLE_MAX = 80
BODY_MAX = 160


@dataclass(frozen=True)
class Copy:
    title: str
    body: str


def read_copy(raw: Any) -> dict[str, Copy] | None:
    """主机写的两种语言的文案;形状不对就当没有(不推通知,活动照常更新)。"""
    if not isinstance(raw, dict):
        return None
    out: dict[str, Copy] = {}
    for locale in push_tokens.LOCALES:
        entry = raw.get(locale)
        if isinstance(entry, dict) and isinstance(entry.get("title"), str) and isinstance(entry.get("body"), str):
            out[locale] = Copy(entry["title"][:TITLE_MAX], entry["body"][:BODY_MAX])
    return out or None


def _pick(copy: dict[str, Copy], locale: str) -> Copy:
    return copy.get(locale) or copy.get("en") or next(iter(copy.values()))


class PushRelay:
    def __init__(self, database: Database, sender: PushSender) -> None:
        self._db = database
        self._sender = sender

    async def handle(self, *, user_id: str, host_device: str, message: Any) -> None:
        """控制通道上主机发来的一条文本。认不出的(心跳之类)不理。"""
        if not isinstance(message, dict):
            return
        if message.get("type") == "job" and isinstance(message.get("job"), dict):
            await self._job(user_id, host_device, message["job"])
        elif message.get("type") == "confirmation":
            copy = read_copy(message.get("alert"))
            if copy is not None:
                await self._alert(user_id, host_device, copy, thread="confirmations", extra={})

    async def close(self) -> None:
        await self._sender.close()

    # ------------------------------------------------------------ 任务

    async def _job(self, user_id: str, host_device: str, job: dict[str, Any]) -> None:
        job_id, state = job.get("id"), job.get("state")
        if not isinstance(job_id, str) or not job_id or len(job_id) > push_tokens.JOB_ID_MAX or state not in STATES:
            return
        progress = job.get("progress")
        progress = min(1.0, max(0.0, float(progress))) if isinstance(progress, (int, float)) and state == "ongoing" else None
        await self._activities(user_id, job_id, state, progress)
        copy = read_copy(job.get("alert"))
        if copy is not None and state != "ongoing":
            await self._alert(user_id, host_device, copy, thread="jobs", extra={"job_id": job_id})

    async def _activities(self, user_id: str, job_id: str, state: str, progress: float | None) -> None:
        with self._db.session() as db:
            rows = push_tokens.activity_targets(db, user_id, job_id)
            db.expunge_all()
        if not rows:
            return
        finished = state != "ongoing"
        moment = int(time.time())

        def push(row: CloudPushToken) -> Push:
            aps: dict[str, Any] = {
                "timestamp": moment,
                "event": "end" if finished else "update",
                "content-state": {
                    "id": f"job:{job_id}", "state": state, "title": row.activity_title, "symbol": row.activity_symbol,
                    "priority": 1 if finished else 0, **({"progress": progress} if progress is not None else {}),
                },
            }
            if finished:
                aps["dismissal-date"] = moment + DISMISS_AFTER_SECONDS
            else:
                aps["stale-date"] = moment + STALE_AFTER_SECONDS
            return Push(row.apns_token, row.environment, PushType.LIVE_ACTIVITY, {"aps": aps}, priority=10 if finished else 5)

        outcomes = await asyncio.gather(*(self._sender.send(push(row)) for row in rows))
        done = [row.id for row, outcome in zip(rows, outcomes, strict=True) if finished or outcome is Outcome.GONE]
        self._forget(done)

    # ------------------------------------------------------------ 通知

    async def _alert(self, user_id: str, host_device: str, copy: dict[str, Copy], *, thread: str,
                     extra: dict[str, str]) -> None:
        with self._db.session() as db:
            rows = push_tokens.alert_targets(db, user_id, except_device=host_device)
            db.expunge_all()
        if not rows:
            return

        def push(row: CloudPushToken) -> Push:
            chosen = _pick(copy, row.locale)
            aps = {"alert": {"title": chosen.title, "body": chosen.body}, "sound": "default", "thread-id": thread}
            return Push(row.apns_token, row.environment, PushType.ALERT, {"aps": aps, **extra})

        outcomes = await asyncio.gather(*(self._sender.send(push(row)) for row in rows))
        self._forget(row.id for row, outcome in zip(rows, outcomes, strict=True) if outcome is Outcome.GONE)

    def _forget(self, ids) -> None:
        ids = list(ids)
        if ids:
            with self._db.session() as db:
                push_tokens.forget(db, ids)
