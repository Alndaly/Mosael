"""确认卡交给宿主那一侧的人来点(ADR 0125 决定 3):MCP elicitation。

判定一点没变(开卡、自动放行、规则都照旧);变的只是**谁能点「同意」**。一张卡能不能交给宿主,三道闸写在
`confirmations.host_refusal`(作用域、勾过的档位、「每次都问」)—— 问了也批不了的,不问。客户端没声明能弹表单的也不问。
不问的卡原样留在 Mosael 里等人,MCP 这边回一句「去 Mosael 里确认」和卡的 id(`outcome`),宿主之后可以调 `get_confirmation` 看结局。
这不是兼容分支,是能力协商:同一张卡,换一个能点它的人。

两种协议年代,同一件事:
- **2025-11-25 及以前**:调用进行到一半,服务端发一个 `elicitation/create`,等客户端回;
- **2026-07-28 起**:服务端回 `InputRequiredResult`(要问的表单 + 一段 `request_state`),客户端问完带着答案**重发原调用**。
  `request_state` 是客户端原样回传的,不可信:它只用来认出「这是对哪张卡的回答」,卡在不在、能不能批,批的时候照样过全部的闸。

批 / 拒最终都落到 `approve_via_host` / `reject_via_host`,和桌面、飞书、手机同一份实现;留痕 `decision_mode = "host"`、`decided_via = 应用`。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import anyio.to_thread
import mcp_types as types
from mcp.server.context import ServerRequestContext
from mcp_types.version import is_version_at_least

from app.api.schemas import ConfirmationOut
from app.core.i18n import tr
from app.core.unit_of_work import unit_of_work
from app.db.models import ToolConfirmation, User
from app.domain.agent.confirmable.registry import tool_spec
from app.domain.agent.confirmations import approve_via_host, host_refusal, reject_via_host
from app.domain.permissions import NotVisible
from app.mcp import results
from app.mcp.auth import McpCaller

#: `InputRequiredResult.input_requests` 里这张卡那一问的键。
CARD_INPUT = "mosael_card"
#: 从这一版起,问人改成回 `InputRequiredResult`、由客户端重发(SEP-2322)。
_INPUT_REQUIRED_SINCE = "2026-07-28"


@dataclass(frozen=True)
class Card:
    """一张卡此刻的样子(查过就是快照,不带 ORM 行出线程)。"""

    id: str
    tool: str
    permission: str
    summary: str
    status: str
    result: Any
    error: str
    #: 这个应用为什么批不了它(文案 key);能批是 None。
    refusal: str | None
    #: 卡上能拨的开关和它们此刻的值(见 ConfirmableTool.choices)。
    choices: dict[str, bool]


def look(caller: McpCaller, card_id: str) -> Card:
    """查一张卡。别的工作区里的卡对这个应用不存在(和 HTTP 那条一样是「找不到」)。"""
    with unit_of_work() as db:
        return _card(db, caller, _visible(db, caller, card_id))


async def decide(
    ctx: ServerRequestContext[Any, Any], caller: McpCaller, card: Card, params: types.CallToolRequestParams, *, state: str
) -> Card | types.InputRequiredResult:
    """把这张卡交给宿主的人。返回卡的结局(批了 / 拒了 / 没问或没答,仍是 pending),或让客户端问完重发(新协议)。

    `state`:这一问在新协议里写进 `request_state` 的那段话,重发时据它认出答的是这一问(工具层是卡 id,智能体层另有讲究)。
    """
    if card.status != "pending" or card.refusal is not None or not _can_ask(ctx):
        return card
    if _asks_by_retry(ctx):
        answer = _answer_in(params, state)
        if answer is None:
            return types.InputRequiredResult(
                input_requests={CARD_INPUT: types.ElicitRequest(params=_form(card))}, request_state=state
            )
    else:
        form = _form(card)
        answer = await ctx.session.elicit_form(form.message, form.requested_schema, related_request_id=ctx.request_id)
    return await anyio.to_thread.run_sync(_apply, caller, card.id, answer)


def outcome(card: Card) -> types.CallToolResult:
    """卡的结局交回宿主:执行了给结果,失败是错误,拒了说一声,还等着就说去哪点。"""
    base = {"confirmation_id": card.id, "tool": card.tool, "status": card.status}
    if card.status == "executed":
        return results.data({**base, "result": card.result})
    if card.status == "failed":
        return results.failure(tr("mcpCard_failed", summary=card.summary, error=card.error))
    if card.status == "pending":
        reason = tr(card.refusal) if card.refusal else tr("mcpCard_hostCannotAsk")
        return results.data({**base, "message": tr("mcpCard_waiting", summary=card.summary, reason=reason)})
    return results.data({**base, "message": tr("mcpCard_notApproved", summary=card.summary)})


def _apply(caller: McpCaller, card_id: str, answer: types.ElicitResult) -> Card:
    """宿主的人答了:同意就批(带上他拨过的开关),拒绝就拒,关掉对话框就当没答,卡照旧等着。"""
    with unit_of_work() as db:
        row = _visible(db, caller, card_id)
        user = db.get(User, caller.user_id)
        if answer.action == "accept" and row.status == "pending":
            choices = {key: value for key, value in (answer.content or {}).items() if isinstance(value, bool)}
            row = approve_via_host(db, user, caller.app, row, choices or None)
        elif answer.action == "decline" and row.status == "pending":
            row = reject_via_host(db, user, caller.app, row)
        return _card(db, caller, row)


def _visible(db: Any, caller: McpCaller, card_id: str) -> ToolConfirmation:
    row = db.get(ToolConfirmation, card_id)
    if row is None or row.workspace_id != caller.app.workspace_id:
        raise NotVisible("Not found")
    return row


def _card(db: Any, caller: McpCaller, row: ToolConfirmation) -> Card:
    shown = ConfirmationOut.model_validate(row)
    spec = tool_spec(row.tool)
    payload = row.payload or {}
    return Card(
        id=row.id,
        tool=row.tool,
        permission=row.permission,
        summary=shown.summary,
        status=row.status,
        result=row.result,
        error=row.error or "",
        refusal=host_refusal(caller.app, row) if row.status == "pending" else None,
        choices={name: bool(payload.get(name)) for name in (spec.choices if spec else ())},
    )


def _form(card: Card) -> types.ElicitRequestFormParams:
    """问宿主的人的那张表:一句话说清要做什么、在哪一档;卡上能拨的开关(若有)作为布尔项,缺省是开卡时的值。"""
    properties = {
        name: {"type": "boolean", "title": tr(f"mcpChoice_{name}"), "default": value} for name, value in card.choices.items()
    }
    return types.ElicitRequestFormParams(
        message=tr("mcpCard_ask", summary=card.summary, tier=tr(f"mcpTier_{card.permission}")),
        requested_schema={"type": "object", "properties": properties},
    )


def _can_ask(ctx: ServerRequestContext[Any, Any]) -> bool:
    """客户端声明了能弹表单。只写 `elicitation: {}`(分模式之前唯一的写法)也算;只声明了 url 模式的不算。"""
    capabilities = ctx.session.client_capabilities
    elicitation = capabilities.elicitation if capabilities is not None else None
    return elicitation is not None and (elicitation.form is not None or elicitation.url is None)


def _asks_by_retry(ctx: ServerRequestContext[Any, Any]) -> bool:
    return is_version_at_least(ctx.protocol_version, _INPUT_REQUIRED_SINCE)


def _answer_in(params: types.CallToolRequestParams, state: str) -> types.ElicitResult | None:
    """重发的调用里,对**这一问**的回答。`request_state` 对不上的不认 —— 那是对别的卡、或上一轮的回答。"""
    if params.request_state != state:
        return None
    answer = (params.input_responses or {}).get(CARD_INPUT)
    return answer if isinstance(answer, types.ElicitResult) else None
