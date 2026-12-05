"""任务、确认卡、智能体回复的事件 → 控制通道 → MosaelCloud → 同账号手机的推送(ADR 0115 §7、ADR 0121)。

**挂在状态变化上**(和 `domain/jobs` 送回执同一条缝的同一个理由):生成、渲染、导入……各写各的 `job.status`,
没有一个统一的函数可挂。flush 时记下刚变的那几样,**提交之后**交给 `runtime`(回滚了就不报)。

报什么在这里定,Cloud 只按手机的语言挑一份明文文案、按设备公钥挑一份密文转发:

- 顶层任务的状态、进度变了 → `job` 事件(手机上的实时活动跟着更新);做完了按任务目录的 `announce` 决定要不要发通知;
- 新开了一张待批的确认卡 → `confirmation` 事件(`runtime` 等几秒再看一眼,被自动放行的卡不打扰人);
- 一轮对话收尾(会话从 running 回到 idle)→ `reply` 事件(`runtime` 按耗时决定说不说)。

每条通知两层(ADR 0121 §1):**明文层**只有任务种类和状态(拍板 4),两种语言各一份;**密封层** `sealed` 是
`notices.py` 写的详情(哪件事、结果、哪台电脑哪个工作区、点开去哪儿),按这个人允许的每台设备各封一份,Cloud 拆不开。

只在 `runtime` 跑着时挂上(`install` / `uninstall`),而且只看「控制连接在线的人」的任务 —— 没人开远程访问时这里什么都不做。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import event, inspect, select
from sqlalchemy.orm import Session

from mosael_formats.i18n import LOCALES

from app.core.i18n import t
from app.core.unit_of_work import after_commit, unit_of_work
from app.db.models import AgentSession, Job, RemoteDevice, RemoteHost, ToolConfirmation, WorkspaceMember, now
from app.domain.jobs.catalog import FALLBACK_LABEL_KEY, job_kind
from app.domain.remote_access import notices, seal
from app.domain.remote_access.host import decode_key, host_keys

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


@dataclass(frozen=True)
class TurnEnded:
    session_id: str
    user_id: str


@dataclass(frozen=True)
class Changes:
    """一次提交里值得报的变化。"""

    jobs: list[JobChange]
    cards: list[CardOpened]
    turns: list[TurnEnded]


@dataclass(frozen=True)
class ReplyNotice:
    """一轮对话收尾时的 `reply` 事件,连同 `runtime` 决定说不说要看的两样。"""

    user_id: str
    #: 回复那条消息的 id:同一条回复只说一次。
    message_id: str
    seconds: float
    failed: bool
    event: dict[str, Any]


class Reporter(Protocol):
    """`runtime` 那一面:谁的控制连接在线、提交之后把变化交过去(线程安全)。"""

    def is_online(self, user_id: str) -> bool: ...

    def report(self, changes: Changes) -> None: ...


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


# ---------------------------------------------------------------- 密封层(读库,在线程里跑)

def sealed_job(change: JobChange) -> dict[str, str]:
    """做完 / 失败的任务那条通知的密封层。"""
    with unit_of_work() as db:
        detail = notices.job_detail(db, change.job_id)
        return _sealed(db, change.user_id, detail) if detail is not None else {}


def sealed_confirmation(card_id: str, user_id: str) -> dict[str, str]:
    with unit_of_work() as db:
        detail = notices.confirmation_detail(db, card_id)
        return _sealed(db, user_id, detail) if detail is not None else {}


def reply_notice(session_id: str) -> ReplyNotice | None:
    """刚收尾的那一轮对话:`reply` 事件(明文层 + 密封层)。没什么可说的回 None。"""
    with unit_of_work() as db:
        reply = notices.reply_of(db, session_id, at=now())
        if reply is None:
            return None
        event: dict[str, Any] = {"type": "reply", "alert": _copy("pushReplyTitle", "pushReplyBody")}
        sealed = _sealed(db, reply.user_id, reply.detail)
        if sealed:
            event["sealed"] = sealed
        return ReplyNotice(user_id=reply.user_id, message_id=reply.message_id, seconds=reply.seconds, failed=reply.failed, event=event)


def _sealed(db: Session, user_id: str, detail: notices.Detail) -> dict[str, str]:
    """给这个人允许的每台设备各封一份(`{设备公钥: 密文}`)。没开过远程访问、没有设备时是空的。"""
    host_row = db.get(RemoteHost, user_id)
    if host_row is None:
        return {}
    devices: dict[str, bytes] = {}
    for public_key in db.scalars(select(RemoteDevice.public_key).where(RemoteDevice.user_id == user_id)):
        try:
            devices[public_key] = decode_key(public_key)
        except ValueError:
            continue
    return seal.seal_for_devices(host_keys(host_row).private, devices, detail)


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
        turns: list[TurnEnded] = []
        for obj in (*session.new, *session.dirty):
            if isinstance(obj, Job):
                if obj.parent_job_id is not None or not obj.created_by or not reporter.is_online(obj.created_by):
                    continue
                attrs = inspect(obj).attrs
                if obj in session.new or attrs.status.history.has_changes() or attrs.progress.history.has_changes():
                    jobs.append(JobChange(obj.id, obj.created_by, obj.kind, obj.status, float(obj.progress or 0)))
            elif isinstance(obj, ToolConfirmation) and obj in session.new and obj.status == "pending":
                cards.append(CardOpened(obj.id, obj.workspace_id))
            elif isinstance(obj, AgentSession) and _turn_just_ended(obj) and obj.owner_user_id \
                    and reporter.is_online(obj.owner_user_id):
                turns.append(TurnEnded(obj.id, obj.owner_user_id))
        if jobs or cards or turns:
            changes = Changes(jobs, cards, turns)
            after_commit(session, lambda: reporter.report(changes))

    event.listen(Session, "after_flush", note)
    _installed = note


def _turn_just_ended(conversation: AgentSession) -> bool:
    """这次 flush 把会话拨回了 idle(一轮收尾;开跑那一下是 Core UPDATE 抢占,不经 flush)。

    旧值没加载时 SQLAlchemy 也记一笔「改了」,所以重复拨 idle 可能报两次 —— `runtime` 按回复那条消息的 id 去重。"""
    return conversation.status == "idle" and inspect(conversation).attrs.status.history.has_changes()


def uninstall() -> None:
    global _installed
    if _installed is not None:
        event.remove(Session, "after_flush", _installed)
        _installed = None
