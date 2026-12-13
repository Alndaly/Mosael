"""一份工具清单,交给正在用的那个智能体运行时(pi sidecar 等)。

此前有两份:仓库根的 mcp_server.py 给说 MCP 的客户端,agent-sidecar 里又给 pi 手写了一份;后者停在七个,pi 成了默认之后
静默少了十九个工具(web_search、fetch_url、edit_workflow……),模型调用时只得到「not found」。两份手抄的清单一定会漂,
而漂是无声的,所以只留一份:工具登记在 `domain/agent/tools/catalog`(本体在 `app/agent_tools/`),这里只把它暴露出去 ——
清单接口让运行时发现工具,调用接口让它不必重写就能跑一个。新加的工具对所有运行时立即可用。

**插件工具也在这份清单里**,展开成一等公民(`plugin__<插件>__<工具>`),而不是留在
list_plugin_tools/invoke_plugin_tool 那两个元工具后面。理由是发现成本:元工具意味着模型要先
"想到"可能有插件能帮上忙,再花一轮去列清单,才知道参数长什么样 —— 而它想不到的时候,用户
装的插件就等于不存在。展开之后,插件工具和内置工具在模型眼里没有区别,input_schema 也直接
在手上。清单只包含**已启用、权限已授、凭据已填**的插件,所以它的长度正好是用户自己开的那些。
"""

from __future__ import annotations

import difflib
import inspect
import json
import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.i18n import tr
from app.api.deps import CallingApp, CurrentUser, DbSession, PresentedToken, Tx
from app.domain.permissions import ensure_workspace_member
from app.core.security import find_session
# 清单本身在领域层 —— 上下文水位也要按它算"工具定义占了多少",而那段代码在 api 层之下。
from app.agent_tools.registry import ImageContent, TextContent, calling_as, confirmation_reply
from app.domain.agent.tools import catalog
from app.domain.agent.tools.exposure import ensure_exposed, external_tool_specs
from app.domain.agent.tools.capabilities import (
    CapabilityCard,
    capability_cards,
    capability_inputs,
    capability_spec,
    search_capabilities,
)
from app.domain.agent.tools.manifest import PLUGIN_TOOL_PREFIX, ToolSpec, agent_tool_specs
from app.domain.agent.autopilot import session_for_token
from app.domain.agent.confirmable.plugin_tools import exposed_tool
from app.domain.agent.plugin_lookup import PluginLookupError, unknown_inputs
from app.domain.agent.errors import ConfirmationError
from app.domain.agent.proposals import propose
from app.domain.agent.receipts import receipt_to_session
from app.domain.effects import needs_card
from app.domain.jobs import reset_receipt, set_receipt
from app.domain.plugins.errors import PluginDomainError
from app.domain.plugins.use_cases import invoke_tool
from app.domain.agent.sessions import session_of_token

logger = logging.getLogger(__name__)
router = APIRouter(tags=["agent-tools"])


class ToolInvocation(BaseModel):
    arguments: dict[str, Any] = {}
    # 确认卡上显示的请求方(如 "pi-agent");留空用注册表默认("mcp-agent")。
    requested_by: str = ""
    # **没有 session_id**:这次调用属于哪次对话,由调用方的令牌说了算(见下面 set_session_id 那段)。
    # 参数说的可以是任何值,令牌不行。
    #: 这是那次对话里的哪一次工具调用(运行时的 toolCallId)。开卡时记在卡上,只决定卡在对话里摆在哪一步 ——
    #: 和 session_id 相反,它不涉及授权,所以由调用方报(见 ToolConfirmation.tool_call_id)。
    tool_call_id: str = Field(default="", max_length=128)


@router.get("/agent/tools", response_model=list[ToolSpec])
def list_agent_tools(db: DbSession, user: CurrentUser, token: PresentedToken, app: CallingApp) -> list[ToolSpec]:
    """The tools an agent runtime may offer. Derived from the MCP registry, never a second list.

    sidecar 每一轮开始时拿这一轮的令牌来取 —— 令牌铸的时候就记着是哪段对话,于是清单按**这一轮在哪说的**裁(ADR 0044 §8,
    见 places.turn_place 与 tool_manifest.kits_for):ComfyUI 工作台里说的有 `comfy_*`、没有改 Mosael 画布的那一份,别处反过来。
    没有对话的调用方(登录令牌、MCP 直连)全给。

    外部应用拿到的是**对外清单**(ADR 0125 决定 2,见 tools/exposure):只给声明了 `audience="everyone"` 的内置工具。
    """
    if app is not None:
        return external_tool_specs(db, user.id, app)
    return agent_tool_specs(db, user.id, session_of_token(db, token))


