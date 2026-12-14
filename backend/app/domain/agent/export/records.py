"""一段对话 → 一串导出记录(ADR 0126 决定 3)。两种格式(`jsonl` / `markdown`)都从这一份读,只是写法不同。

记录是**有类型的一行一件事**,顺序就是发生的顺序:

- `session`:第一行,这段对话是什么(标题、家、模型、思考档、权限档、导出格式版本);
- `message`:一条消息。助手消息带 `steps`(思考、正文、工具调用、hook 的执行,原样顺序)、`usage`(耗时与 token)、
  `billing`(这一轮记的那几笔账:主轮、子智能体、整理上下文,各记在实际用的模型上);
- `confirmation`:没挂在任何一次工具调用上的确认卡(挂上了的在那一步的 `confirmation` 里,不重复)。

**不导出的**:`adapter_state`(模型内部格式,可能含被裁掉的大结果)、系统提示快照、任何凭据、确认卡的判定细节
(判断者的输入)。工具参数、路径、内容原样 —— 那是用户自己的数据。工具结果只留**摘要**:文字截到
`RESULT_TEXT_LIMIT` 字,图片只记张数,`details`(界面用的结构化附件)不要。
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import app_version
from app.core.i18n import get_current_locale
from app.db.models import AgentMessage, AgentSession, ProviderUsageEvent, ToolConfirmation, now
from app.domain.agent.confirmations import card_parts

#: 导出格式的名字与版本。字段只增不改;要改形状就升版本号,读的一方据此分辨。
EXPORT_FORMAT = "mosael.agent-session/1"
#: 一次工具结果在导出里最多留多少字。够读懂结果说了什么,又不让一个几万字的网页把文件撑爆
#: (完整结果在对话里点开那一步能看;落盘的大结果按 ADR 0126 决定 6 在数据目录里)。
RESULT_TEXT_LIMIT = 2000

Record = dict[str, Any]


def session_records(db: Session, session: AgentSession) -> Iterator[Record]:
    """按发生顺序吐出这段对话的全部导出记录。调用方先做过读权限校验(`readable_session`)。"""
    messages = list(db.scalars(
        select(AgentMessage).where(AgentMessage.session_id == session.id).order_by(AgentMessage.created_at)
    ))
    billing = _billing_by_message(db, [message.id for message in messages])
    cards = list(db.scalars(
        select(ToolConfirmation).where(ToolConfirmation.session_id == session.id).order_by(ToolConfirmation.created_at)
    ))
    cards_by_call = {card.tool_call_id: card for card in cards if card.tool_call_id}
    attached: set[str] = set()

    yield _session_record(session)
    loose = [card for card in cards if not card.tool_call_id]
    for message in messages:
        while loose and loose[0].created_at < message.created_at:
            yield _confirmation_record(loose.pop(0))
        if (message.payload or {}).get("streaming"):
            continue  # 还在写的草稿:这一轮没结束,导出它只会是半句话
        yield _message_record(message, billing.get(message.id, []), cards_by_call, attached)
    for card in loose:
        yield _confirmation_record(card)
    for card in cards:
        if card.tool_call_id and card.tool_call_id not in attached:
            # 卡上记着调用 id,时间线里却没有那一步(那一段被插话截断、或那轮落库前就崩了):单独成行,不丢。
            yield _confirmation_record(card)


def _session_record(session: AgentSession) -> Record:
    return {
        "type": "session",
        "format": EXPORT_FORMAT,
        "id": session.id,
        "title": session.title,
        "created_at": _iso(session.created_at),
        "updated_at": _iso(session.updated_at),
        "exported_at": _iso(now()),
        "app_version": app_version(),
        "home": {"kind": session.home_kind, "id": session.home_id},
        "model": {"provider_profile_id": session.provider_profile_id, "model": session.model or ""},
        "thinking_level": session.thinking_level,
        "permission_mode": session.permission_mode,
    }


def _message_record(
    message: AgentMessage,
    billing: list[ProviderUsageEvent],
    cards_by_call: dict[str, ToolConfirmation],
    attached: set[str],
) -> Record:
    payload = message.payload or {}
    record: Record = {
        "type": "message",
        "id": message.id,
        "role": message.role,
        "created_at": _iso(message.created_at),
        "content": message.content,
    }
    if message.error:
        record["error"] = message.error
    if message.role == "assistant":
        steps = _steps(payload.get("timeline") or [], cards_by_call, attached)
        if steps:
            record["steps"] = steps
        usage = _usage(payload.get("usage"))
        if usage:
            record["usage"] = usage
        if billing:
            record["billing"] = [_billing_record(event) for event in billing]
        if payload.get("stopped"):
            record["stopped"] = True
        if payload.get("compaction"):
            record["compacted"] = True
    return record


def _steps(timeline: list[Any], cards_by_call: dict[str, ToolConfirmation], attached: set[str]) -> list[Record]:
    """时间线 → 导出的步骤。子智能体的步骤(`subtool`)挂回派它的那一步的 `steps` 里。"""
    steps: list[Record] = []
    tools: dict[str, Record] = {}
    for item in timeline:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind in ("text", "thinking") and item.get("text"):
            step: Record = {"kind": kind, "text": str(item["text"])}
            if kind == "thinking" and isinstance(item.get("duration_seconds"), (int, float)):
                step["duration_seconds"] = item["duration_seconds"]
            steps.append(step)
        elif kind in ("tool", "subtool") and isinstance(item.get("tool"), dict):
            step = _tool_step(item["tool"], cards_by_call, attached)
            parent = tools.get(str(item.get("parent_id") or "")) if kind == "subtool" else None
            if parent is not None:
                parent.setdefault("steps", []).append(step)
            else:
                steps.append(step)
                tools[step["id"]] = step
        elif kind == "hook" and isinstance(item.get("hook"), dict):
            steps.append(_hook_step(item["hook"]))
    return steps


def _hook_step(run: dict[str, Any]) -> Record:
    """一条 hook 的一次执行(ADR 0126 决定 4):哪条、什么时刻、绑的哪个工具、结局、用时、它说了什么(已截短)。"""
    usage = run.get("usage") if isinstance(run.get("usage"), dict) else {}
    step: Record = {
        "kind": "hook",
        "label": str(run.get("label") or ""),
        "moment": str(run.get("moment") or ""),
        "action": str(run.get("action") or ""),
        "status": str(run.get("status") or ""),
    }
    for key in ("tool", "tool_call_id", "output", "job_id"):
        if run.get(key):
            step[key] = run[key]
    if isinstance(usage.get("duration_seconds"), (int, float)):
        step["duration_seconds"] = usage["duration_seconds"]
    return step


def _tool_step(tool: dict[str, Any], cards_by_call: dict[str, ToolConfirmation], attached: set[str]) -> Record:
    call_id = str(tool.get("id") or "")
    usage = tool.get("usage") if isinstance(tool.get("usage"), dict) else {}
    step: Record = {
        "kind": "tool",
        "id": call_id,
        "name": str(tool.get("name") or ""),
        "args": tool.get("args"),
        "status": str(tool.get("status") or ""),
    }
    if isinstance(usage.get("duration_seconds"), (int, float)):
        step["duration_seconds"] = usage["duration_seconds"]
    result = result_summary(tool.get("result"))
    if result is not None:
        step["result"] = result
    card = cards_by_call.get(call_id)
    if card is not None:
        attached.add(call_id)
        step["confirmation"] = _card_fields(card)
    return step


def result_summary(result: Any) -> Record | None:
    """工具结果 → 摘要:文字(截到 `RESULT_TEXT_LIMIT`)、图片张数、截没截。`details` 不要。"""
    if result is None:
        return None
    content = result.get("content") if isinstance(result, dict) else result
    parts = content if isinstance(content, list) else [content]
    texts: list[str] = []
    images = 0
    for part in parts:
        if isinstance(part, dict) and part.get("type") == "image":
            images += 1
        elif isinstance(part, dict) and part.get("type") == "text":
            texts.append(str(part.get("text") or ""))
        elif isinstance(part, str):
            texts.append(part)
    text = "\n".join(piece for piece in texts if piece)
    summary: Record = {"text": text[:RESULT_TEXT_LIMIT]}
    if len(text) > RESULT_TEXT_LIMIT:
        summary["truncated_from"] = len(text)
    if images:
        summary["images"] = images
    return summary


def _usage(usage: Any) -> Record:
    """这一轮的耗时与 token。token 取运行时报的那份计量(`metering`)里的数,`token_estimate` 标出是不是估的。"""
    if not isinstance(usage, dict):
        return {}
    out: Record = {
        key: usage[key] for key in ("duration_seconds", "first_token_seconds") if isinstance(usage.get(key), (int, float))
    }
    metering = usage.get("metering") if isinstance(usage.get("metering"), dict) else {}
    tokens = {
        key: value for key, value in metering.items()
        if key.endswith("tokens") and isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    if tokens:
        out["tokens"] = tokens
    if metering.get("token_estimate"):
        out["token_estimate"] = True
    return out


def _billing_by_message(db: Session, message_ids: list[str]) -> dict[str, list[ProviderUsageEvent]]:
    if not message_ids:
        return {}
    grouped: dict[str, list[ProviderUsageEvent]] = {}
    for event in db.scalars(
        select(ProviderUsageEvent)
        .where(ProviderUsageEvent.agent_message_id.in_(message_ids))
        .order_by(ProviderUsageEvent.created_at)
    ):
        grouped.setdefault(str(event.agent_message_id), []).append(event)
    return grouped


def _billing_record(event: ProviderUsageEvent) -> Record:
    record: Record = {
        "operation": event.operation,
        "provider": event.provider,
        "model": event.model,
        "status": event.status,
        "units": event.units or {},
        "cost_confidence": event.cost_confidence,
    }
    if event.cost_micros is not None:
        record["cost"] = event.cost_micros / 1_000_000
        record["currency"] = event.currency
    return record


def _confirmation_record(card: ToolConfirmation) -> Record:
    return {"type": "confirmation", "tool": card.tool, "args": card.payload or {}, **_card_fields(card)}


def _card_fields(card: ToolConfirmation) -> Record:
    """卡上说了什么、结局如何、怎么过的。摘要按导出那个人的语言重新渲染(和应用里那张卡一样)。"""
    headline, _warning = card_parts(card.summary_key, card.summary_params or {}, get_current_locale())
    fields: Record = {
        "id": card.id,
        "permission": card.permission,
        #: 老卡没有 key,那时 `summary` 就是它自己的原话。
        "summary": headline or card.summary,
        "status": card.status,
        "decision_mode": card.decision_mode,
        "created_at": _iso(card.created_at),
    }
    if card.resolved_at is not None:
        fields["resolved_at"] = _iso(card.resolved_at)
    if card.error:
        fields["error"] = card.error
    return fields


def _iso(moment: datetime | None) -> str | None:
    """库里存的是不带时区的 UTC(`db.models.now`);导出写明 `+00:00`,读的一方不用猜。"""
    return moment.replace(tzinfo=UTC).isoformat() if moment is not None else None
