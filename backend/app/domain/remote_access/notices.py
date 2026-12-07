"""一条通知**说什么**(ADR 0121 §2):是哪件事、发生了什么、来自哪台电脑哪个工作区、点开去哪儿。

这里写的东西只进密封层(`seal.py`),Cloud 看不见;明文层仍是 `notify.py` 里那几句通用文案。
每个函数读一次库、回一份「详情」:

    {"v": 1, "text": {"zh": {"title", "subtitle", "body"}, "en": {…}}, "thread": "…", "link": {…} | None,
     "decide": {"workspace", "card"} | 不带}

`decide` 只有确认卡有:带着它,手机在通知上挂「批准 / 拒绝」两个按钮(ADR 0121 拍板 4)。卡上有开关(`choices`)的不带 ——
开关要人看着拨，在通知上一按就批等于替人选了默认值;那种卡点开进对话里批。

用户写的内容(对话标题、回复、任务名)两种语言一样,模板句子各写一份,手机按自己的语言挑。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from mosael_formats.i18n import LOCALES

from app.core.i18n import render_message, t
from app.db.models import AgentMessage, AgentSession, Job, ToolConfirmation, Workspace
from app.domain import cloud_binding
from app.domain.agent.confirmable.registry import tool_spec
from app.domain.jobs.catalog import FALLBACK_LABEL_KEY, job_kind

VERSION = 1
TITLE_MAX = 80
SUBTITLE_MAX = 80
BODY_MAX = 160
#: 回复的开头留多少字(两三句,待拍板 2)。
REPLY_EXCERPT_MAX = 140
#: 这些任务做出来的是一件「作品」(创作页上那张卡):点开直达那件作品。其余任务手机上没有专门的一页,只打开 App。
WORK_KINDS = frozenset({"ai_generation", "tts", "podcast"})

Detail = dict[str, Any]


@dataclass(frozen=True)
class Reply:
    """一轮对话收尾时要说的:对话、是谁的、这一轮多久、回了什么。"""

    session_id: str
    user_id: str
    message_id: str
    seconds: float
    failed: bool
    detail: Detail


# ---------------------------------------------------------------- 三种通知

def job_detail(db: Session, job_id: str) -> Detail | None:
    """一个做完 / 失败的顶层任务:标题是它的名字(`payload.subject`,没有就是任务种类),正文是「种类 + 结果」加它自己那句话。"""
    job = db.get(Job, job_id)
    if job is None:
        return None
    meta = job_kind(job.kind)
    label_key = meta.label_key if meta.kind else FALLBACK_LABEL_KEY
    subject = str((job.payload or {}).get("subject") or "").strip()
    failed = job.status == "failed"

    def text(locale: str) -> dict[str, str]:
        label = t(label_key, locale)
        lead = t("pushJobFailedLead" if failed else "pushJobDoneLead", locale, kind=label)
        said = _rendered(job.error_key, job.error_params, job.error, locale) if failed else \
            _rendered(job.message_key, job.message_params, job.message, locale)
        return {"title": subject or label, "body": f"{lead} · {said}" if said else lead}

    link = {"to": "work", "workspace": job.workspace_id, "job": job.id} if job.kind in WORK_KINDS else None
    return _detail(db, job.workspace_id, text, thread=f"jobs:{job.workspace_id}", link=link)


def confirmation_detail(db: Session, card_id: str) -> Detail | None:
    """一张等批的确认卡:标题是发起它的对话,正文是卡上那句话(「删除 3 个素材」)。外部智能体开的卡没有对话。"""
    card = db.get(ToolConfirmation, card_id)
    if card is None:
        return None
    conversation = db.get(AgentSession, card.session_id) if card.session_id else None

    def text(locale: str) -> dict[str, str]:
        title = conversation.title if conversation is not None else t("pushConfirmationUntitled", locale)
        return {"title": title, "body": _rendered(card.summary_key, card.summary_params, card.summary, locale)
                or t("pushConfirmationBody", locale)}

    link = _conversation_link(conversation) if conversation is not None else None
    detail = _detail(db, card.workspace_id, text, thread="confirmations", link=link)
    if decidable_from_notification(card):
        detail["decide"] = {"workspace": card.workspace_id, "card": card.id}
    return detail


def decidable_from_notification(card: ToolConfirmation) -> bool:
    """这张卡能不能在通知上一按就定:还在等、而且卡上没有要人拨的开关(见模块说明)。"""
    spec = tool_spec(card.tool)
    return card.status == "pending" and not (spec is not None and spec.choices)


def reply_of(db: Session, session_id: str, *, at: datetime) -> Reply | None:
    """刚收尾的那一轮:最后一条智能体消息的开头(出错时是出错原因)。没有主人的、飞书来的对话不说。"""
    conversation = db.get(AgentSession, session_id)
    if conversation is None or not conversation.owner_user_id or conversation.origin == "feishu":
        return None
    reply = _latest(db, session_id, "assistant")
    if reply is None:
        return None
    asked = _latest(db, session_id, "user")
    seconds = (at - asked.created_at).total_seconds() if asked is not None else 0.0
    failed = bool(reply.error)

    def text(locale: str) -> dict[str, str]:
        body = excerpt(reply.error or "", BODY_MAX) if failed else excerpt(reply.content, REPLY_EXCERPT_MAX)
        lead = t("pushReplyFailedLead", locale)
        return {"title": conversation.title, "body": (f"{lead} · {body}" if body else lead) if failed
                else (body or t("pushReplyBody", locale))}

    detail = _detail(db, conversation.workspace_id, text, thread=f"chat:{conversation.id}",
                     link=_conversation_link(conversation))
    return Reply(session_id=session_id, user_id=conversation.owner_user_id, message_id=reply.id, seconds=seconds, failed=failed,
                 detail=detail)


# ---------------------------------------------------------------- 回复的开头

_CODE_BLOCK = re.compile(r"```.*?(```|$)", re.S)
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_LINE_MARK = re.compile(r"^\s{0,3}(#{1,6}\s+|>\s?|[-*+]\s+|\d+[.)]\s+)", re.M)
_EMPHASIS = re.compile(r"(\*\*|__|\*|_|~~|`)")
_SPACE = re.compile(r"\s+")


def excerpt(markdown: str, limit: int) -> str:
    """Markdown → 锁屏上的一段话:去掉代码块、链接只留文字、去掉标题 / 列表 / 强调记号,空白并成一个;太长截断带省略号。"""
    text = _CODE_BLOCK.sub(" ", markdown)
    text = _IMAGE.sub(r"\1", text)
    text = _LINK.sub(r"\1", text)
    text = _LINE_MARK.sub("", text)
    text = _EMPHASIS.sub("", text)
    text = _SPACE.sub(" ", text).strip()
    return _clip(text, limit)


# ---------------------------------------------------------------- 共用

def _detail(db: Session, workspace_id: str, text, *, thread: str, link: dict[str, str] | None) -> Detail:
    """补上 subtitle(电脑名 · 工作区名)、裁好长度。"""
    workspace = db.get(Workspace, workspace_id)
    subtitle = " · ".join(part for part in (cloud_binding.device_name(), workspace.name if workspace else "") if part)
    texts = {}
    for locale in LOCALES:
        entry = text(locale)
        texts[locale] = {
            "title": _clip(entry["title"], TITLE_MAX),
            "subtitle": _clip(subtitle, SUBTITLE_MAX),
            "body": _clip(entry["body"], BODY_MAX),
        }
    return {"v": VERSION, "text": texts, "thread": thread, "link": link}


def _conversation_link(conversation: AgentSession) -> dict[str, str]:
    return {"to": "conversation", "workspace": conversation.workspace_id, "id": conversation.id}


def _latest(db: Session, session_id: str, role: str) -> AgentMessage | None:
    return db.scalar(
        select(AgentMessage)
        .where(AgentMessage.session_id == session_id, AgentMessage.role == role)
        .order_by(AgentMessage.created_at.desc(), AgentMessage.id.desc())
        .limit(1)
    )


def _rendered(key: str | None, params: dict[str, Any] | None, fallback: str | None, locale: str) -> str:
    """落库的那句话按这一种语言重新渲染(和 JobOut、ConfirmationOut 同一条规矩);没有 key 的原样用。"""
    return (render_message(key, locale, params or {}) if key else (fallback or "")).strip()


def _clip(text: str, limit: int) -> str:
    text = text.strip()
    return text if len(text) <= limit else f"{text[: limit - 1].rstrip()}…"