def _missing_tool_message(name: str) -> str:
    """模型猜错工具名时,把相近的登记名摆出来 —— 只说 not found,它下一轮还会猜同一个。"""
    names = [one.name for one in catalog.definitions()]
    suggestions = difflib.get_close_matches(name, names, n=3, cutoff=0.6)
    if not suggestions:
        return f"Tool {name} not found"
    return f"Tool {name} not found. Did you mean: {', '.join(suggestions)}?"


def _accepted_names(fn: Any) -> list[str]:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return []
    return [
        name
        for name, param in signature.parameters.items()
        if param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    ]


def _fit_arguments(fn: Any, arguments: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """把模型给的参数收敛到这个工具真正接受的那些,返回 (可用参数, 被丢掉的键)。

    **多给一个键不该让整轮白跑**。模型经常顺手加上语义正确但工具没声明的键 —— 实际见过的是
    update_plan 收到一个顶层 `status`(它的每个 step 里确实有 status,模型把它抬了一层),
    于是 `fn(**arguments)` 抛 TypeError,整次调用 422,而它想做的事完全清楚。

    但**不能一律吞掉**:把必填参数拼错也表现为"多了一个不认识的键",这时静默丢弃会让工具
    带着默认值跑起来,做的是另一件事。所以只丢多余的;丢完之后必填项缺了,照样报错 ——
    而且报的是"这个工具接受哪些参数",比一句 Python 的 TypeError 更能让模型改对。
    """
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):  # 拿不到签名就原样放行,交给下面的 TypeError 兜底
        return dict(arguments), []
    accepts_kwargs = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())
    if accepts_kwargs:
        return dict(arguments), []
    known = {
        name
        for name, param in signature.parameters.items()
        if param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    fitted = {key: value for key, value in arguments.items() if key in known}
    dropped = [key for key in arguments if key not in known]
    return fitted, dropped


def _session_workspace(db: Any, token: str) -> str:
    """这份凭据所属那次对话的工作区。没有会话(登录令牌、MCP 直连)就是空串。"""

    session = session_of_token(db, token)
    return session.workspace_id if session is not None else ""


def _invoke_plugin_tool(
    db: Any, name: str, body: ToolInvocation, user: Any, token: str, workspace_id: str = ""
) -> dict[str, Any]:
    """把展开后的名字反查回 (连接, 工具) 并执行 —— **有后果的先开一张卡**。

    后果由工具在清单里声明(domain/effects):none 就地跑,走的是 invoke 这条**唯一**的插件执行
    路径 —— 权限校验、凭据注入、调用留痕都在那里,智能体不该有一条自己的捷径。花钱的、对外的、
    在本机跑代码的开一张以这个工具命名的卡(domain/agent/confirmable/plugin_tools),回包和内置的
    确认类工具一个形状 {confirmation_id, status: pending, …};批准之后走的还是同一个 invoke。

    工作区:参数给了用参数(上面已经过了 ensure_workspace_member),没给就用这份凭据那次对话的 ——
    sidecar 不带这个参数,而卡总得开在某个工作区里,插件交出的文件也要收进它的素材库。
    """

    match = exposed_tool(db, name, user.id)
    if match is None:
        # 连接被停用/撤权/凭据被清空、或者这个工具被取消暴露之后,模型手里还攥着上一轮的
        # 工具表。说清楚是哪一类问题,而不是一句"找不到"。
        raise HTTPException(status_code=404, detail=tr("routeErr_pluginToolUnavailable", name=name))
    try:
        # 认不得的入参名不悄悄丢掉 —— 丢了它就带着缺省值跑了另一件事。开不开卡都先过这一道。
        unknown_inputs(match, dict(body.arguments))
    except PluginLookupError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    workspace_id = workspace_id or _session_workspace(db, token)
    if needs_card(match["effects"]):
        if not workspace_id:
            raise HTTPException(status_code=422, detail=tr("routeErr_pluginToolNeedsWorkspace", name=name))
        # 开卡的闸、自动放行、推送都在 propose 里 —— 和 POST /api/confirmations、内置工具同一份。
        try:
            session_id = session_for_token(db, token)
            confirmation = propose(
                db, user, workspace_id=workspace_id, tool=name, payload={"arguments": dict(body.arguments)},
                requested_by=body.requested_by or "external-agent", session_id=session_id,
                tool_call_id=body.tool_call_id or None,
                require_live_turn=bool(session_id),
            )
        except ConfirmationError as exc:
            # 参数不对(缺必填、类型错)开卡时就拒:模型据这句话改了重发,而不是等人批准了才炸。
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"result": confirmation_reply({
            "id": confirmation.id,
            "status": confirmation.status,
            "permission": confirmation.permission,
            "summary": confirmation.summary,
        })}
    try:
        # 和插件页「试一下」同一个用例、同一道闸:带着工作区跑就要它的 edit。此前这里只查「是不是成员」——
        # 只读成员经 MCP 直连带上工作区 id,就能往里写素材(effects: none 的工具不开卡,「收进素材库」正是 none)。
        invocation = invoke_tool(
            db, user, match["instance_id"], match["name"], body.arguments, workspace_id=workspace_id or None
        )
    except PluginDomainError as exc:
        return {"error": str(exc)[:500]}
    if invocation.status != "succeeded":
        return {"error": (invocation.error or tr("routeErr_pluginCallFailed"))[:500]}
    return {"result": invocation.output}


