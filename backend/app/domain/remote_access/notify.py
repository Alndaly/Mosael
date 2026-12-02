"""任务和确认卡的事件 → 控制通道 → MosaelCloud → 同账号手机的推送(ADR 0115 §7)。

**挂在状态变化上**(和 `domain/jobs` 送回执同一条缝的同一个理由):生成、渲染、导入……各写各的 `job.status`,
没有一个统一的函数可挂。flush 时记下刚变的那几样,**提交之后**交给 `runtime`(回滚了就不报)。

报什么、写什么都在这里定,Cloud 只按手机的语言挑一份文案转发:

- 顶层任务的状态、进度变了 → `job` 事件(手机上的实时活动跟着更新);做完了按任务目录的 `announce` 决定要不要发通知;
- 新开了一张待批的确认卡 → `confirmation` 事件(`runtime` 等几秒再看一眼,被自动放行的卡不打扰人)。

文案只有**任务种类和状态**(拍板 4):不带提示词、文件名、卡上那句话。两种语言(`zh`、`en`)各写一份。

只在 `runtime` 跑着时挂上(`install` / `uninstall`),而且只看「控制连接在线的人」的任务 —— 没人开远程访问时这里什么都不做。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from mosael_formats.i18n import LOCALES

from app.core.i18n import t
from app.core.unit_of_work import after_commit, unit_of_work
from app.db.models import Job, ToolConfirmation, WorkspaceMember
from app.domain.jobs.catalog import FALLBACK_LABEL_KEY, job_kind

#: 任务状态 → 手机上实时活动的三种样子(和 iOS `LiveActivityContent.State` 同名)。
_STATES = {"queued": "ongoing", "running": "ongoing", "succeeded": "done", "cancelled": "done", "failed": "failed"}


@dataclass(frozen=True)
class JobChange:
    job_id: str
    user_id: str
    kind: str
    status: str
    progress: float


@dataclass(frozen=True)
class CardOpened:
    card_id: str
    workspace_id: str


class Reporter(Protocol):
    """`runtime` 那一面:谁的控制连接在线、提交之后把变化交过去(线程安全)。"""

    def is_online(self, user_id: str) -> bool: ...

    def report(self, jobs: list[JobChange], cards: list[CardOpened]) -> None: ...


# ---------------------------------------------------------------- 事件的样子

def _copy(title_key: str, body_key: str) -> dict[str, dict[str, str]]:
    return {locale: {"title": t(title_key, locale), "body": t(body_key, locale)} for locale in LOCALES}


def state_of(status: str) -> str:
    return _STATES.get(status, "ongoing")


def job_event(change: JobChange) -> dict[str, Any]:
    """一个任务此刻的样子;做完了且任务目录说要说,带上通知文案。被停下的不通知(停是人自己按的)。"""
    state = state_of(change.status)
    meta = job_kind(change.kind)
    label = meta.label_key if meta.kind else FALLBACK_LABEL_KEY
    alert = None
    if change.status == "succeeded" and meta.announce == "always":
        alert = _copy(label, "pushJobDone")
    elif change.status == "failed" and meta.announce != "never":
        alert = _copy(label, "pushJobFailed")
    job: dict[str, Any] = {"id": change.job_id, "state": state}
    if state == "ongoing" and change.progress > 0:
        job["progress"] = round(min(1.0, change.progress), 3)
    if alert is not None:
        job["alert"] = alert
    return {"type": "job", "job": job}


def confirmation_event() -> dict[str, Any]:
    return {"type": "confirmation", "alert": _copy("pushConfirmationTitle", "pushConfirmationBody")}


def waiting_for(card_id: str, candidates: list[str]) -> list[str]:
    """这张卡还在等人批的话,候选人里哪几个看得到它(是那个工作区的成员)。被自动放行 / 已处理的卡回空。"""
    with unit_of_work() as db:
        card = db.get(ToolConfirmation, card_id)
        if card is None or card.status != "pending":
            return []
        return [user_id for user_id in candidates if db.get(WorkspaceMember, (card.workspace_id, user_id)) is not None]


# ---------------------------------------------------------------- 挂在 flush 上

_installed: Callable[[Session, Any], None] | None = None


def install(reporter: Reporter) -> None:
    global _installed
    uninstall()

    def note(session: Session, _flush_context: Any) -> None:
        jobs: list[JobChange] = []
        cards: list[CardOpened] = []
        for obj in (*session.new, *session.dirty):
            if isinstance(obj, Job):
                if obj.parent_job_id is not None or not obj.created_by or not reporter.is_online(obj.created_by):
                    continue
                attrs = inspect(obj).attrs
                if obj in session.new or attrs.status.history.has_changes() or attrs.progress.history.has_changes():
                    jobs.append(JobChange(obj.id, obj.created_by, obj.kind, obj.status, float(obj.progress or 0)))
            elif isinstance(obj, ToolConfirmation) and obj in session.new and obj.status == "pending":
                cards.append(CardOpened(obj.id, obj.workspace_id))
        if jobs or cards:
            after_commit(session, lambda: reporter.report(jobs, cards))

    event.listen(Session, "after_flush", note)
    _installed = note


def uninstall() -> None:
    global _installed
    if _installed is not None:
        event.remove(Session, "after_flush", _installed)
        _installed = None
