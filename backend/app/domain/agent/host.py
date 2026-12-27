from __future__ import annotations

import json
import logging
import math
import threading
import time
from datetime import timedelta
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, defer

from app.ai.sidecar.pi_client import SidecarError, TurnResult
from app.domain.agent.prompt import (
    _attached_images,
    _prompt_snapshot,
    _prompt_with_context,
    build_system_prompt,
    job_receipts_prompt,
    origin_marker_for,
    session_title,
    user_prompt,
    with_origin_envelope,
)
from app.domain.agent.stream import (
    get_stream_state,
    _stream_append,
    _stream_finish,
    _stream_reset,
    _stream_segment_boundary,
    _stream_segment_reset,
    _stream_segment_snapshot,
    _stream_thinking,
    _stream_tool_event,
    _stream_turn_id,
    _timeline_for_payload,
)
from app.domain.agent import card_expiry, computer_use, origins, titles, turn_scheduler
from app.domain.agent.places import STUDIO_PLACE, Place
from app.domain.agent.sessions import writable_session
from app.domain.agent.textclean import decode_byte_fallback
from app.domain.agent.subagent_model import SubagentModel, choose_subagent_model
from app.domain.agent.turn_runtime import turn_runtime
from app.domain.providers import (
    models as provider_models,
    credentials as provider_credentials,
    selection as providers_selection,
)
from app.domain.providers.runtime import sees_images, sidecar_provider
from app.domain.context_meter import CHARS_PER_TOKEN, context_breakdown, context_tokens
from app.domain.providers.model_limits import fallback_context_window
from app.core.config import settings
from app.core.db import SessionLocal
from app.core.unit_of_work import after_commit, unit_of_work
from app.core.i18n import LocalizedError, get_current_locale, set_current_locale, tr
from app.domain.agent.hooks import firing as hook_firing
from app.domain.agent.hooks.catalog import HookEvent
from app.core.security import mint_service_session, revoke_session
from app.db.models import AgentMessage, AgentSession, Job, ToolConfirmation, User, now
from app.db.agent_turn_events import (
    delete_turn_events,
    delete_turn_events_through,
    discard_turn_events,
    latest_turn_id,
    prune_turn_events,
    timeline_for_session,
)
from app.core.token_estimate import estimate_text_tokens
from app.domain.billing.usage import billable
from app.domain.agent.tools.manifest import agent_tool_specs, visible_tool_specs

"""
Agent host (plan §16 + user decision): sessions and messages live in Mosael;
each turn drives a specialized external agent CLI whose only write path into
Mosael is the MCP tool surface guarded by confirmation cards.
"""

logger = logging.getLogger(__name__)


# Live token streams for in-flight turns, keyed by session id.

#: Turn threads carry this name so callers can find and drain them.
#: A turn runs in a daemon thread that keeps writing to the DB after the request that started it
#: returned. That is fine in production — the process outlives the turn. It is NOT fine for a test
#: harness that drops and recreates the schema between tests: a leftover turn then writes into a
#: half-rebuilt database, which surfaces as a FOREIGN KEY failure inside the turn, a stale-schema
#: `duplicate column` during migration, or another test's message appearing in this test's list.
#: See `wait_for_idle_turns` and its use in tests/util.fresh_client.
TURN_THREAD_NAME = "agent-turn"