@router.get("/agent/capabilities", response_model=list[CapabilityCard])
def list_agent_capabilities(
    db: DbSession,
    user: CurrentUser,
    token: PresentedToken,
    query: str = "",
    connection: str = "",
    limit: int = 200,
) -> list[CapabilityCard]:
    """轻量能力目录:本轮工具表之外的工具也能按关键词搜到。完整 schema 走下面那条按名取。

    不带 query / connection 时返回**全量轻卡**(管理面板、水位与「还有多少可搜」用);搜索才受 limit 限制。
    """
    session = session_of_token(db, token)
    if not query.strip() and not connection.strip() and limit >= 100:
        return capability_cards(db, user.id, session)
    return search_capabilities(db, user.id, session, query, limit=limit, connection=connection)


@router.get("/agent/capabilities/{name}/inputs")
def get_agent_capability_inputs(
    name: str,
    db: DbSession,
    user: CurrentUser,
    token: PresentedToken,
    input: str = "",
    query: str = "",
) -> dict[str, Any]:
    """插件工具的完整说明、全部入参、或某一格下拉的可选值。"""
    return capability_inputs(db, user, session_of_token(db, token), name, input_name=input, query=query)


@router.get("/agent/capabilities/{name}", response_model=ToolSpec)
def get_agent_capability(name: str, db: DbSession, user: CurrentUser, token: PresentedToken) -> ToolSpec:
    """按精确名字取完整定义 —— 目录只给一句话,模型决定用它时才付 schema 的上下文成本。"""
    spec = capability_spec(db, user, session_of_token(db, token), name)
    if spec is None:
        raise HTTPException(status_code=404, detail=_missing_tool_message(name))
    return spec


