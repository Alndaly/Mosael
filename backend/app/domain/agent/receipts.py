"""后台任务干完之后,把回执送回发起它的那次对话。

智能体提交一次生成之后就断了线索:它只知道「提交成功」,不知道跑完没有。表现是两种,
哪一种都不好 —— 要么反复 get_job 轮询(用户看着它一遍遍查同一件事),要么干脆当作没这回事,
让用户自己回来问「好了吗」。而任务这一层本来就知道自己什么时候结束。

**方向是反的:任务不认识智能体,是这里认识任务。** 登记在装配层(app/main.py),和
tts_runtime_config 那条同一个做法 —— 发布、导出、转写都建任务,它们没有一个该因为
「智能体也许想知道」而依赖智能体域。

**回执不是用户消息。** 此前它借用户的名义进会话(post_user_message + from_job),会话正忙就进了排队:
输入框上方排出七八条「已完成」,带着 Steer 和删除,这一轮之后又每条各跑一轮。现在它落成自己的角色
(host.JOB_RECEIPT_ROLE),怎么交给智能体见 host.post_job_receipt。
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import render_message, tr
from mosael_formats.i18n import DEFAULT_LOCALE
from app.db.models import AgentMessage, AgentSession, GenerationJob, Job, User
from app.domain.agent import host
from app.domain.jobs.catalog import FALLBACK_LABEL_KEY, job_kind
from app.domain.jobs import register_receipt_deliverer
from app.domain.jobs.constants import CANCELLED, TERMINAL_STATUSES

logger = logging.getLogger(__name__)

RECEIPT_KIND = "agent_session"


def receipt_to_session(session_id: str) -> dict[str, Any]:
    """建任务时写进 payload 的那一小块。"""
    return {"kind": RECEIPT_KIND, "session_id": session_id}


def produced_asset_ids(job: Job) -> list[str]:
    """这个任务做出来的素材。没成功的什么都没做出来。

    要覆盖**所有**任务种类,而它们的产出形状本来就不同:渲染、配音一次出一份(asset_id),生成可能出多份
    (asset_ids —— 图像接口的 n)。两个都读,不是兼容旧字段,是这两种形状同时真实存在。
    """
    if job.status != "succeeded":
        return []
    result = job.result or {}
    ids = [str(one) for one in (result.get("asset_ids") or []) if one]
    if not ids and result.get("asset_id"):
        ids = [str(result["asset_id"])]
    return ids


#: 回执要带上「能定位到生成记录」的那几类任务。它们各有一条生成记录,记录里记着这次生成的会话 ——
#: 界面靠它打开那条创作记录、并在可免费取回时摆「重新取回」。
RECORD_JOB_KINDS = ("ai_generation", "tts", "podcast")

#: 给模型读的那一句里,任务名最多这么长。截断要**带省略号** —— 硬切会让「这是两个任务吗」变成一个
#: 看不出来的问题;完整的那一份在 payload.subject 里,界面用 Truncate 显示。
SUBJECT_PREVIEW_CHARS = 80


def _subject(job: Job) -> str:
    """这个任务的完整名字。

    生成任务的完整提示词在同一个 payload 的 `request.prompt` 里,优先读那一份:建任务处
    (`generation.operations`)现在存的是完整原文,但此前落库的旧任务 `subject` 只有前 80 字,
    而 `request.prompt` 一直是原文。其余任务种类(渲染、配音、发布……)passthrough。
    """
    payload = job.payload or {}
    request = payload.get("request")
    if isinstance(request, dict):
        prompt = request.get("prompt")
        if isinstance(prompt, str) and prompt.strip():
            return prompt.strip()
    return str(payload.get("subject") or "").strip()


def _preview(subject: str) -> str:
    if len(subject) <= SUBJECT_PREVIEW_CHARS:
        return subject
    return f"{subject[: SUBJECT_PREVIEW_CHARS - 1].rstrip()}…"


def _source_asset_count(job: Job) -> int:
    """这次生成挂了几份素材(`request.source_assets`)。回执只说**份数**,不带正文 —— 那段正文是喂给
    模型的拼装文本(见 generation.operations._create_generation_job),不是「用户要什么」。"""
    request = (job.payload or {}).get("request")
    assets = request.get("source_assets") if isinstance(request, dict) else None
    return len(assets) if isinstance(assets, list) else 0


def _kind_label(kind: str) -> str:
    """任务种类的名字,**按当前语言**。落库那边只存 kind(见 receipt_payload),这里才翻。"""
    meta = job_kind(kind)
    return tr(meta.label_key if meta.kind else FALLBACK_LABEL_KEY)


def _fallback_subject(job: Job) -> str:
    """`subject` 为空(用户没写提示词)时,给模型读的那句自己说清「这是哪来的」:种类 + 素材份数,
    没有份数就只说种类。按当前语言拼 —— 不往数据里写一句带语言的话。"""
    label = _kind_label(job.kind)
    count = _source_asset_count(job)
    return tr("jobSubject_fromAssets", count=count, kind=label) if count else label


def semantic_qa_summary(job: Job) -> dict[str, Any] | None:
    """导出语义视觉质检的稳定摘要（给模型回执和任务详情卡共用）。

    结果本身是尽力而为的：只有渲染/导出任务会带 `result.semantic_qa`；没有就返回 None，
    其他任务种类的回执保持原样。
    """
    result = job.result or {}
    qa = result.get("semantic_qa")
    if not isinstance(qa, dict):
        return None
    out: dict[str, Any] = {"status": str(qa.get("status") or "")}
    for key in ("verdict", "summary", "reason", "error"):
        value = qa.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()[:500]
    raw_issues = qa.get("issues")
    if isinstance(raw_issues, list):
        issues: list[dict[str, Any]] = []
        for item in raw_issues[:12]:
            if not isinstance(item, dict):
                continue
            row: dict[str, Any] = {}
            for key in ("severity", "code", "note"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    row[key] = value.strip()[:500]
            at = item.get("at_seconds")
            if isinstance(at, (int, float)) and not isinstance(at, bool):
                row["at_seconds"] = round(float(at), 2)
            if row:
                issues.append(row)
        if issues:
            out["issues"] = issues
    return out


def _semantic_qa_sentence(job: Job) -> str:
    """把质检结果压成一句给模型读的回执；pass 也要说一声，warn/fail 要指向 get_job。"""
    qa = semantic_qa_summary(job)
    if not qa or qa.get("status") != "ok":
        return ""
    verdict = str(qa.get("verdict") or "").strip()
    if verdict == "pass":
        return "语义质检通过。"
    summary = str(qa.get("summary") or "").strip()
    issues = qa.get("issues")
    count = f",{len(issues)} 条问题" if isinstance(issues, list) and issues else ""
    lead = f"语义质检 {verdict or '未判定'}{count}:{summary}" if summary else f"语义质检 {verdict or '未判定'}{count}"
    return f"{lead};请用 get_job 查看 issues 并决定是否修改。"


def _reason(job: Job) -> str:
    """失败原因。**带 key 的按缺省语言渲染给模型读**,不把渲染结果写进回执 payload ——
    界面在出口用 error_key/error_params 按请求方的语言重翻(见 api/schemas/agent.AgentMessageOut)。
    """
    said = str(job.error or "").strip()
    if said:
        return said
    key = str(job.error_key or "")
    if key:
        return render_message(key, DEFAULT_LOCALE, dict(job.error_params or {}))
    return str(job.message or "").strip()


def _summarize(job: Job) -> str:
    """回执的正文 —— **给模型读的那一句**。界面的任务卡读 payload(按当前语言重排),不读这一句。

    名字超过一句的长度时带省略号截到一句:模型要认出是哪个任务,不是把整段提示词再读一遍。
    用户没写提示词时(`subject` 空)不拿喂给模型的整段正文顶上去:按当前语言 + 任务种类 + 素材份数
    说清这是哪来的(见 `_fallback_subject`)。
    """
    subject = _subject(job)
    what = f"「{_preview(subject)}」" if subject else f"「{_fallback_subject(job)}」"
    if job.status == "succeeded":
        ids = produced_asset_ids(job)
        # 素材 id 是模型下一步真正要用的东西(插进时间线、当下一次生成的首帧)。
        # 只说「完成了」的话,它还得再查一次任务才拿得到。
        tail = f",素材 id:{'、'.join(ids)}" if ids else ""
        qa = _semantic_qa_sentence(job)
        return f"{what}已完成{tail}。{qa}" if qa else f"{what}已完成{tail}。"
    if job.status == CANCELLED:
        # 被停下的不是失败(ADR 0049):说成「失败了」,智能体会当成一次该重试的失败。它会不会有结果了 —— 不会,所以照样说一声。
        return f"{what}已取消。"
    reason = _reason(job)
    return f"{what}失败了{f':{reason}' if reason else ''}。"


def receipt_payload(db: Session, job: Job, *, subject: str, asset_ids: list[str]) -> dict[str, Any]:
    """回执落库时带出去的**结构化事实**。界面据此画任务卡,模型读的是 `_summarize` 那一句。

    `error_key` / `error_params` 是失败原因的唯一来源(带 key 的失败不把渲染好的句子存进来:那句话
    落库就把语言冻死了,而这张卡要在切语言之后仍是当前语言)。`subject` 是完整的 —— 界面用 Truncate,
    不在数据层切。

    `source_asset_count` 是一个**结构**(这次挂了几份素材):`subject` 为空时,界面 / 给模型读的那句
    拿它和种类名按当前语言自己拼一句。这里不存拼好的句子,也就不把语言冻进库里。
    """
    source = job.payload or {}
    payload: dict[str, Any] = {
        "job_id": job.id,
        "asset_ids": asset_ids,
        "kind": job.kind,
        "status": job.status,
        "subject": subject,
        "source_asset_count": _source_asset_count(job),
        "error_key": str(job.error_key or ""),
        "error_params": dict(job.error_params or {}),
        #: 没有 key 的失败是第三方的原话(我们翻不了),原样带着。
        "error": "" if job.error_key else str(job.error or ""),
        "workspace_id": job.workspace_id,
        "undelivered": False,
    }
    qa = semantic_qa_summary(job)
    if qa is not None:
        payload["semantic_qa"] = qa
    if job.kind in RECORD_JOB_KINDS:
        generation = db.scalar(select(GenerationJob).where(GenerationJob.job_id == job.id))
        if generation is not None:
            payload["generation_id"] = generation.id
        generation_session = generation.session_id if generation is not None else None
        session_id = generation_session or source.get("session_id")
        if isinstance(session_id, str) and session_id:
            payload["generation_session_id"] = session_id
    project_id = source.get("project_id")
    if isinstance(project_id, str) and project_id:
        payload["project_id"] = project_id
    return payload


def deliver(db: Session, job: Job, receipt: dict[str, Any]) -> None:
    # 智能体自己已经盯着它跑完了(见 acknowledge_seen):再送一句只会让它多跑一轮去说「收到」。
    if receipt.get("seen"):
        return
    session = db.get(AgentSession, str(receipt.get("session_id") or ""))
    if session is None:
        return
    # 回执交给智能体之后,那一轮以谁的身份跑:建这个任务的那个人。会话是私人的,而起一轮要一个主体来
    # 铸服务令牌 —— 拿不到人就不送,而不是找一个凑数的。
    owner = db.get(User, str(job.created_by or "")) if job.created_by else None
    if owner is None:
        logger.warning("job %s 的回执没送:任务没有归属人", job.id)
        return
    subject = _subject(job)
    asset_ids = produced_asset_ids(job)
    host.post_job_receipt(
        db,
        session,
        _summarize(job),
        owner,
        job_id=job.id,
        payload=receipt_payload(db, job, subject=subject, asset_ids=asset_ids),
    )


def acknowledge_seen(db: Session, _user: User, job_id: str, session_id: str) -> None:
    """智能体在这次对话里**亲眼看到**这个任务到了终态(get_job 查到的):它的回执就不必再送了。

    回执是给「提交之后就断了线索」的那种情况的。智能体一直在轮询、已经拿到结果接着做完了的话,那句回执
    还是会来 —— 它在这一轮跑着的时候到,等这一轮结束又交给智能体跑一轮,智能体回一句
    「收到,这正是刚才那次解析的回执,不需要再做别的处理」(用户截图:「这种回执本身智能体调用 job 获取结果中
    就有了的吧,为何还会独立显示」)。

    两个先后都要管:回执已经落库、还没交给智能体 —— 拿掉它;还没送 —— 在任务上记一笔,送的时候跳过。
    只认发给**这次对话**的回执:别的会话起的任务,这里看一眼不代表那边知道了。
    """
    job = db.get(Job, job_id)
    if job is None or job.status not in TERMINAL_STATUSES:
        return
    receipt = (job.payload or {}).get("receipt")
    if not isinstance(receipt, dict) or receipt.get("kind") != RECEIPT_KIND or receipt.get("session_id") != session_id:
        return
    if not receipt.get("seen"):
        job.payload = {**(job.payload or {}), "receipt": {**receipt, "seen": True}}
    waiting = db.scalars(
        select(AgentMessage).where(AgentMessage.session_id == session_id, AgentMessage.role == host.JOB_RECEIPT_ROLE)
    )
    for message in waiting:
        payload = message.payload or {}
        if payload.get("undelivered") and payload.get("job_id") == job.id:
            db.delete(message)


def install() -> None:
    register_receipt_deliverer(RECEIPT_KIND, deliver)