def wait_for_idle_turns(timeout: float = 5.0) -> bool:
    """Block until no agent turn thread is running. Returns False if `timeout` ran out.

    Exists for the test harness, which must not tear the schema down under a live turn. Production
    never needs it — nothing there rebuilds the database mid-flight.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        alive = [t for t in threading.enumerate() if t.name == TURN_THREAD_NAME and t.is_alive()]
        if not alive and turn_scheduler.idle():
            return True
        if alive:
            alive[0].join(timeout=min(0.2, max(0.0, deadline - time.monotonic())))
        else:
            time.sleep(0.01)
    return turn_scheduler.idle() and not any(t.name == TURN_THREAD_NAME and t.is_alive() for t in threading.enumerate())


#: 这一轮因为「没有可用的对话模型」没跑起来(SidecarError.code)。界面据此在失败气泡上给一个去设置的按钮。
NO_CHAT_MODEL = "no_chat_model"


def resolve_chat_provider(
    db: Session, provider_profile_id: str | None, model: str, *, user_id: str | None
) -> tuple[dict | None, str | None, object | None]:
    """pi 适配器的供应商三级解析:会话选定 → 「对话」能力默认 → 第一个启用供应商。
    AI Studio 与飞书共用 — 飞书早先裸调 run_turn 不带 provider,配好了供应商也
    永远报「未配置」,就是漏了这一步。返回 (provider_dict, model, profile)。"""


    profile = None
    if provider_profile_id:
        profile = providers_selection.resolve_connection(db, "", provider_profile_id, user_id=user_id)
    if profile is None:
        # 默认解析已经是模型粒度的:拿到的是一行模型,连接就在它身上。
        default = provider_models.resolve_default(db, "chat", user_id)
        if default is not None:
            profile = provider_credentials.resolve_connection(db, default.profile, user_id)
            model = model or default.model_id
    if profile is None:
        # **不再回退到"第一个启用的连接"。** 那个兜底的失败方式跑出来过:界面显示 DeepSeek、
        # 回答却是「我是 Kimi」—— 碰巧第一个是订阅计划连接,而订阅走它自己的 provider 定义
        # (自带身份、自带思考)。没有默认就说没有,这句话用户看得懂;悄悄换一个他看不懂。
        # **气泡上就说原因**(`human`):不带的话气泡退回「执行失败,请稍后重试」,原因藏在「错误详情」里 —— 而重试永远不会好。
        # `code` 让界面在气泡上给一个去设置的按钮。
        raise SidecarError("agentErr_noChatModelChosen", human=tr("agentErr_noChatModelChosen"), code=NO_CHAT_MODEL)
    if not (model or "").strip():
        # 没指定模型时用这条连接下第一个能对话的模型。default_model 那个字段正在退场 ——
        # 它是"一档案一模型"时代的写法,同一条连接有多个对话模型时它给不出答案。
        for candidate in provider_models.list_models(db, profile.id, enabled_only=True):
            if "chat" in provider_models.effective_capabilities(candidate):
                model = candidate.model_id
                break
    agent_model = (model or provider_models.model_id_for(db, profile, "chat")).strip()
    # A profile with no usable model would otherwise reach the sidecar as model=""
    # and come back as a silent empty turn.
    if not agent_model:
        message = tr("agentErr_connectionNoModel", name=profile.name)
        raise SidecarError(message, human=message, code=NO_CHAT_MODEL)
    provider_dict = sidecar_provider(db, profile, agent_model)
    return provider_dict, agent_model, profile





















def _usage_from_started(started: float, first_token_at: float | None = None) -> dict:
    """这一轮的耗时。**测不到的不写进去** —— 缺键和 0 是两回事,前端据此显示「—」而不是「0.0s」。"""
    usage = {"duration_seconds": round(max(0.0, time.monotonic() - started), 1)}
    if isinstance(first_token_at, (int, float)):
        # 从轮开始算起,而不是从请求发出算起:准备提示词、装配上下文的时间,用户也在等。
        usage["first_token_seconds"] = round(max(0.0, first_token_at - started), 2)
    return usage


def _turn_metering(prompt: str, text: str, adapter_usage: dict | None = None) -> dict:
    metering = dict(adapter_usage or {})
    metering.setdefault("requests", 1)
    metering.setdefault("input_characters", len(prompt))
    metering.setdefault("output_characters", len(text))
    has_token_usage = any(
        key in metering
        for key in (
            "token",
            "tokens",
            "total_token",
            "total_tokens",
            "input_token",
            "input_tokens",
            "prompt_tokens",
            "output_token",
            "output_tokens",
            "completion_tokens",
        )
    )
    if not has_token_usage:
        input_tokens = estimate_text_tokens(prompt)
        output_tokens = estimate_text_tokens(text)
        metering["input_tokens"] = input_tokens
        metering["output_tokens"] = output_tokens
        metering["total_tokens"] = input_tokens + output_tokens
        metering["token_estimate"] = True
    return metering


def default_adapter() -> str:
    """智能体运行时。目前只有 pi(agent-sidecar 里嵌 pi-agent-core)。

    这里保留一层间接:会话表记着自己是被哪个运行时跑的,换运行时时旧会话仍能被正确解读。
    曾经还有一条「把 Claude Code CLI 当后端」的路(--mcp-config 起子进程),因为长期没人走、
    且缺少会话归属与工具回调而删除。
    """
    return "pi"


def create_session(
    db: Session,
    *,
    workspace_id: str,
    home: Place,
    origin: str = "ui",
    external_key: str | None = None,
    title: str = "新对话",
    adapter: str | None = None,
    provider_profile_id: str | None = None,
    model: str | None = None,
) -> AgentSession:
    """`home`:在哪开的(见 domain/agent/places)。校验由调用方做 —— 界面来的经 use_cases.start_session。

    不提交,跟随调用方的事务:界面建会话时草稿上选好的设置在同一个事务里写进去,哪一项不合规整个不建(见 routes/agent)。
    """
    session = AgentSession(
        workspace_id=workspace_id,
        home_kind=home.kind,
        home_id=home.id,
        origin=origin,
        external_key=external_key,
        title=title,
        title_source=titles.initial_source(title),
        adapter=adapter or default_adapter(),
        provider_profile_id=provider_profile_id,
        model=model or None,
    )
    db.add(session)
    db.flush()
    return session


def append_message(
    db: Session, session_id: str, *, role: str, content: str, error: str | None = None
) -> AgentMessage:
    """往会话里追加一条消息(不 commit,跟随调用方事务)。

    AgentMessage 行只在 agent 归属方创建(ownership.py)——飞书等集成经这里写,
    不直接构造模型。"""
    message = AgentMessage(session_id=session_id, role=role, content=content, error=error)
    db.add(message)
    return message


def get_or_create_external_session(
    db: Session, *, workspace_id: str, origin: str, external_key: str, title: str
) -> AgentSession:
    """外部入口(飞书的一个会话)各自那条长期会话:按 external_key 找回,没有就建。家是 AI Studio(ADR 0044 §9):
    它们不进界面清单,消息也不带 `place`,这一轮的工具按家发。
    `origin` 说是从哪来的 —— 飞书会话不给 bypass 之类的规则按它判(见 autopilot.set_permission_mode)。"""
    existing = db.scalar(select(AgentSession).where(AgentSession.external_key == external_key))
    if existing is not None:
        return existing
    # 首条消息并发到达时两个线程都会看到“还不存在”。唯一键(见 AgentSession.external_key)
    # 负责裁决;**输的那一方不能把线程带走** —— 用保存点接住 IntegrityError,重新读赢家写的行。
    try:
        with db.begin_nested():
            return create_session(
                db, workspace_id=workspace_id, home=STUDIO_PLACE, origin=origin, external_key=external_key, title=title,
            )
    except IntegrityError:
        existing = db.scalar(select(AgentSession).where(AgentSession.external_key == external_key))
        if existing is None:
            raise
        return existing


class HostError(LocalizedError, RuntimeError):
    """排队消息之类的请求做不了。带文案 key(`agentErr_*`),按请求方的语言翻。"""


def unseen_since_last_success(db: Session, session: AgentSession) -> str:
    """失败的那几轮,模型其实从来没见过 —— 把它们如实补给它。

    模型的记忆是 `session.adapter_state`(pi 序列化的消息)。成功的回合会回存它;失败的回合**拿得到就也回存**
    (sidecar 交回了失败现场,见下面 SidecarError 那条 except,落库时记 `memory_saved`),拿不到(sidecar 整个没了、
    准备阶段就失败)才不碰。后一种一失败,界面上的对话和模型的对话就分叉:用户看得见自己说过的话和那条「执行失败」,
    模型两样都没有,它的记忆停在最后一次成功的回合。

    真机上的样子是:用户说「再试一次」,模型答「这句含义不太明确」,然后照着**上一次成功**那轮的话题往下推。

    这里不替它重放那次请求(那是用户的决定,不是我们的),只把丢掉的那一段说清楚:当时说了什么、失败在哪。

    **记忆已经回存的那几轮不再重述**:它们的用户消息和做过的工具调用都在记忆里,再说一遍「你没见过这些」,同一个请求就在
    模型眼前出现两次、还被告知从没处理过 —— 它会把已经做成的部分再做一遍(建工作流、生成……)。对这种轮只补一句它没见过
    的那件事:那一轮中途失败了、为什么。没有失败就返回空串,一个字都不加。
    """
    last_ok = db.scalar(
        select(AgentMessage.created_at)
        .where(
            AgentMessage.session_id == session.id,
            AgentMessage.role == "assistant",
            AgentMessage.error.is_(None),
        )
        .order_by(AgentMessage.created_at.desc())
        .limit(1)
    )
    stmt = select(AgentMessage).where(
        AgentMessage.session_id == session.id,
        AgentMessage.role.in_(("user", "assistant")),
    )
    if last_ok is not None:
        stmt = stmt.where(AgentMessage.created_at > last_ok)
    rows = list(db.scalars(stmt.order_by(AgentMessage.created_at)).all())
    unseen: list[str] = []
    #: 还没落定归属的用户消息:后面跟的是「记忆已回存」的失败轮,它们就在记忆里;跟的是没回存的失败轮,它们没见过。
    said: list[str] = []
    interrupted = ""
    for row in rows:
        if row.role == "user":
            said.append(f"· 用户说:{(row.content or '').strip()[:300]}")
        elif row.error:
            if (row.payload or {}).get("memory_saved"):
                said.clear()
                unseen.clear()
                interrupted = row.error.strip()[:300]
            else:
                unseen.extend(said)
                said.clear()
                unseen.append(f"· 那一轮失败了:{row.error.strip()[:300]}")
    parts: list[str] = []
    if interrupted:
        parts.append(
            "【上一轮中途失败了】原因:" + interrupted + "\n那一轮做过的步骤(工具调用和结果)都在你的记忆里 —— "
            "接着做之前先看清哪些已经做成,不要把做成的再做一遍。"
        )
    if unseen:
        parts.append(
            "【上面这些你没有见过】下面几轮因为执行失败,没有进入你的对话记忆 —— "
            "它们在用户的界面上是可见的,所以他会以为你知道:\n"
            + "\n".join(unseen)
            + "\n如果这次的消息是在指代它们(比如「再试一次」),按这段来理解;不要说你不明白他在说什么。"
        )
    return "\n\n".join(parts)




#: 引用清单里每一类叫什么、该用哪个工具去读。**说出工具名**是有意的:只给 id 的话,
#: 模型得先猜"笔记要用哪个工具",而猜错一次就是一轮白跑。


#: 每一类去哪张表里找。用来核对"这个 id 现在还在不在、在不在这个工作区里"。










#: 一条消息**从哪儿来**。key 是落在 payload 里的标记名,值是给模型看的那句信封。
#:
#: 摊成一张表是因为信封此前在两个地方各拼了一遍(直发一处、排队一处):加第二种来源时,
#: 漏改的那一处不会报错 —— 模型只是收到一条没头没尾的消息,不知道是谁说的。






#: 后台任务的回执落库用的角色。**它不是用户消息**:此前回执借用户的名义进会话(role=user + from_job),
#: 会话正忙时就带着 queued 进了排队 —— 输入框上方排出七八条「「配音 3」已完成」,带着 Steer 和删除,
#: 这一轮结束后又每条各跑一轮(用户截图)。现在它有自己的角色:不进队列,界面画成一行任务通知。
#:
#: payload:`job_id`(哪个任务)、`asset_ids`(它做出来的素材,没做出来是空表 —— 界面把它们画进接着这条回执的
#: 那一轮回答里:智能体说「图片已生成」,图就在那句话下面,见前端 turnOutputs.receivedAssetIds);还没交给智能体的
#: 另带 `undelivered: true` 和 `deliver_as`(以谁的身份跑那一轮 —— 建任务的人,和排队消息的 queued_by 同一个理由:
#: 后台线程没有请求可以认人)。
JOB_RECEIPT_ROLE = "job_receipt"


def _waiting(session_id: str):
    """「这个会话有东西在等下一轮」的条件:有人排了话(而且没被停止扣下,见 `_hold_queue`),或者有回执还没交给智能体。"""
    return exists().where(
        AgentMessage.session_id == session_id,
        or_(
            and_(
                AgentMessage.role == "user",
                AgentMessage.payload["queued"].as_boolean().is_(True),
                AgentMessage.payload["held"].as_boolean().is_not(True),
            ),
            and_(AgentMessage.role == JOB_RECEIPT_ROLE, AgentMessage.payload["undelivered"].as_boolean().is_(True)),
        ),
    )


def _claim_idle_session(db: Session, session_id: str, *, only_if_queued: bool = False) -> bool:
    """Atomically reserve the session for exactly one direct sender or queue drain.

    Reading ``session.status`` and assigning it later is not a claim: another request can start a
    turn in that gap. Keep the conditional update in one shared primitive so the direct-message
    and drain paths cannot drift back to different locking rules.

    ``only_if_queued``(队列 drain 用):**有东西在等才抢**(排队的话、没送的回执),和「是不是空闲」写在
    同一条条件更新里。此前 drain 是先抢(置 running 并提交)、再看队列、空的再放回 idle —— 每一轮结束后
    都有一小段「没有任何一轮在跑,会话却显示 running」:界面上闪一下「思考中」,CI 里
    test_turn_error_becomes_assistant_error_message 时不时正好读到这一刻。先看队列再抢也不行,
    那正是两个 drain 抢同一条消息的缝;两个条件交给数据库一步裁决,缝就没了。
    """
    claim = update(AgentSession).where(AgentSession.id == session_id, AgentSession.status != "running")
    if only_if_queued:
        claim = claim.where(_waiting(session_id))
    return bool(db.execute(claim.values(status="running")).rowcount)


def _undelivered_receipts(db: Session, session: AgentSession) -> list[AgentMessage]:
    """还没交给智能体的回执,按到达先后。"""
    rows = db.scalars(
        select(AgentMessage)
        .where(AgentMessage.session_id == session.id, AgentMessage.role == JOB_RECEIPT_ROLE)
        .order_by(AgentMessage.created_at)
    )
    return [row for row in rows if (row.payload or {}).get("undelivered")]


def _hand_over_receipts(db: Session, session: AgentSession, *, before_user: bool) -> tuple[str, list[str]]:
    """把还没送的回执**一次**交出去:标成已送、时间戳改成现在,返回 (给模型的段落, 回执消息 id)。

    时间戳改成交出去的这一刻,和 `_unqueue` 同一个理由:对话按 created_at 排,回执落库时那一轮还在跑,
    它的回答要到这一轮结束才落库 —— 不改的话回执排在那个回答**前面**,读起来像回答之前就收到了。
    界面在这期间把它们画在正在跑的那一轮下面(见前端 CanvasAgentChat / ChatWorkspace),交出去之后
    的位置和那时一致。

    id 要跟着交给 `_start_turn`:模型第一次产生正文/思考/工具事件时才算真正消费了回执;重启时
    只有没被消费的回执才需要重投。不能只看“是不是最后一条消息”—— 起跑后马上会有一条流式草稿。
    """
    receipts = _undelivered_receipts(db, session)
    for receipt in receipts:
        payload = dict(receipt.payload or {})
        payload.pop("undelivered", None)
        payload.pop("deliver_as", None)
        receipt.payload = payload
        receipt.created_at = now()
    return (
        job_receipts_prompt(
            [(str((receipt.payload or {}).get("job_id") or ""), receipt.content) for receipt in receipts],
            before_user=before_user,
        ),
        [receipt.id for receipt in receipts],
    )


def _with_receipts(prompt: str, receipts: str) -> str:
    return f"{receipts}\n\n{prompt}" if receipts else prompt


def post_job_receipt(
    db: Session,
    session: AgentSession,
    content: str,
    owner: User,
    *,
    job_id: str,
    payload: dict[str, Any] | None = None,
) -> AgentMessage:
    """一个后台任务跑完了,把回执交给这次对话的智能体。

    `payload` 是回执的**结构化事实**(见 receipts.receipt_payload):job_id、种类、状态、失败 key 与参数、
    完整 subject、生成记录 id…… 界面据此画任务卡;`content` 只是给模型读的一句短话。

    **会话空闲**:回执落库(已送),直接起一轮,那一轮的提示词就是这条回执(连同此前没送出去的,如果有)。
    **会话正忙**:回执落库成「待送」,**不进队列** —— 这一轮结束时 drain 把攒下的回执合成一次交出去:
    只有回执就起一轮;有人排了话,就搭那一轮的车(见 _drain_queue_locked)。

    为什么不插进正在跑的这一轮(steer / follow_up):pi 的插话队列在「最后一次取队列之后、这一轮收尾之前」有一道缝,
    落进缝里的消息就丢了(agent-sidecar/src/subagent.ts 为同一个缝选了收尾清算);而回执丢了,智能体就永远不知道
    那个任务跑完了。收尾时从库里取没有这道缝,代价是晚到这一轮结束 —— 而这一轮本来也在忙别的。
    """
    facts = {"job_id": job_id, "undelivered": False, **(payload or {})}
    if _claim_idle_session(db, session.id):
        # 失败的那几轮模型没见过(失败不回存 adapter_state),而用户以为它见过 —— 和用户消息同一处补法。
        unseen = unseen_since_last_success(db, session)
        # 先交出此前没送出去的(如果有),这一条排在它们后面 —— 同一轮里一并交给智能体。
        earlier, earlier_ids = _hand_over_receipts(db, session, before_user=False)
        prompt = _with_receipts(job_receipts_prompt([(job_id, content)], before_user=False), earlier)
        message = AgentMessage(
            session_id=session.id, role=JOB_RECEIPT_ROLE, content=content, payload=facts,
        )
        return _start_turn_with(
            db, session, message, _prompt_with_context(prompt, unseen), owner,
            receipt_ids=earlier_ids,
        )
    return _wait_for_the_running_turn(
        db,
        session,
        AgentMessage(
            session_id=session.id,
            role=JOB_RECEIPT_ROLE,
            content=content,
            payload={**facts, "undelivered": True, "deliver_as": owner.id},
        ),
    )


def _start_turn_with(
    db: Session,
    session: AgentSession,
    message: AgentMessage,
    prompt: str,
    actor: User,
    *,
    receipt_ids: list[str] | None = None,
) -> AgentMessage:
    """落库这一轮的由头(用户消息 / 回执),以 `actor` 的身份起一轮。调用方已经抢到了会话。"""
    db.add(message)
    db.commit()
    # 空闲时直接起一轮的回执要等 INSERT 后才有主键，和此前待送的回执一起确认消费。
    if message.role == JOB_RECEIPT_ROLE:
        receipt_ids = [*(receipt_ids or []), message.id]
    token = _mint_service_token(db, actor, session.id)
    _start_turn(session.id, prompt, token, actor_id=actor.id, receipt_ids=receipt_ids)
    db.refresh(message)
    return message


def _wait_for_the_running_turn(db: Session, session: AgentSession, message: AgentMessage) -> AgentMessage:
    """落库一条等这一轮结束的(排队的话 / 待送的回执),**再 drain 一次**。

    排队这个决定是「读 status」和「写消息」两步,中间那一轮完全可能跑完并 drain 过了 —— 那次 drain
    看到的队列还是空的,而这条消息随后才落库,于是它躺在一个 idle 的会话里,再也没有下一轮来捞它。
    用户看到的是「发过去没反应」。

    这一下补在写之后,所以看得见自己刚写的东西。上一轮还在跑的话它抢不到会话、直接让位,
    那条消息由那一轮结束时的 drain 接走 —— 两边都不会漏,也不会重。
    """
    db.add(message)
    db.commit()
    db.refresh(message)
    _drain_queue(session.id)
    return message


def post_from_session(db: Session, user: User, session_id: str, content: str, *, origin_session_id: str | None) -> AgentMessage:
    """一个对话给**另一个**对话发消息(智能体的 notify_agent_session)。对方空闲就直接开跑,在忙就排在它这一回合后面。

    闸和人在界面里发消息是同一道:他得能写对方那条对话。来源只走结构化字段(`origin_session_id`),
    给模型看的信封由收信那侧拼提示词时加(见 agent_notice_envelope)。
    """
    return post_user_message(db, writable_session(db, user, session_id), content, user, origin_session_id=origin_session_id)


def post_user_message(
    db: Session,
    session: AgentSession,
    content: str,
    user: User,
    *,
    context: str | None = None,
    references: list[dict] | None = None,
    body_document: dict | None = None,
    origin_session_id: str | None = None,
    answers: dict | None = None,
    quote: dict | None = None,
    skills: list[str] | None = None,
    skill_arguments: str = "",
    place: Place | None = None,
    steer_if_running: bool = False,
) -> AgentMessage:
    """Store the user message and run the agent turn on a worker thread.

    `place`:这一句是在哪说的(界面上的哪一处,ADR 0044)。落进 payload,只决定这一轮发哪些工具(见 tool_manifest),
    不替任何东西开权限。飞书、另一段对话的通知没有。

    `answers` 也是给回答用的:{问题: 选中项}。正文照旧要像用户自己说的话(模型读的是它),
    但**一次选择不该在对话里退化成一段自述** —— 结构留在这里,界面据此画回「问的是什么、
    选的是哪一项」,而不是一行「我选好了:…」。

    `steer_if_running` 是给**回答**用的:选择卡的答案、跳过的回执 —— 这条消息是对模型自己
    提的那个问题的回复,不是"用户碰巧提早打的下一句"。排队的默认语义在那里是错的:模型
    此刻正基于"还没拿到答案"往下走,而答案躺在队列里等这一轮跑完。用户看到的更糟 ——
    输入框上方冒出一条**他没写过**的消息,带着 Steer 和删除两个按钮。
    """
    # 模型收到的那一份可以比落库的正文多几样东西:引用清单、上下文集锦,以及"这条是别的
    # 会话发来的"信封。都不进 content —— content 是**用户在对话里看到的**那份。
    # 前两样和排队那条共用 user_prompt,免得两条路各拼各的(引用当初就是这么漏掉的)。
    prompt = user_prompt(
        content,
        {"references": references, "context": context, "skills": skills, "skill_arguments": skill_arguments},
        db=db,
        workspace_id=session.workspace_id,
    )
    # 再一样:失败的那几轮模型没见过(失败不回存 adapter_state),而用户以为它见过。
    prompt = _prompt_with_context(prompt, unseen_since_last_success(db, session))
    prompt = with_origin_envelope(prompt, origin_marker_for(origin_session_id))
    # 另一个智能体会话发来的通知:落库带结构化来源(前端画徽章靠它),
    # 且**不参与**会话自动命名 —— 标题应当是人提的第一件事,不是别的智能体的信封。
    origin_marker = origin_marker_for(origin_session_id)
    #: 落库的 payload 里除了排队标记之外的那些:三条路(插话、排队、直发)**同一份**。此前各抄一遍,
    #: 加一样东西就得记得改三处 —— 漏掉排队那条,那条消息回看时就少了它。
    stored = {
        **({"references": references} if references else {}),
        **({"body_document": body_document} if body_document else {}),
        **({"context": context.strip()} if context and context.strip() else {}),
        **({"answers": answers} if answers else {}),
        **({"quote": quote} if quote else {}),
        #: 「/」点名的技能(ADR 0040 §4):排队那条路照它把全文挂上,气泡照它画胶囊。
        **({"skills": list(skills)} if skills else {}),
        #: 去掉技能胶囊之后的那段话,填进技能正文的 `$ARGUMENTS`(ADR 0126 决定 4)。排队那条路同样要它。
        **({"skill_arguments": skill_arguments.strip()} if skills and skill_arguments.strip() else {}),
        **({"place": place.as_payload()} if place else {}),
        **origin_marker,
    }
    if not _claim_idle_session(db, session.id):
        # 回答走插话:抢不到会话说明有一轮在跑,而这条正是它等的东西。插进去成功就当场落库
        # (不带 queued 标),于是它像一条正常的用户消息出现在对话里,而不是队列里那种待办。
        #
        # **先把消息对象带 id 建好,再把 id 交给 sidecar。** 没有 id 的话,sidecar 不会在
        # 这条 user 消息真正进入模型上下文时回 `steer_applied`,后端也就不会冻结前一段助手
        # 正文、插入答案、开启新段。结果是助手草稿(回合开始时就创建了)排在答案之前,实时
        # 面板也看不到答案已经送达。消息还没提交不影响这件事:`steer_applied` 的清理会按 id
        # 查库,查不到只表示这不是排队项,段落边界仍然成立。
        answer = AgentMessage(
            id=uuid.uuid4().hex,
            session_id=session.id,
            role="user",
            content=content,
            payload=dict(stored),
        )
        if steer_if_running and turn_runtime().steer(session.id, prompt, steer_id=answer.id):
            db.add(answer)
            db.commit()
            db.refresh(answer)
            return answer
        # Queued, not steered. These are two different things and only one of them should be
        # the default: queuing waits for the whole reason-act loop to finish and then runs as
        # its own turn, which is what someone typing a follow-up almost always means. Steering
        # cuts into the running loop, changing what the agent does next — powerful, and wrong
        # to apply to every message someone happens to send early. It is opt-in per message
        # (steer_queued_message) the way Codex offers it as an action on the pending item.
        # The sender rides along: a queued turn is run later by a background thread, which has
        # no request and therefore no user to mint a service token for. The session does not
        # record an owner, so the message has to.
        # **落库之后再 drain 一次**(见 _wait_for_the_running_turn)。
        answer.payload = {"queued": True, "queued_by": user.id, **stored}
        return _wait_for_the_running_turn(db, session, answer)
    # context 也要存:发出去的是 `_prompt_with_context(content, context)`,而 content 只是它的一半。
    # 排队那条路一直存着,直发这条没存 —— 于是同一件事有两种记录,轨迹上看到的提问不是模型
    # 收到的提问。不存的话这段上下文除了当场生效之外不留任何痕迹,事后无从复盘。
    message = AgentMessage(
        session_id=session.id,
        role="user",
        content=content,
        payload=dict(stored),
    )
    #: 先用第一句话当名字;第一轮答完再照实际聊的内容起一个(见 titles)。人起过名的不碰。
    if session.title_source == titles.AUTO and session.title == titles.PLACEHOLDER and content.strip() and not origin_session_id:
        session.title = session_title(content)
    # 还没交给智能体的回执(只会是上一轮收尾和这条消息之间到的)搭这一轮的车,排在这条消息之前。
    # 先交再落这条:交出去的回执时间戳改成现在,这条消息落库在它们之后。
    receipts, receipt_ids = _hand_over_receipts(db, session, before_user=True)
    return _start_turn_with(db, session, message, _with_receipts(prompt, receipts), user, receipt_ids=receipt_ids)


def mint_tool_token(db: Session, user: User) -> str:
    """Public alias — 出进程的一次性操作(上下文压缩、订阅登录/刷新)要一份和 turn 同级的短期凭据。"""
    return _mint_service_token(db, user)


def _mint_service_token(db: Session, user: User, agent_session_id: str | None = None) -> str:
    """turn 令牌带上**它属于哪次对话**——确认卡的归属从这里出发。

    此前归属是靠 sidecar 把 sessionId 一路转述到开卡请求体里的,而转述就可以被伪造:任何拿着
    同一份凭据的通道,填上别人的会话 id 就能把自己的动作挂进那次对话(三档权限模式下,那等于
    挂进别人开的自动放行)。铸令牌的这一刻正好知道答案,所以答案从这里出发。
    """
    return mint_service_session(db, user.id, agent_session_id=agent_session_id)


def _start_turn(
    session_id: str,
    prompt: str,
    token: str,
    *,
    actor_id: str | None = None,
    receipt_ids: list[str] | None = None,
) -> None:
    """开一轮。

    **流要在起线程之前备好。** 界面拿到 POST 的回应之后才去连 `/stream`,而这一轮的流状态
    此前是在工作线程里建的 —— 中间那个窗口里 `get_stream_state` 返回的是「没有回合在跑」,
    SSE 当场就把连接关掉,于是那一整轮的轨迹面板是空的(思考、工具卡片一条都不出现,
    直到回合结束才一次性补上)。窗口很窄,所以它表现为「偶尔整轮没有轨迹」。

    备好流是纯内存操作,放在调用方这一侧,POST 返回时它已经在了。

    **语言跟着发消息的人走。** 工作线程不继承请求的 ContextVar,不带过去的话,这一轮失败时
    写进对话里的那句话(「没有选好对话模型」「执行失败」)永远是缺省语言 —— 英文界面的
    对话里冒出一句中文。对话记录本来就是写下那一刻的文字,和模型的回答一样不再重翻。
    """
    _stream_reset(session_id)
    locale = get_current_locale()

    def run() -> None:
        set_current_locale(locale)
        _run_turn_thread(session_id, prompt, token, actor_id=actor_id, receipt_ids=receipt_ids)

    turn_scheduler.submit(session_id, run)


#: 流式正文落库的节流:每 1 秒或每 4000 字写一次。**不开长事务** —— 每次一个短会话,
#: 因为一轮模型调用要跑几十秒,不能攥着连接不放(原设计里"运行时不持有数据库会话"是对的)。
_DRAFT_FLUSH_SECONDS = 1.0
_DRAFT_FLUSH_CHARS = 4000


def _open_assistant_draft(session_id: str) -> str | None:
    """先落一条空草稿,后面的正文往里追加。

    **这里必须自己提交**(这个文件里已有的那几处 commit 同一个理由):一轮模型调用要跑几十秒,
    期间不能攥着调用方的会话;而正文必须**在跑的过程中**就落库 —— 后端重启 / 进程被杀时,
    内存里那些字一个字都留不下来(维护者撞到的就是"中断后只剩工具调用")。
    """
    with SessionLocal() as db:
        draft = AgentMessage(session_id=session_id, role="assistant", content="", payload={"streaming": True})
        db.add(draft)
        db.commit()
        return draft.id


def _flush_assistant_draft(draft_id: str, text: str) -> None:
    """把到目前为止的正文写进草稿(写不进就算了:下一拍还会再写,不能因为这一下就掐断这一轮)。"""
    try:
        with SessionLocal() as db:
            draft = db.get(AgentMessage, draft_id)
            if draft is None or not isinstance(draft.payload, dict) or not draft.payload.get("streaming"):
                return
            draft.content = text
            db.commit()
    except Exception:  # noqa: BLE001 —— 落库失败不该影响正在跑的这一轮
        logger.debug("agent draft flush failed", exc_info=True)


def _finish_assistant_draft(
    db: Session, draft_id: str | None, session_id: str, *, content: str, error: str | None = None, payload: dict
) -> AgentMessage:
    """收尾:**更新那条草稿**,而不是另起一条(否则草稿会变成一条带正文的孤儿消息)。

    `streaming` 标记在这里去掉 —— 前端只在它还在时跳过这条(那一轮由实时流负责画)。
    """
    message = db.get(AgentMessage, draft_id) if draft_id else None
    if message is None:
        message = AgentMessage(session_id=session_id, role="assistant")
        db.add(message)
    message.content = content
    message.error = error
    message.payload = dict(payload)
    db.flush()
    return message


def _streaming_draft(db: Session, session_id: str) -> AgentMessage | None:
    """这一轮还没收尾的草稿(重启接管时用):最后一条助手消息、且还带着 `streaming`。"""
    latest = db.scalars(
        select(AgentMessage)
        .where(AgentMessage.session_id == session_id, AgentMessage.role == "assistant")
        .order_by(AgentMessage.created_at.desc())
        .limit(1)
    ).first()
    if latest is not None and isinstance(latest.payload, dict) and latest.payload.get("streaming"):
        return latest
    return None


def _finish_streaming_segment(session_id: str, draft_id: str | None, *, text: str, snapshot: dict) -> str | None:
    """把当前 assistant 段冻结成独立消息，返回消息 id（空段不落库）。"""
    timeline = _timeline_for_payload(snapshot, text)
    with SessionLocal() as db:
        if not text.strip() and not timeline:
            draft = db.get(AgentMessage, draft_id) if draft_id else None
            if draft is not None and (draft.payload or {}).get("streaming"):
                db.delete(draft)
                db.commit()
            return None
        message = _finish_assistant_draft(
            db,
            draft_id,
            session_id,
            content=text,
            payload={"timeline": timeline, "steer_segment": True} if timeline else {"steer_segment": True},
        )
        db.commit()
        return message.id


def _mark_steer_applied(session_id: str, steer_id: str) -> bool:
    """sidecar 已经把这条 steer 放进模型上下文：现在才把它移出队列、写进 transcript。"""
    with SessionLocal() as db:
        message = db.get(AgentMessage, steer_id)
        if message is None or message.session_id != session_id:
            return False
        payload = dict(message.payload or {})
        if not payload.get("queued"):
            return False
        _unqueue(db, message)
        payload = dict(message.payload or {})
        payload.pop("steer_pending", None)
        message.payload = payload
        db.commit()
        return True


def _failed_turn_timeline(session_id: str, text: str = "") -> dict:
    """失败那一轮已经发生过的过程,整理成和成功轮同一种形状。

    **取不到也不能让收尾崩掉** —— 这里已经在 except 里了,再抛一次就没人写那条失败消息,
    会话会永远卡在 running。所以整段兜住,取不到就当这一轮没有过程。
    """
    try:
        timeline = _timeline_for_payload(get_stream_state(session_id), text)
    except Exception:  # noqa: BLE001 —— 收尾路径:有记录更好,没有也不能连累错误消息落库
        logger.exception("failed to capture the timeline of a failed turn")
        return {}
    return {"timeline": timeline} if timeline else {}


def _discard_turn_events(session_id: str) -> None:
    """这一轮收尾了:把进行中落库的步骤(见 `app.db.agent_turn_events`)删掉。

    **成功、失败、用户停止都走这里** —— 消息 payload 里已经有折叠好的 `timeline`,中间事件没有
    第二份用处,留着只会让这张表跟着对话历史一起长。被重启打断的那一轮走不到这里(线程死了),
    由 `reconcile_orphaned_agent_sessions` 在把过程附到中断消息上之后删。

    删失败不连累收尾:那一轮已经落库、会话要拨回 idle,下一轮照常能起;残留的行由
    `prune_turn_events` 按天收走。
    """
    try:
        turn_id = _stream_turn_id(session_id)
        if turn_id:
            discard_turn_events(turn_id)
    except Exception:  # noqa: BLE001 —— 收尾路径:过程日志清不掉不是这一轮失败的理由
        logger.warning("could not discard the persisted events of session %s", session_id, exc_info=True)


@dataclass
class _TurnRun:
    """一轮在三段之间要传的东西:准备(读会话、拼提示词、选连接)→ 运行(不持有数据库会话)→ 落库。"""

    session_id: str
    prompt: str
    token: str
    actor_id: str | None
    api_base: str = field(default_factory=lambda: f"http://{settings.backend_host}:{settings.backend_port}")
    turn_started: float = field(default_factory=time.monotonic)
    final_text: str = ""
    #: 这一轮对应的流 turn_id。收尾时如果已经有下一轮接上,不能再把新流标成 done。
    turn_id: str | None = None
    #: 这一轮交给模型的回执消息 id。第一次产生正文/思考/工具事件时标记为已消费；重启时只有
    #: 没消费的才重投。
    receipt_ids: list[str] = field(default_factory=list)
    receipts_consumed: bool = False
    #: 先记下:收尾时会话可能已被删掉,那时再读它的属性会抛。
    origin: Any = None
    provider_profile_id: str | None = None
    provider_vendor: str = ""
    provider_model: str = ""
    #: 子智能体用的模型与思考档(ADR 0126 决定 1)。记账要用它的连接 —— 收尾时会话可能已经没了,先记下。
    subagent: SubagentModel | None = None
    #: hooks 要的两样(ADR 0126 决定 4):哪个工作区的规矩、这段对话的出处。同样先记下。
    workspace_id: str = ""
    place: str = ""
    system_prompt: str = ""
    adapter: str = ""
    turn_kwargs: dict[str, Any] = field(default_factory=dict)
    result: TurnResult | None = None
    assistant_message: Any | None = None
    #: 准备或运行时的失败,留到落库那一段里按原样抛出 —— 和那里自己抛的错走同一组 except。
    failure: BaseException | None = None
    #: 这是这段对话第一轮成功的回答:收尾之后照实际聊的内容给它起个名字(见 titles)。
    name_it: bool = False
    #: 这一轮收尾时,它还在等人的确认卡以什么由头作废(见 card_expiry.expire_session_cards)。缺省是失败;
    #: 落库成功时改成「照常结束」或「被停止」。
    cards_expire_as: str = card_expiry.EXPIRY_TURN_FAILED
    #: 这一轮是**用户按停止**停下的:收尾时把排着的话扣下,不自动接着跑(见 `_hold_queue`)。
    stopped_by_user: bool = False
    #: 运行那一段边流边写的草稿:当前段的消息 id、攒着没落库的字、整轮的全文、插话切出来的段数。
    draft_holder: dict[str, str | None] = field(default_factory=lambda: {"id": None})
    draft_buffer: dict[str, float | str] = field(default_factory=lambda: {"text": "", "saved": 0.0, "at": 0.0})
    all_text: dict[str, str] = field(default_factory=lambda: {"value": ""})
    segments: dict[str, Any] = field(default_factory=lambda: {"count": 0, "last_finished": None})


def _run_turn_thread(
    session_id: str,
    prompt: str,
    token: str,
    *,
    actor_id: str | None = None,
    receipt_ids: list[str] | None = None,
) -> None:
    """跑一轮。三段,每段只在需要时拿数据库会话:准备 → 运行(几分钟,不占连接)→ 落库。

    **准备和运行的外层也要兜。** 数据库在 `_prepare_turn` 读会话、或在 `_stream_turn` 里开
    草稿时抛错,原实现会直接跳出线程——不写错误消息、不把 status 放回 idle、也不收尾流。
    运行时故障必须仍然交给 `_persist_turn`,它会写一条可见的失败消息并完成 finally。
    """
    run = _TurnRun(
        session_id=session_id,
        prompt=prompt,
        token=token,
        actor_id=actor_id,
        receipt_ids=list(receipt_ids or []),
    )
    try:
        if not _prepare_turn(run):
            return
        _turn_start_hooks(run)
        try:
            _stream_turn(run)
        except Exception as exc:  # noqa: BLE001 —— 运行阶段的任何异常都留给下面统一落库
            run.failure = exc
        _turn_end_hooks(run)
    except Exception as exc:  # noqa: BLE001 —— 准备阶段的数据库/解析异常同理
        run.failure = exc
    _persist_turn(run)


def _turn_start_hooks(run: _TurnRun) -> None:
    """`turn_start` 的 hooks(ADR 0126 决定 4):模型看到这句话之前跑,输出接在这一轮的提示后面。

    接在**交给运行时的那份**提示上,不改存下的那条用户消息 —— 人说的话还是人说的话;hook 说了什么,时间线那一行写着。
    """
    if run.failure is not None:
        return
    verdict = hook_firing.fire(HookEvent(
        moment="turn_start", session_id=run.session_id, workspace_id=run.workspace_id, place=run.place, prompt=run.prompt,
    ))
    if verdict.notes:
        run.turn_kwargs["prompt"] = run.turn_kwargs["prompt"] + hook_firing.notes_for_model(verdict.notes)


def _turn_end_hooks(run: _TurnRun) -> None:
    """`turn_end` 的 hooks:这一轮**正常答完**才跑(失败、被人停下的不算),在落库之前 —— 它们那几行要进这一轮的时间线。"""
    if run.failure is not None or run.result is None or run.result.aborted:
        return
    hook_firing.fire(HookEvent(
        moment="turn_end", session_id=run.session_id, workspace_id=run.workspace_id, place=run.place,
        last_assistant_message=decode_byte_fallback(run.result.text),
    ))


def _prepare_turn(run: _TurnRun) -> bool:
    """读会话、拼系统提示词、选对话连接,把这一轮要交给运行时的参数备好。会话没了回 False(什么都不做)。

    这里的失败不抛:记进 `run.failure`,由落库那一段按原样处理(写一条错误消息、把会话状态还原)。
    """
    # **跑模型的那几分钟不占数据库连接。** 此前整轮包在一个会话里:一轮对话几分钟,连接就被钉几分钟,
    # 而这期间它唯一的用处是最后写一条消息。几个会话同时在想,连接池就空了,别的请求排在它们后面。
    with SessionLocal() as db:
        session = db.get(AgentSession, run.session_id)
        if session is None:
            return False
        #: 先记下:收尾时会话可能已被删掉,那时再读它的属性会抛。
        run.origin = session.origin
        run.workspace_id = session.workspace_id
        run.place = session.home_kind
        # Everything below is caught: a failure while resolving the provider (or building the
        # prompt) must still write an error message and reset session.status — otherwise the
        # worker dies silently and the session hangs in "running" forever.
        try:
            # pi 适配器的对话模型:优先用会话选定的供应商+模型,否则回退第一个启用供应商及其默认模型
            provider_dict: dict | None = None
            agent_model: str | None = None
            if session.adapter == "pi":
                # 外部渠道的会话(飞书一个群一个)没有主人:用的是**发这条消息的人**的钥匙与默认模型,
                # 和给这一轮铸令牌的是同一个人。
                provider_dict, agent_model, profile = resolve_chat_provider(
                    db, session.provider_profile_id, session.model or "", user_id=session.owner_user_id or run.actor_id
                )
                if profile is not None:
                    run.provider_profile_id = profile.id
                    run.provider_vendor = profile.vendor
                    run.provider_model = agent_model or ""
                run.subagent = choose_subagent_model(db, session.owner_user_id or run.actor_id)
            # 先解析模型再拼提示:提示里要告诉模型这一轮看不看得见图(ADR 0123)。
            run.system_prompt = build_system_prompt(db, session, sees_images=sees_images(provider_dict))
            run.turn_kwargs = {
                "prompt": run.prompt,
                "system_prompt": run.system_prompt,
                "api_base": run.api_base,
                "token": run.token,
                "thinking_level": session.thinking_level or "off",
                "provider": provider_dict,
                "model": agent_model,
                "workspace_id": session.workspace_id,
                "adapter_state": session.adapter_state,
                "session_key": session.id,
                "images": _attached_images(db, session.workspace_id, run.prompt),
                **({"subagent": run.subagent.choice()} if run.subagent is not None else {}),
            }
            run.adapter = session.adapter
        except Exception as exc:  # noqa: BLE001 —— 见上
            run.failure = exc
    return True


def _mark_receipts_consumed(run: _TurnRun) -> None:
    """模型已经产出正文、思考或工具调用 —— 这一轮交给它的回执确实读到了。

    这是回执重投的确认点。只看“最后一条消息是不是回执”不可靠：回执开跑后马上会有一条流式草稿，
    重启时最后一条永远不是回执。反过来，一有输出就说明模型已经看到了提示词（回执就在里面）；
    此时再重投会造成重复行动。
    """
    if run.receipts_consumed or not run.receipt_ids:
        return
    run.receipts_consumed = True
    try:
        with unit_of_work() as db:
            for receipt_id in run.receipt_ids:
                row = db.get(AgentMessage, receipt_id)
                if row is None or row.role != JOB_RECEIPT_ROLE:
                    continue
                row.payload = {**(row.payload or {}), "consumed": True}
    except Exception:  # noqa: BLE001 —— 确认标记失败不能连累这一轮；重启时最多多投一次
        logger.exception("could not mark receipts as consumed for %s", run.session_id)


def _stream_turn(run: _TurnRun) -> None:
    """交给运行时跑这一轮:不持有任何数据库会话,边流边把说过的话写进草稿。失败记进 `run.failure`。"""
    run.turn_id = _stream_turn_id(run.session_id)
    if run.failure is None:
        # 先落一条空草稿:跑的过程中**边流边写**,进程被掐断时已经说过的话还在库里。
        run.draft_holder["id"] = _open_assistant_draft(run.session_id)

        def _persist_delta(delta: str) -> None:
            _mark_receipts_consumed(run)
            _stream_append(run.session_id, delta)
            run.all_text["value"] += delta
            run.draft_buffer["text"] = str(run.draft_buffer["text"]) + delta
            draft_id = run.draft_holder["id"]
            if draft_id is None:
                return
            now = time.monotonic()
            grew = len(str(run.draft_buffer["text"])) - float(run.draft_buffer["saved"])
            if now - float(run.draft_buffer["at"]) < _DRAFT_FLUSH_SECONDS and grew < _DRAFT_FLUSH_CHARS:
                return
            run.draft_buffer["at"] = now
            run.draft_buffer["saved"] = float(len(str(run.draft_buffer["text"])))
            _flush_assistant_draft(draft_id, str(run.draft_buffer["text"]))

        def _on_steer_applied(steer_id: str) -> None:
            """模型已经读到插话:冻结当前 assistant 段，插入 user，后续写进新段。"""
            text = str(run.draft_buffer["text"])
            snapshot = _stream_segment_snapshot(run.session_id)
            boundary = _stream_segment_boundary(run.session_id)
            finished = _finish_streaming_segment(run.session_id, run.draft_holder["id"], text=text, snapshot=snapshot)
            if finished:
                run.segments["last_finished"] = finished
            if boundary is not None:
                # 这一段的 timeline 已经在 finished 消息里；删掉它的过程事件，重启时不会
                # 再把同一张工具卡折叠进后面的中断消息。
                delete_turn_events_through(*boundary)
            _mark_steer_applied(run.session_id, steer_id)
            _stream_segment_reset(run.session_id)
            run.draft_buffer.update({"text": "", "saved": 0.0, "at": 0.0})
            run.draft_holder["id"] = _open_assistant_draft(run.session_id)
            run.segments["count"] += 1

        def _on_tool(event: dict) -> None:
            _mark_receipts_consumed(run)
            _stream_tool_event(run.session_id, event)

        def _on_thinking(event: dict) -> None:
            _mark_receipts_consumed(run)
            _stream_thinking(run.session_id, event)

        try:
            run.result = turn_runtime().run(
                run.adapter,
                on_delta=_persist_delta,
                on_tool=_on_tool,
                on_thinking=_on_thinking,
                on_awaiting_user=lambda waiting: origins.waiting_for_user(run.origin, run.session_id, waiting),
                on_steer_applied=_on_steer_applied,
                **run.turn_kwargs,
            )
        except Exception as exc:  # noqa: BLE001 —— 落库那一段按类型处理
            run.failure = exc


def _bill_subagents(db: Session, run: _TurnRun, session: AgentSession, raw: dict | None) -> None:
    """这一轮子智能体花掉的另记一条,记在**它实际用的那个模型**上(ADR 0126 决定 1)。

    此前子智能体的用量根本没进账:它有自己的消息数组,sidecar 只汇总主智能体的那份。现在 sidecar 把全部子智能体
    加总成一份(`subagentUsage`)交回来,这里照它记 —— 跟随对话模型时就记在对话那个模型上,只是另起一条
    (`agent_subagent`),账单上分得开「对话本身」和「派出去的调查」。
    """
    if not raw or run.assistant_message is None:
        return
    chosen = run.subagent if run.subagent is not None and run.subagent.provider is not None else None
    with billable(
        db,
        user_id=session.owner_user_id or run.actor_id,
        capability="chat",
        operation="agent_subagent",
        workspace_id=session.workspace_id,
        provider_profile_id=chosen.profile_id if chosen else run.provider_profile_id,
        provider=chosen.vendor if chosen else run.provider_vendor,
        model=chosen.model if chosen else run.provider_model,
        source_type="agent_message",
        source_id=run.assistant_message.id,
        agent_message_id=run.assistant_message.id,
        idempotency_key=f"agent-message:{run.assistant_message.id}:subagents",
    ) as call:
        call.meter(_turn_metering("", "", raw), raw=raw)


def _persist_turn(run: _TurnRun) -> None:
    """落库:写回答、用量、上下文水位,收尾确认卡与队列;准备或运行时的失败也在这里变成一条错误消息。"""
    with SessionLocal() as db:
        session = db.get(AgentSession, run.session_id)
        if session is None:
            # 这一轮跑着的时候会话被删了:没有地方写结果,但令牌照样要收回、流照样要收尾。
            revoke_session(db, run.token)
            db.commit()
            _stream_finish(run.session_id, run.final_text, run.turn_id)
            _discard_turn_events(run.session_id)
            return
        try:
            if run.failure is not None:
                raise run.failure
            assert run.result is not None
            _mark_receipts_consumed(run)
            # 本地模型的 byte-fallback token(<0xF0>… 字面串)在落库前重组回 UTF-8。
            run.final_text = decode_byte_fallback(run.result.text)
            if run.result.adapter_state is not None:
                session.adapter_state = run.result.adapter_state  # pi 多轮记忆:回存序列化消息
            stream_state = get_stream_state(run.session_id)
            # 有 steer 边界时，实时流里只剩最后一段；前面各段已经作为独立 assistant 消息落库。
            segment_text = run.final_text
            if run.segments["count"]:
                streamed = decode_byte_fallback(run.all_text["value"])
                segment_text = decode_byte_fallback(str(run.draft_buffer["text"]))
                if run.final_text.startswith(streamed) and len(run.final_text) > len(streamed):
                    segment_text += run.final_text[len(streamed):]
            timeline = _timeline_for_payload(stream_state, segment_text)
            # Never persist a blank assistant turn: an empty reply with no tool calls means the
            # model call failed somewhere upstream. Surfacing it as an empty bubble is what made
            # provider misconfiguration look like "nothing happened".
            #
            # **思考块不算“有内容”。** 停在第一次出字之前、只留下 thinking 时，旧条件
            # `not timeline` 为假，于是 content="" 的助手消息照样落库——用户看到一个空气泡。
            # 只有在真的留下了工具/子智能体结果时，才不需要补这句停止说明。
            has_work = any(item.get("type") in {"tool", "subtool"} for item in timeline)
            if run.result.aborted and not segment_text.strip() and not has_work:
                # 还没出字就被停下:那不是「模型什么都没回」,是用户按了停止 —— 照停止记,不报检查供应商配置。
                segment_text = tr("agentTurn_stoppedBeforeReply")
            tail_empty = not segment_text.strip() and not timeline
            if tail_empty and not (run.segments["count"] and run.segments["last_finished"]):
                raise SidecarError("agentErr_emptyReply", human=tr("agentErr_emptyReply"))
            usage = _usage_from_started(run.turn_started, stream_state.get("first_token_at"))
            usage["metering"] = _turn_metering(run.prompt, run.final_text, run.result.usage)
            prompt_snapshot = _prompt_snapshot(db, session.id, run.system_prompt)
            payload = {
                "usage": usage,
                # 系统提示变了才记 —— 轨迹上的每条 SYSTEM 都是一次真实变化。
                **({"prompt": prompt_snapshot} if prompt_snapshot else {}),
                # 上下文水位挂在最近一条助手消息上,前端据此画进度条 —— 不另建一张表:
                # 它天然随对话推进而更新,且历史消息保留着当时的水位,回看时也说得通。
                **({"context": run.result.context} if run.result.context else {}),
                # 压缩必须被看见:静默压缩会让用户以为模型"忘了"早期内容。
                **({"compaction": run.result.compaction} if run.result.compaction else {}),
                **({"timeline": timeline} if timeline else {}),
                # 这一轮是被停下的(界面上的停止键、命令行的 Ctrl-C):结局要说得出「被停」,不让读的人从正文里猜。
                **({"stopped": True} if run.result.aborted else {}),
            }
            if tail_empty:
                # 插话后模型没有产出:删掉空草稿,把本轮的 usage / 水位挂回上一段，不造空气泡。
                blank = db.get(AgentMessage, run.draft_holder["id"]) if run.draft_holder["id"] else None
                if blank is not None and (blank.payload or {}).get("streaming"):
                    db.delete(blank)
                    db.flush()
                run.assistant_message = db.get(AgentMessage, str(run.segments["last_finished"]))
                if run.assistant_message is None:
                    raise SidecarError("agentErr_emptyReply", human=tr("agentErr_emptyReply"))
                run.assistant_message.payload = {
                    **(run.assistant_message.payload or {}),
                    **{key: value for key, value in payload.items() if key != "timeline"},
                }
            else:
                run.assistant_message = _finish_assistant_draft(
                    db,
                    run.draft_holder["id"],
                    session.id,
                    content=segment_text,
                    payload=payload,
                )
            run.cards_expire_as = card_expiry.EXPIRY_TURN_STOPPED if run.result.aborted else card_expiry.EXPIRY_TURN_ENDED
            run.stopped_by_user = run.result.aborted
            run.name_it = titles.wants_a_name(db, session)
            if run.provider_vendor or run.provider_model:
                # 记账的形状交给 billable(归属、耗时、幂等、落库);这里只报计量。
                # 成本要写进消息 payload,而它是落库时才算出来的 —— 所以在 with 块之后读回。
                with billable(
                    db,
                    user_id=session.owner_user_id or run.actor_id,
                    capability="chat",
                    operation="agent_turn",
                    workspace_id=session.workspace_id,
                    provider_profile_id=run.provider_profile_id,
                    provider=run.provider_vendor,
                    model=run.provider_model,
                    source_type="agent_message",
                    source_id=run.assistant_message.id,
                    agent_message_id=run.assistant_message.id,
                    idempotency_key=f"agent-message:{run.assistant_message.id}",
                ) as call:
                    call.meter(usage["metering"], raw=run.result.usage or {})
                _bill_subagents(db, run, session, run.result.subagent_usage)
                event = call.event
                if event is not None:
                    usage["cost"] = {
                        "cost_micros": event.cost_micros,
                        "currency": event.currency,
                        "confidence": event.cost_confidence,
                    }
                # **只更新 usage(它多了 cost),不重建整个 payload。** 这里曾经写成
                # `{"usage": ..., "timeline": ...}` —— 把第一次构造时写进去的 prompt 快照、
                # 上下文水位、压缩标记整个覆盖丢了。表现是轨迹里永远见不到 SYSTEM/CONTEXT 行,
                # 而写入代码、读取代码单看都是对的(真机上最近 300 条消息里快照 0 条)。
                run.assistant_message.payload = {**(run.assistant_message.payload or {}), "usage": usage}
        except SidecarError as exc:
            # **失败也回存记忆(拿得到的话)。** 这一轮是跑过的:失败点之前的工具调用真的发生了,
            # 它们改过的东西留在库里。不回存的话记忆回滚到上一次成功,模型下次醒来不知道自己
            # 已经做过那些事,于是会再做一遍 —— 而它做的是建项目、改时间线这类有副作用的事。
            # 拿不到就保持原样(sidecar 整个没了),那时确实无从补起,由 unseen_since_last_success
            # 把「有过一轮、失败了」这件事补给它。
            memory_saved = getattr(exc, "adapter_state", None) is not None
            if memory_saved:
                session.adapter_state = exc.adapter_state
            usage = _usage_from_started(run.turn_started)
            usage["metering"] = _turn_metering(run.prompt, "", getattr(exc, "usage", None))
            # **失败也要留住已经说过的正文。** 原来这里只写一句报错,模型跑一半说过的话(在草稿里)
            # 就被这条新消息取代了 —— 界面上只剩工具步骤。
            streamed = str(run.draft_buffer["text"]).strip()
            failure_text = getattr(exc, "human", "") or tr("agentErr_turnFailed")
            run.assistant_message = _finish_assistant_draft(
                db,
                run.draft_holder["id"],
                session.id,
                # 正文和失败原因分开存:正文按正常助手回答渲染,错误卡只承担原因。
                content=streamed or failure_text,
                error=str(exc)[:800],
                payload={
                    "usage": usage,
                    **({"failure_text": failure_text} if streamed else {}),
                    # 这一轮的记忆回存了:那条用户消息、做过的工具调用都在模型记忆里。`unseen_since_last_success` 据此
                    # 不再把它当成「你没见过的」整段重述一遍(重述会让模型以为没做过,再做一遍)。
                    **({"memory_saved": True} if memory_saved else {}),
                    # 机器认的原因(如 no_chat_model):界面据此在气泡上给出能点的去处。
                    **({"error_code": exc.code} if getattr(exc, "code", "") else {}),
                    # **失败的那一轮,过程照样要留下来。** 上面那段已经说了失败点之前的工具调用
                    # 真的发生过 —— 记忆回存了,而给人看的记录此前没有:一次跑了三分钟、调了十来次
                    # 工具的对话,只要最后一步断线,用户看到的就只剩一句「执行失败」。模型知道自己
                    # 做过什么,用户不知道,这是最糟的一种不对称。
                    **_failed_turn_timeline(run.session_id, str(run.draft_buffer["text"])),
                    **({"context": exc.context} if getattr(exc, "context", None) else {}),
                    # 失败的那一轮也可能**在开始前就压缩过**(水位到了 / 用户点了「立即压缩」)。记忆回存的是
                    # 压缩后的消息,而「早期消息已经被摘要掉」这句话要和成功路径一样让用户看见 —— 成功路径写
                    # 的是同名的 compaction,只在失败时丢掉,用户就以为记忆是坏的而不是被摘要了。
                    **({"compaction": exc.compaction} if getattr(exc, "compaction", None) else {}),
                },
            )
            if run.provider_vendor or run.provider_model:
                # 异常已经被这里接住了,billable 看不见 —— 显式标失败。失败的轮次照样记一条,回报了用量的照它计价。
                with billable(
                    db,
                    user_id=session.owner_user_id or run.actor_id,
                    capability="chat",
                    operation="agent_turn",
                    workspace_id=session.workspace_id,
                    provider_profile_id=run.provider_profile_id,
                    provider=run.provider_vendor,
                    model=run.provider_model,
                    source_type="agent_message",
                    source_id=run.assistant_message.id,
                    agent_message_id=run.assistant_message.id,
                    idempotency_key=f"agent-message:{run.assistant_message.id}",
                ) as call:
                    call.meter(usage["metering"], raw=getattr(exc, "usage", None) or {})
                    call.mark_failed()
                # 主轮失败了,子智能体那几次调用照样是真的、照样花了钱 —— 不标失败。
                _bill_subagents(db, run, session, getattr(exc, "subagent_usage", None))
        except Exception as exc:  # worker threads must never die silently
            logger.exception("Agent turn crashed")
            usage = _usage_from_started(run.turn_started)
            usage["metering"] = _turn_metering(run.prompt, "", None)
            streamed = str(run.draft_buffer["text"]).strip()
            crashed = tr("agentErr_turnCrashed")
            run.assistant_message = _finish_assistant_draft(
                db,
                run.draft_holder["id"],
                session.id,
                content=streamed or crashed,
                error=str(exc)[:800],
                payload={
                    "usage": usage,
                    **({"failure_text": crashed} if streamed else {}),
                    **_failed_turn_timeline(run.session_id, str(run.draft_buffer["text"])),
                },
            )
            if run.provider_vendor or run.provider_model:
                # 异常已经被这里接住了,billable 看不见 —— 显式标失败。失败的轮次照样记一条,回报了用量的照它计价。
                with billable(
                    db,
                    user_id=session.owner_user_id or run.actor_id,
                    capability="chat",
                    operation="agent_turn",
                    workspace_id=session.workspace_id,
                    provider_profile_id=run.provider_profile_id,
                    provider=run.provider_vendor,
                    model=run.provider_model,
                    source_type="agent_message",
                    source_id=run.assistant_message.id,
                    agent_message_id=run.assistant_message.id,
                    idempotency_key=f"agent-message:{run.assistant_message.id}",
                ) as call:
                    call.meter(usage["metering"])
                    call.mark_failed()
        finally:
            # **这一轮留下的待决卡跟着结束**(ADR 0007 修订 2026-10-08):再没有谁在等它们 —— 批了照样执行,结果却送不回
            # 对话,模型被告知的是「失败 / 没发生」。和拨回 idle 同一个事务落库。
            # 作废失败不能连累收尾(会话会永远停在「思考中」):卡留着、记一条带栈的日志 —— 宁可多一张没作废的卡,
            # 也不能让这段对话哑掉。
            try:
                expired = card_expiry.expire_session_cards(
                    db, run.session_id, run.cards_expire_as, turn_id=run.turn_id
                )
            except Exception:  # noqa: BLE001 —— 收尾路径
                logger.exception("could not expire the pending cards of session %s", run.session_id)
                expired = 0
            if expired:
                logger.info("turn of session %s ended; expired %d pending confirmation card(s) (%s)", run.session_id, expired, run.cards_expire_as)
            if run.stopped_by_user:
                _hold_queue(db, session)
            session.status = "idle"
            session.updated_at = now()
            # Revoke the service token this turn was given. It is minted per turn so the MCP
            # server can call back into the API, and nothing ever removed it — AuthSession has
            # no expiry, so every chat turn left a permanent full-privilege credential in the
            # database. A long-running install accumulated one per message, forever.
            revoke_session(db, run.token)
            try:
                db.commit()
            except Exception:  # noqa: BLE001
                # The session can be deleted while its turn is still running. There is then no
                # row to mark idle, and letting this propagate kills the thread before
                # _stream_finish — leaving the UI spinning on a conversation that is gone.
                logger.warning("Could not finalise session %s; it may have been deleted", run.session_id)
                db.rollback()
            _stream_finish(run.session_id, run.final_text, run.turn_id)
            # 消息 payload 里已经有折叠好的 timeline;这一轮落库的中间事件到此为止(见 app.db.agent_turn_events)。
            _discard_turn_events(run.session_id)
            #: 这一轮用过 Computer Use 的话,桌面壳那边的「被控制中」要跟着灭(不是急停)。
            #: 桥不在(独立后端)时 end_turn 自己静默跳过;收尾路径再兜一层,绝不让它连累回合结束。
            try:
                computer_use.end_turn()
            except Exception:  # noqa: BLE001 —— 收尾路径
                logger.debug("could not tell the host to end Computer Use", exc_info=True)
    # 外部渠道(飞书……)把这一轮的结果送回原会话。在 drain 之前:排队的下一轮不该抢在这一轮的回复前面。
    origins.turn_finished(run.origin, run.session_id, getattr(run.assistant_message, "id", None))
    if run.name_it:
        # 另起一个线程:会话已经空闲了,排着的下一轮不等它。线程名和这一轮一样 —— 测试收尾时等的是同一类线程。
        titles.start(run.session_id, run.actor_id, thread_name=TURN_THREAD_NAME, resolve_chat_provider=resolve_chat_provider)
    # Outside the session block on purpose: the drain opens its own session and starts the
    # next turn, and doing that while this one still held the connection would nest them.
    _drain_queue(run.session_id)


def _drain_queue(session_id: str) -> None:
    """Run the next queued message, if any, as its own turn.

    This is what makes the default behaviour a queue rather than a hint: the message waits for
    the whole reason-act loop to finish and then gets a turn of its own, answered on its own
    terms instead of merged into someone else's answer.
    """
    try:
        _drain_queue_locked(session_id)
    except Exception:  # noqa: BLE001 — a background drain must not take the process with it
        # The session can be deleted while its turn is still finishing, and the queue is then
        # meaningless. Anything else here is a real fault worth a traceback in the log.
        logger.exception("Draining the queue for session %s failed", session_id)


def _release_draining_session(session_id: str) -> None:
    """drain 在抢占之后失败时，把会话放回 idle；不让一条排队的坏消息把整段对话永久卡成 running。"""
    try:
        with unit_of_work() as recovery:
            row = recovery.get(AgentSession, session_id)
            if row is not None and row.status == "running":
                row.status = "idle"
    except Exception:  # noqa: BLE001 —— 收尾路径：数据库本身坏了也不能再抛
        logger.exception("could not release session %s after a failed queue drain", session_id)


def _drain_queue_locked(session_id: str) -> None:
    with SessionLocal() as db:
        session = db.get(AgentSession, session_id)
        if session is None:
            return
        # **先抢占,再看队列。** 「读到 idle」和「置成 running」如果不是一步,两个 drain 会同时
        # 通过检查、同时取走同一条消息、同时起一轮 —— 用户看到那条消息被回答了两遍。
        # 条件更新让数据库来裁决:rowcount 是 0 就是别人抢到了,直接让位。
        claimed = _claim_idle_session(db, session_id, only_if_queued=True)
        db.commit()
        if not claimed:
            return
        try:
            db.refresh(session)
            pending = _runnable_queued(db, session)
            receipts = _undelivered_receipts(db, session)
            if not pending and not receipts:
                # 抢的时候队列里还有,读的时候没了(那条刚被取消 / 被引导进了别的轮)。必须把 status
                # 放回去,否则这个会话永远停在 running,之后每一条消息都会被当成"正忙"排进一个再也
                # 不会被 drain 的队列。
                session.status = "idle"
                db.commit()
                return
            # **攒下的回执一次交出去**,不是每条各起一轮:智能体连着提交一串配音时,它们在这一轮里陆续跑完,
            # 此前每条都在这一轮之后各跑一轮(用户截图:输入框上方排了七八条)。有人排了话,回执就搭那一轮的车
            # —— 排在他那句话之前交代,智能体回答他的时候已经知道这些任务跑完了;只有回执就自己起一轮。
            message = pending[0] if pending else None
            if message is not None:
                actor_id = (message.payload or {}).get("queued_by")
            else:
                actor_id = (receipts[0].payload or {}).get("deliver_as")
            owner = db.get(User, actor_id) if actor_id else None
            handed, receipt_ids = _hand_over_receipts(db, session, before_user=message is not None)
            if message is not None:
                _unqueue(db, message)
            if owner is None:
                # Without a sender there is no credential to run as. Clearing the flag anyway so it
                # is not retried on every subsequent turn — a message that silently reappears
                # forever is worse than one that visibly did not run.
                logger.warning("queued message / receipt in session %s has no sender; not running it", session_id)
                session.status = "idle"
                db.commit()
                return
            token = _mint_service_token(db, owner, session_id)
            if message is not None:
                payload = message.payload or {}
                content = user_prompt(message.content, payload, db=db, workspace_id=session.workspace_id)
                # 排队那条也要补信封:它和直发走的是同一件事,只是晚一点跑。漏在这儿的话,
                # 「对方正忙」时收到的消息,模型就不知道它是谁发的。
                content = _with_receipts(with_origin_envelope(content, payload), handed)
            else:
                content = handed
            # 提交排在拼完提示词之后:拼的时候可能为挂着的文档补起一次解析(documents.reading.attachment_context),
            # 解析任务在提交之后才开跑(jobs.dispatch_job)。
            db.commit()
            _start_turn(session_id, content, token, actor_id=owner.id, receipt_ids=receipt_ids)
        except Exception:
            # 抢占已经提交；不改回去的话,这个会话会永远 running。rollback 只撤掉这一段未提交的
            # 改动(例如 unqueue),状态交给独立会话恢复,避免脏事务再次失败。
            db.rollback()
            _release_draining_session(session_id)
            raise


def _interrupted_turn_payload(db: Session, session_id: str, *, text: str = "") -> dict:
    """被重启打断的那一轮已经落库的过程 → 中断消息 payload 里 `timeline` 的形状。

    **这条路径此前没有过程。** 正常失败那一轮会把内存里的时间线收进 payload(见
    `_failed_turn_timeline`),而重启死的是线程,内存先没了 —— 用户只看到一句「已中断」,
    子代理、工具卡、做到哪一步全消失。事件在跑的当时就落了库(`app.db.agent_turn_events`),
    这里把它们折叠回消息里,形状和正常轮一样,UI 不用改。

    **读完就删**,这就是「这一轮已收尾」的标记:再拨一次不会重复附加,也不会留下第二份记录。
    取不到不能让重启收尾崩掉 —— 它在启动路径上,崩了后端就起不来。
    """
    try:
        raw = timeline_for_session(db, session_id)
        timeline = _timeline_for_payload({"timeline": raw}, text)
        turn_id = latest_turn_id(db, session_id)
    except Exception:  # noqa: BLE001 —— 启动路径:有过程更好,没有也不能连累后端起来
        logger.exception("failed to capture the persisted steps of interrupted session %s", session_id)
        return {"error_kind": RESTART_ERROR_KIND}
    if turn_id:
        delete_turn_events(db, turn_id)
    return {**({"timeline": timeline} if timeline else {}), "error_kind": RESTART_ERROR_KIND}


def _interrupt_orphaned_session(db: Session, session: AgentSession) -> None:
    """把一条已经没线程在跑的 running 会话收尾:拨回 idle,草稿变成可见的中断消息。"""
    session.status = "idle"
    draft = _streaming_draft(db, session.id)
    kept = (draft.content or "").strip() if draft is not None else ""
    # 重启死在收尾之前:草稿里的正文还在,但时间线里只有工具事件。把正文并回时间线末尾,
    # 否则打开会话时那几十张卡会聚成一坨,正文只能靠前端回退另画一块。
    interrupted = _interrupted_turn_payload(db, session.id, text=kept)
    if draft is not None:
        # **草稿还在:已经说过的话留着**,中断说明单独进 payload,不混进正文。
        draft.content = kept or INTERRUPTED_NOTICE
        draft.error = "backend restarted mid-turn"
        draft.payload = {**interrupted, **({"failure_text": INTERRUPTED_NOTICE} if kept else {})}
    else:
        db.add(
            AgentMessage(
                session_id=session.id,
                role="assistant",
                content=INTERRUPTED_NOTICE,
                error="backend restarted mid-turn",
                #: **这一轮的步骤还回得去**(见 `_interrupted_turn_payload`)。带上稳定标记:前端据此
                #: 把「重启中断」与「真实失败」分开统计 —— 中断不是失败,不该把连续失败数顶上去。
                payload=interrupted,
            )
        )


#: 起一轮时 `status=running` 先提交、调度器稍后才拿到这一轮 —— 这段窗口里的会话不能被当成孤儿。
_RECOVERY_GRACE_SECONDS = 3


def recover_orphaned_agent_sessions(db: Session) -> int:
    """没有活线程的 running 会话就地收尾,不等下一次进程启动。由后台维护循环每一拍调一次(workers/scheduler.tick)。

    后端没重启、只是某一轮的 sidecar / 线程死了时,启动对账跑不到;会话就会一直显示
    「运行中」,而流式草稿因为 `streaming` 还挂着,前端整条跳过 ——  reopen 后只剩莫名其妙的空隙。
    只收**本进程调度器里已经不活跃、且已经过了起轮窗口**的会话,正在跑的那一轮不会被误伤。

    **为什么在维护循环里,不在读会话的接口里。** 第一版挂在列表 / 详情 / 消息三个 GET 上:读接口变成写事务,
    每次读都全局扫一遍;收尾的时机还取决于有没有人恰好去读。和任务租约过期(`expire_worker_leases`)
    同一类事 —— 活性对账 —— 就放在同一拍里。
    """
    cutoff = now() - timedelta(seconds=_RECOVERY_GRACE_SECONDS)
    #: 收尾用不到 pi 的运行快照(可达数百 KB),不读它。
    stale = [
        session
        for session in db.scalars(
            select(AgentSession)
            .options(defer(AgentSession.adapter_state))
            .where(AgentSession.status == "running", AgentSession.updated_at < cutoff)
        ).all()
        if not turn_scheduler.active(session.id)
    ]
    if not stale:
        return 0
    for session in stale:
        _interrupt_orphaned_session(db, session)
    db.execute(
        update(ToolConfirmation)
        .where(
            ToolConfirmation.session_id.in_([session.id for session in stale]),
            ToolConfirmation.status == "pending",
        )
        .values(status=card_expiry.EXPIRED, error=card_expiry.EXPIRY_BACKEND_RESTARTED, resolved_at=now())
    )
    #: **不提交**:这是域函数,由调用方(维护循环的那一拍)提交。
    return len(stale)


def reconcile_orphaned_agent_sessions(db: Session) -> int:
    """把重启前卡在 running 的会话拨回 idle(与 reconcile_orphaned_jobs 同理)。

    turn 跑在进程内的 daemon 线程 + sidecar 子进程上,后端一重启(开发 --reload
    尤其频繁)线程即死,_run_turn_thread 的 finally 永远执行不到 —— 会话从此
    永远「思考中」,前端只是如实转述。启动时统一拨回,并补一条可见的中断说明,
    否则那轮用户消息看起来石沉大海。

    **那一轮留下的确认卡也要一起作废。** 不作废的话,对话上面写着「已中断,请重新发送」,
    下面那张卡还亮着三个按钮等你点 —— 而 approve_confirmation 是**当场执行工具**的
    (不是唤醒某个还在等的线程),点下去真的会把浏览器打开、把节点加上,而结果没有任何一轮
    对话去接收。所以这不是"点了没反应"那种小事,是一个已经没有上下文的动作仍然可以被执行。

    **已经批准、还没落结果的那些另算**:它们不是「在等人」,是「认领了、执行到一半进程没了」。
    批过的动作到底做没做,只能如实记成 `unknown`(见 card_expiry.resolve_interrupted_executions),
    既不作废(那会被读成「没做」)也绝不自动重跑。
    """
    stale = db.scalars(select(AgentSession).where(AgentSession.status == "running")).all()
    redeliver: list[str] = []
    for session in stale:
        #: **回执不是「落库就算送到」。** 空闲时到的回执一落库就起一轮,而这一轮可能还没被模型读到就被
        #: 重启掐断了 —— 收尾只拨回会话的话,那条回执永远停在「已送」,智能体永远不知道任务结果。
        #: 最后一条是「已送的终态回执」时把它重新标成待送,提交之后 drain 一次,让下一轮真的读到它。
        #: 必须在补中断消息**之前**判:补完之后最后一条变成助手消息,回执就找不到了。
        if _redeliver_receipt_if_unread(db, session):
            redeliver.append(session.id)
        _interrupt_orphaned_session(db, session)
    if stale:
        # 只作废**这些会话**的卡。session_id 为空的那批来自 MCP / 飞书等外部智能体,
        # 它们是另一条生命周期(进程可能还活着、还在等人点),不该被这里顺手清掉。
        db.execute(
            update(ToolConfirmation)
            .where(
                ToolConfirmation.session_id.in_([session.id for session in stale]),
                ToolConfirmation.status == "pending",
            )
            .values(status=card_expiry.EXPIRED, error=card_expiry.EXPIRY_BACKEND_RESTARTED, resolved_at=now())
        )
    #: **认领了、没落结果的卡**(`approved`)不分挂在哪儿,全部记成「未知」:认领是**本进程**做的,
    #: 重启之后本进程里没有任何在执行的卡,此刻的 approved 一定是上一个进程留下的。上面那一笔只管
    #: running 会话里的 pending;这一笔必须无条件跑 —— 挂在外部智能体(session_id 为空)名下的卡
    #: 也会被本进程认领、执行,死在中间时同样会永远停在「正在执行」。
    unknown = card_expiry.resolve_interrupted_executions(db)
    if unknown:
        logger.warning("resolved %d confirmation(s) left approved by the previous run as unknown", unknown)
    #: 被重启打断的不只是回执:会话忙时排队的那条用户消息也没有线程了。此前只有回执会
    #: 重新 drain,排队的消息会永远躺着,而下一条新消息还会插到它前面。**所有 running 被拨回
    #: idle 的会话**都在这里对账,不只飞书;排队消息就是该接着跑的那一轮。
    for session in stale:
        if session.id not in redeliver and _runnable_queued(db, session):
            redeliver.append(session.id)
    #: 飞书还有一条独立来源:会话在消息落库后才崩溃时,status 可能已经是 idle;它没有 running
    #: 可拨,但 queue 里仍有一条。这里保留原来的飞书全量对账。
    for session in db.scalars(select(AgentSession).where(AgentSession.origin == "feishu")).all():
        if session.id not in redeliver and _runnable_queued(db, session):
            redeliver.append(session.id)
    if redeliver:
        #: 提交之后才 drain:它开自己的会话、起一轮,得读到刚提交的「待送」。
        after_commit(db, lambda: [_drain_queue(session_id) for session_id in redeliver])
    #: 兜底清理:正常收尾与上面的「读完就删」都收不掉的行(收尾代码没跑到、会话也没在跑),
    #: 按天收走 —— 不让这张过程表跟着对话历史无限增长。一次启动扫一遍,不是每轮。
    try:
        pruned = prune_turn_events(db)
        if pruned:
            logger.info("pruned %d stale agent turn event(s)", pruned)
    except Exception:  # noqa: BLE001 —— 启动路径:清理扫不动也不能连累后端起来
        logger.warning("could not prune stale agent turn events", exc_info=True)
    # 不提交:重启收尾是一次用例,几张表收完一起提交(见 domain/restart.settle_previous_run)。
    return len(stale)


def _redeliver_receipt_if_unread(db: Session, session: AgentSession) -> bool:
    """重启时找一个**已交出但模型还没消费**的回执,重新标成待送。

    `consumed=True` 是模型真的产出过正文/思考/工具调用的确认(见 `_mark_receipts_consumed`)。
    没有这个标记的回执可能是被重启掐在“刚起跑、还没有任何输出”的窗口里，也可能根本没有开始；
    两者都应当重投。

    扫描而不是只看最后一条：回执开跑后马上会有一条 streaming 草稿，最后一条永远不是回执。
    遇到它之后**已完成**的助手消息就说明回执被回答过了；streaming 草稿不算回答，继续往前找。
    已经标着待送的(会话忙时到的回执)不用动 —— 它本来就会被下一轮取走。任务被清掉、或没有
    归属人时不动：送也送不到。
    """
    rows = db.scalars(
        select(AgentMessage)
        .where(AgentMessage.session_id == session.id)
        .order_by(AgentMessage.created_at.desc())
    ).all()
    for row in rows:
        if row.role == JOB_RECEIPT_ROLE:
            payload = dict(row.payload or {})
            if payload.get("undelivered") or payload.get("consumed"):
                return False
            job = db.get(Job, str(payload.get("job_id") or ""))
            owner_id = job.created_by if job is not None else None
            if not owner_id:
                return False
            payload["undelivered"] = True
            payload["deliver_as"] = owner_id
            row.payload = payload
            return True
        if row.role == "assistant" and not (row.payload or {}).get("streaming"):
            # 回执之后已经有一条完成的回答：模型已经处理过它了。
            return False
    return False


#: 中断说明的原文。外部渠道(飞书等)要把同一句话发回聊天里 —— 只写进库的话,
#: 桌面端看得到,而在飞书里发消息的那个人只看到一片沉默,和"还在处理"分辨不出来。
INTERRUPTED_NOTICE = "上一轮对话因后端重启而中断,请重新发送。"

#: 「这一轮是被后端重启掐断的」的机器标记,落在消息 payload 的 `error_kind` 里。
#: **不能用文案判断**(文案会翻译、会改)。前端据此把中断与真实失败分开统计:中断不是失败。
#: 旧消息没有这个标记 → 按真实失败算(见前端 tallyTurnFailures),不为旧数据写分支。
RESTART_ERROR_KIND = "restart"


def interrupted_external_sessions(db: Session, origin: str) -> list[tuple[str, str, str]]:
    """刚被拨回 idle、且来自某个外部渠道的会话 → [(external_key, 通知文案, 消息 id)]。

    给调用方(main.py 的启动流程)去把中断说明发回原聊天。**不在 host 里直接发**:
    host 属于 ai 层,而渠道在 integrations 层 —— 反过来 import 就成了环(领域层回调集成层
    那个环这个仓库已经踩过一次)。所以这里只报告"谁被中断了",发不发、怎么发由组合层决定。

    **发过的不再报。** 判据是"最后一条消息带中断标记",而聊天里之后没人说话的话,它就
    一直是最后一条 —— 开发模式 --reload 频繁重启,每次启动都把同一句话再发一遍,飞书那头
    收到的是一串「请重新发送」(真机反馈)。所以调用方发成功后要调 mark_interrupt_notified,
    这里跳过已标记的。
    """
    sessions = db.scalars(
        select(AgentSession).where(AgentSession.origin == origin, AgentSession.external_key.isnot(None))
    ).all()
    out: list[tuple[str, str, str]] = []
    for session in sessions:
        last = session.messages[-1] if session.messages else None
        if last is None or last.error != "backend restarted mid-turn":
            continue
        if (last.payload or {}).get("interrupt_notified"):
            continue
        out.append((session.external_key or "", INTERRUPTED_NOTICE, last.id))
    return out


def mark_interrupt_notified(db: Session, message_id: str) -> None:
    """记下「这条中断说明已经发到外部渠道了」,下次启动不再重发。"""
    message = db.get(AgentMessage, message_id)
    if message is None:
        return
    message.payload = {**(message.payload or {}), "interrupt_notified": True}
    db.commit()


def cancel_queued_message(db: Session, session: AgentSession, message_id: str) -> list[str]:
    """Drop a message that has not run yet."""
    message = db.get(AgentMessage, message_id)
    if message is None or message.session_id != session.id or not (message.payload or {}).get("queued"):
        raise HostError("agentErr_messageAlreadyRunning")
    if (message.payload or {}).get("steer_pending"):
        # 已经点过插话、但模型还没消费：把 sidecar 的 steer 队列按剩余 pending 重新声明。
        # pi 只能清空整队，不能删单条；`set_turn_queue` 就是为这个场景保留的幂等接口。
        remaining = [
            {
                "steerId": item.id,
                "prompt": user_prompt(item.content, item.payload or {}, db=db, workspace_id=session.workspace_id),
            }
            for item in _queued_messages(db, session)
            if item.id != message_id and (item.payload or {}).get("steer_pending")
        ]
        turn_runtime().set_queue(session.id, remaining)
    db.delete(message)
    db.flush()
    return [item.content for item in _queued_messages(db, session)]


def _queued_messages(db: Session, session: AgentSession) -> list[AgentMessage]:
    """Messages waiting to be run, oldest first.

    Marked explicitly rather than inferred from position: once a message is steered into the
    running turn it is no longer queued, and no amount of looking at where it sits in the
    transcript can tell you that.
    """
    messages = db.scalars(
        select(AgentMessage)
        .where(AgentMessage.session_id == session.id, AgentMessage.role == "user")
        .order_by(AgentMessage.created_at)
    )
    return [message for message in messages if (message.payload or {}).get("queued")]


def _runnable_queued(db: Session, session: AgentSession) -> list[AgentMessage]:
    """排着、而且轮得到的那些:被停止扣下的(`held`)等人点「继续发送」。"""
    return [message for message in _queued_messages(db, session) if not (message.payload or {}).get("held")]


def _hold_queue(db: Session, session: AgentSession) -> int:
    """用户按停止停下了这一轮:**此刻排着的话扣下**,不在收尾的 drain 里自动接着跑(维护者 2026-10-09 拍板 D63)。

    按停止往往是「它跑偏了」;停之前顺手排的那句多半是基于跑偏的内容写的,此前它在停下之后半秒就作为新的一轮开跑,
    还得再按一次停止。扣下的留在排队条里,由人点「继续发送」(`resume_queued_message`)、插话或删掉。只扣**此刻**排着的:
    之后再排的照常排队。不是用户停的(出错、整轮超时、整理上下文)照旧接着跑 —— 那不是「它跑偏了」。
    """
    held = 0
    for message in _queued_messages(db, session):
        if (message.payload or {}).get("held"):
            continue
        message.payload = {**(message.payload or {}), "held": True}
        held += 1
    return held


def resume_queued_message(db: Session, session: AgentSession, message_id: str) -> None:
    """「继续发送」:把停止时扣下的那条放回队列。调用方提交之后 drain(`drain_queue_after_commit`)—— 空闲就当场开跑,
    正忙就排在这一轮后面。"""
    message = db.get(AgentMessage, message_id)
    if message is None or message.session_id != session.id or not (message.payload or {}).get("queued"):
        raise HostError("agentErr_queuedMessageMissing")
    payload = dict(message.payload or {})
    payload.pop("held", None)
    message.payload = payload
    db.flush()


def drain_queue_after_commit(db: Session, session_id: str) -> None:
    """这次事务提交之后跑一次 drain(它开自己的会话、起下一轮,得读到刚提交的那一份)。"""

    after_commit(db, lambda: _drain_queue(session_id))


def _unqueue(db: Session, message: AgentMessage) -> None:
    """Take a message out of the queue, as of now.

    The timestamp is restamped on purpose. The transcript is ordered by created_at, and a
    queued message was stamped when it was typed — long before it was sent. Left alone it
    sorts ahead of the answer to the previous turn, so a conversation reads as every question
    in a row followed by every answer in a row. It enters the conversation when it is
    dequeued, and that is the time the transcript should show.

    Assigning a new dict matters too — mutating the JSON column in place leaves SQLAlchemy
    seeing no change and the write silently does nothing.
    """
    payload = dict(message.payload or {})
    payload.pop("queued", None)
    payload.pop("queued_by", None)
    payload.pop("held", None)
    payload.pop("steer_pending", None)
    message.payload = payload
    message.created_at = now()


def steer_queued_message(db: Session, session: AgentSession, message_id: str, user: User) -> bool:
    """Cut a queued message into the running turn instead of waiting for it.

    Returns False when there was no live turn to cut into — the message stays queued and will
    run on its own, which is a better outcome than reporting a failure the user cannot act on.
    """
    message = db.get(AgentMessage, message_id)
    if message is None or message.session_id != session.id or not (message.payload or {}).get("queued"):
        raise HostError("agentErr_queuedMessageMissing")
    # 插话那一份和直发、排队同一个 user_prompt:引用清单、「/」点名的技能都要跟着进去。
    payload = message.payload or {}
    prompt = user_prompt(message.content, payload, db=db, workspace_id=session.workspace_id)
    # **先把 pending 落库再发 steer。** sidecar 可能在 `steer_turn` 返回前就回传
    # `steer_applied`；后台线程若先出队，API 再拿旧 payload 写回会把消息变回 queued。
    pending_payload = dict(payload)
    pending_payload["steer_pending"] = True
    message.payload = pending_payload
    db.commit()
    if not turn_runtime().steer(session.id, prompt, steer_id=message.id):
        # 那一轮刚好结束了：撤回 pending，保持 queued，下一轮照常执行。
        message.payload = {key: value for key, value in pending_payload.items() if key != "steer_pending"}
        db.commit()
        return False
    return True


def queued_messages(db: Session, session: AgentSession) -> list[AgentMessage]:
    """Public view of what is still waiting behind the current answer."""
    return _queued_messages(db, session)


def stop_turn(db: Session, session: AgentSession) -> bool:
    """Stop the running turn. Whatever it already produced is kept and persisted.

    Returns False when nothing was running — a stop button the user pressed a moment too late
    is not an error, and reporting one would be noise.
    """
    if session.status != "running":
        return False
    stopped = turn_runtime().abort(session.id)
    if not stopped and turn_scheduler.cancel(session.id):
        #: 还在准入队列里,根本没起 sidecar。把流收掉、会话放回 idle;用户那句消息仍在,
        #: 只是这一轮没有开始 —— 再发一句就是新的一轮。
        #: 这时也要扣下**此前排着的**消息(D63):用户按停止说明他不想让这一串继续跑。
        _hold_queue(db, session)
        _stream_finish(session.id, "", _stream_turn_id(session.id))
        session.status = "idle"
        session.updated_at = now()
        return True
    return stopped


def compact_session_context(db: Session, session: AgentSession, user: User) -> dict:
    """手动整理上下文(界面上的「立即压缩」)。

    压缩本身要调一次模型做摘要,所以它是用户主动触发而不是后台悄悄跑。压完把新的
    adapter_state 回存,并在对话里留一条 system 消息 —— **压缩必须被看见**:静默压缩会让
    用户以为模型"忘了"早期内容,而实际上是我们主动移走的。

    **压缩期间这段对话是占着的**(和一轮同一个条件更新,`_claim_idle_session`):此前它不认领,摘要要几十秒,这期间发出的
    一句照常起一轮;两边各读一份记忆、各写回一份,后写的盖掉先写的 —— 压缩期间说的那句(和它的回答)从模型记忆里消失,或者
    压缩白做(智能体那一路 AGENT-5,假模型复现过)。现在压缩期间来的话照排队的规矩进队,压完 drain;正有一轮在跑时不压(409)。
    摘要那几十秒也不攥着这次请求的数据库连接(和一轮的三段式同一个理由)。
    """
    session_id = session.id
    #: 认领自己一个短事务:认领之后读的那份记忆是**认领那一刻**的(这次请求一开头读的那份可能已经被刚收尾的一轮改过)。
    with unit_of_work() as claim:
        if not _claim_idle_session(claim, session_id):
            raise HostError("agentErr_compactWhileRunning")
        row = claim.get(AgentSession, session_id)
        profile_id, model, owner_id, before = row.provider_profile_id, row.model or "", row.owner_user_id, row.adapter_state
    token = ""
    try:
        provider_dict, agent_model, _profile = resolve_chat_provider(db, profile_id, model, user_id=owner_id)
        token = mint_tool_token(db, user)
        db.close()
        compaction_id = uuid.uuid4().hex
        result = turn_runtime().compact(
            api_base=f"http://{settings.backend_host}:{settings.backend_port}",
            token=token,
            provider=provider_dict,
            model=agent_model,
            adapter_state=before,
            request_id=compaction_id,
        )
        with unit_of_work() as write:
            row = write.get(AgentSession, session_id)
            if row is None:
                return {"context": None, "compaction": None}
            if result.adapter_state is not None:
                row.adapter_state = result.adapter_state
            if result.usage:
                # 摘要也是一次真实模型调用。手动压缩没有 assistant 消息可挂账，
                # 以会话为来源、这次压缩 id 为幂等键；轮前压缩则已并入 agent_turn，不另记一笔。
                with billable(
                    write,
                    user_id=owner_id,
                    capability="chat",
                    operation="agent_compaction",
                    workspace_id=row.workspace_id,
                    provider_profile_id=_profile.id,
                    provider=_profile.vendor,
                    model=agent_model or "",
                    source_type="agent_session",
                    source_id=session_id,
                    idempotency_key=f"agent-compaction:{compaction_id}",
                ) as call:
                    call.meter(_turn_metering("", "", result.usage), raw=result.usage)
            if result.compaction:
                write.add(
                    AgentMessage(
                        session_id=session_id,
                        role="system",
                        content="",
                        payload={"compaction": result.compaction, **({"context": result.context} if result.context else {})},
                    )
                )
            write.flush()
            # 压完的水位**在这边重算**,不用 sidecar 回报的那份:后者只有 {tokens, window},没有分项。
            # 两条路给两种形状,界面就得判断"这次有没有明细" —— 而那正是同一个数有两个来源的代价。
            return {"context": session_context(write, row), "compaction": result.compaction}
    finally:
        _release_after_compaction(session_id, token)


def _release_after_compaction(session_id: str, token: str) -> None:
    """压缩收尾(成功、失败都走):放开这段对话、收回那份令牌,再把压缩期间排进来的话跑掉。"""
    try:
        with unit_of_work() as db:
            row = db.get(AgentSession, session_id)
            if row is not None:
                row.status = "idle"
            if token:
                revoke_session(db, token)
    except Exception:  # noqa: BLE001 —— 对话可能刚被删掉
        logger.warning("could not release session %s after compaction", session_id)
    _drain_queue(session_id)


def tool_definition_tokens(db: Session, session: AgentSession) -> int:
    """工具定义每轮重发一遍占掉多少 —— 这个应用里通常是**最大的一块**。

    按 sidecar 实际发出去的形状估:名字 + 描述 + 参数 schema 的 JSON。它不随对话增长,所以
    一条消息都没有的会话也已经占掉了一大块 —— 那正是这一屏要说清的事。

    清单和 /api/agent/tools 同一个函数、同一个答案(按这段对话的主人、这一轮在哪说的裁,ADR 0044 §8)—— 面板上的水位就是
    这一处这一轮真发出去的那份。
    """

    payload = json.dumps(
        [
            {"name": spec.name, "description": spec.description, "parameters": spec.parameters}
            for spec in visible_tool_specs(agent_tool_specs(db, session.owner_user_id, session))
        ],
        ensure_ascii=False,
    )
    return math.ceil(len(payload) / CHARS_PER_TOKEN)


def session_context(db: Session, session: AgentSession) -> dict | None:
    """会话当前的上下文水位。

    没配供应商时返回 None(整条不显示)。但**窗口取不到不等于未知**:sidecar 那边一直在用
    sidecar 会按端点位置选择回退值，所以这里也走同一规则 —— 藏起来会让用户以为"没有上限"。
    """
    try:
        provider_dict, agent_model, profile = resolve_chat_provider(
            db,
            session.provider_profile_id,
            session.model or "",
            user_id=session.owner_user_id,
        )
    except Exception:  # noqa: BLE001 — 没配供应商时不该让会话详情整个失败
        return None
    if not provider_dict or not agent_model:
        return None
    window = provider_dict.get("context_window")
    if not window:
        # 订阅计划的窗口在 pi 的目录里,后端拿不到;登录时存下的 model_catalog 有这份。
        # 会话没有显式选模型时,resolve_chat_provider 会落到用户的默认模型。此时
        # session.provider_profile_id 仍为空,但目录属于刚解析出来的 profile —— 继续拿
        # session 上的空值去查会错过真实窗口。结果就是 K3 的 1M 窗口显示成通用回退值。
        resolved_profile_id = getattr(profile, "id", None) or session.provider_profile_id
        for entry in session_model_catalog(db, resolved_profile_id, session.owner_user_id):
            if entry.get("id") == agent_model:
                window = entry.get("contextWindow") or entry.get("context_window")
                break
    window = int(window) if window else fallback_context_window(str(provider_dict.get("base_url") or ""))
    return {
        "tokens": context_tokens(session.adapter_state),
        "window": window,
        # 分项由**后端**给:算它需要系统提示的实际内容和工具清单,那两样都在服务端。前端猜不
        # 出来,而猜出来的分项比没有分项更糟 —— 它看起来是测量结果。
        **context_breakdown(
            session.adapter_state,
            system_prompt=build_system_prompt(db, session, sees_images=sees_images(provider_dict)),
            tool_tokens=tool_definition_tokens(db, session),
            window=window,
        ),
    }


def session_model_catalog(db: Session, profile_id: str | None, user_id: str | None) -> list[dict]:
    """订阅计划登录后存下的模型目录;没有就是空列表。"""
    if not profile_id:
        return []


    # 目录跟着钥匙走:两个人的订阅档位可以不一样,拿别人的目录去算窗口是错的。
    mine = provider_credentials.get(db, profile_id, user_id) if user_id else None
    catalog = mine.model_catalog if mine is not None else None
    return [entry for entry in (catalog or []) if isinstance(entry, dict)]