@router.post("/agent/tools/{name}")
def invoke_agent_tool(
    name: str,
    body: ToolInvocation,
    db: Tx,
    user: CurrentUser,
    token: PresentedToken,
    app: CallingApp,
    workspace_id: str = "",
) -> dict[str, Any]:
    """Run one registered tool as the calling user.

    The runtime does not need to know how a tool is implemented — that knowledge living in two
    places is what caused the drift this module exists to end.

    外部应用只能调对外清单里的(见 tools/exposure.ensure_exposed);只给 Mosael 自己智能体的回 403,说清楚改走 `agent:run`。
    """
    if app is not None:
        ensure_exposed(app, name)
    if workspace_id:
        ensure_workspace_member(db, user, workspace_id)
    if name.startswith(PLUGIN_TOOL_PREFIX):
        return _invoke_plugin_tool(db, name, body, user, token, workspace_id)
    #: 只认登记过的工具(domain/agent/tools/catalog),不认哪个模块里随便一个公开的可调用对象。
    definition = catalog.get(name)
    if definition is None:
        raise HTTPException(status_code=404, detail=_missing_tool_message(name))
    fn = definition.function

    # 这次调用属于哪次对话:从**令牌**取,不从参数取。turn 令牌铸造时就带着它
    # (core/security.mint_service_session),而参数是调用方自己填的 —— 填上别人的会话 id 就能把
    # 计划写进别人的对话。
    auth = find_session(db, token)
    arguments, dropped = _fit_arguments(fn, body.arguments)
    if dropped:
        # 丢了什么要留痕:静默容错在排查时会变成"参数明明传了却没生效"。
        logger.info("tool %s: dropped unsupported arguments %s", name, dropped)
    # 工具体在本进程里直接调领域用例,以**这个人**的身份(见 app/agent_tools/registry.use_case):不再经 HTTP 回连,
    # 也就不再需要为每次调用铸一份短期令牌。
    agent_session_id = (auth.agent_session_id if auth is not None else None) or None
    with calling_as(
        user_id=user.id, requested_by=body.requested_by, session_id=agent_session_id or "", tool_call_id=body.tool_call_id
    ):
        # **直接工具也会建后台任务**(transcribe_asset、import_media_from_url……),它们不经过确认卡。
        # 卡那条路已经在执行体外面压了回执(confirmations._execute);这条路此前只设了 calling_as,
        # 于是任务干完了智能体不知道,也不能按对话归属(「本对话的后台任务」里看不到)。
        # 与 calling_as 同一处、同一段上下文:create_job 建几个,几个都带同一份回执;
        # 读类工具一个任务都不建,也就不会凭空多出回执。
        receipt = None
        if agent_session_id:

            receipt = set_receipt(receipt_to_session(agent_session_id))
        try:
            try:
                result = fn(**arguments)
            except TypeError as exc:  # 缺必填参数(含把参数名拼错的情况)—— 是模型的输入问题,不是服务端故障
                accepted = ", ".join(_accepted_names(fn)) or tr("routeErr_toolArgsNone")
                raise HTTPException(status_code=422, detail=tr("routeErr_toolBadArgs", detail=str(exc), accepted=accepted)) from exc
            except Exception as exc:  # noqa: BLE001 — a failing tool is a result, not a 500
                logger.warning("tool %s failed: %s", name, exc)
                return {"error": str(exc)[:500]}
        finally:
            if receipt is not None:
                reset_receipt(receipt)
    payload = _as_payload(result)
    _enforce_effect(definition, payload)
    if dropped:
        # 给模型的这一趟结果里也写一句:只写日志,模型会以为参数生效了。
        payload["warning"] = f"Ignored unsupported arguments: {', '.join(dropped)}"
    return payload


def _enforce_effect(definition: Any, payload: dict[str, Any]) -> None:
    """`effect="confirms"` 的工具必须真的立起一张待批的卡。

    此前这条只是工具函数体里的约定:声明了 confirms、却忘了调 `open_card` 的工具会直接执行完,
    而路由完全不看 `effect`。现在契约在**执行边界**上校验。

    **这是兜底,不是第一道闸**:它跑在工具返回之后,一个忘了开卡的工具到这里时副作用已经发生。
    真正拦得住那条的是 `tests/test_tool_consequences_are_declared.py` —— 它按调用图检查每个
    confirms 工具走得到 `open_card`,在部署之前就红,而不是等某次调用先做完再 500。
    """
    if definition.effect != "confirms":
        return
    body = payload.get("result")
    if hasattr(body, "model_dump"):
        body = body.model_dump()
    if not isinstance(body, dict) or body.get("status") != "pending" or not str(body.get("confirmation_id") or ""):
        raise HTTPException(
            status_code=500,
            detail=tr("routeErr_toolNoPendingCard", name=definition.name),
        )


def _as_payload(result: Any) -> dict[str, Any]:
    """工具的返回值 → 这条 HTTP 通道的形状。

    多数工具返回普通数据,原样放进 `result`。**会给模型看图的工具**返回 MCP 标准内容块
    (文字 + 图片,见 app/agent_tools/registry.with_images):文字解析回数据进 `result`,图片单独放进
    `images`,由 sidecar 交给模型当视觉输入。只有这一种形状,不按工具名特判。
    """
    if not (isinstance(result, list) and result and all(isinstance(b, (TextContent, ImageContent)) for b in result)):
        return {"result": result}
    text = "\n".join(block.text for block in result if isinstance(block, TextContent))
    try:
        value: Any = json.loads(text)
    except ValueError:
        value = text
    images = [{"mime_type": b.mime_type, "data": b.data} for b in result if isinstance(b, ImageContent)]
    return {"result": value, "images": images}
