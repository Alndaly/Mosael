"""以一个人的身份跑一次登记过的内置工具 —— HTTP 通道(`/api/agent/tools/{name}`)和 MCP 服务端(app/mcp)共用这一份。

此前这段长在路由里:参数怎么收敛、身份怎么设、后台任务的回执怎么压、结果翻成什么形状、`confirms` 的契约在哪校验。
MCP 服务端要的是一模一样的东西;抄一份,两边就会在某一天各自少一样(ADR 0125 决定 4:「不各抄一份」)。

这里不管**谁能调哪个工具**:那是入口的事(对外清单见 domain/agent/tools/exposure,工作区闸在领域用例里)。
插件工具也不在这里,它们走 domain/plugins 那条唯一的插件执行路径。
"""

from __future__ import annotations

import inspect
import json
import logging
from dataclasses import dataclass
from typing import Any

from app.agent_tools.registry import ImageContent, TextContent, calling_as, parameter_external_name
from app.core.i18n import LocalizedError, tr
from app.domain.agent.receipts import receipt_to_session
from app.domain.agent.tools.catalog import ToolDefinition
from app.domain.jobs import reset_receipt, set_receipt

logger = logging.getLogger(__name__)


class ToolArgumentsError(LocalizedError, ValueError):
    """参数说不通(缺必填、把参数名拼错)—— 是模型的输入问题,不是服务端故障。话里列出这个工具接受哪些参数。"""

    status = 422


class ToolContractBroken(LocalizedError, RuntimeError):
    """工具声明了 `effect="confirms"`,却没有立起一张待批的卡。这是实现错了,不是调用方的错(见 `_enforce_effect`)。"""

    status = 500


@dataclass(frozen=True)
class Caller:
    """这次调用是谁、从哪来。`requested_by` 写在开出来的确认卡上(「pi-agent」「Claude Code」);
    `agent_session_id` 只认凭据说的(回合令牌铸的时候就记着是哪段对话),从不取自参数。"""

    user_id: str
    requested_by: str = ""
    agent_session_id: str = ""
    tool_call_id: str = ""


def invoke(definition: ToolDefinition, arguments: dict[str, Any], caller: Caller) -> dict[str, Any]:
    """跑一次,返回 `{"result": …}`(会给模型看图的工具多一个 `images`;工具自己失败是 `{"error": …}`)。

    工具失败是一个**结果**,不是异常:模型据这句话改了再来。只有两种情况往上抛 ——
    参数说不通(`ToolArgumentsError`)和工具违反了自己的声明(`ToolContractBroken`)。
    """
    fn = definition.function
    fitted, dropped = _fit_arguments(fn, arguments)
    if dropped:
        # 丢了什么要留痕:静默容错在排查时会变成"参数明明传了却没生效"。
        logger.info("tool %s: dropped unsupported arguments %s", definition.name, dropped)
    # 工具体在本进程里直接调领域用例,以**这个人**的身份(见 app/agent_tools/registry.use_case)。
    with calling_as(
        user_id=caller.user_id,
        requested_by=caller.requested_by,
        session_id=caller.agent_session_id,
        tool_call_id=caller.tool_call_id,
    ):
        # **直接工具也会建后台任务**(transcribe_asset、import_media_from_url……),它们不经过确认卡。
        # 卡那条路已经在执行体外面压了回执(confirmations._execute);这里与 calling_as 同一段上下文:
        # create_job 建几个,几个都带同一份回执;读类工具一个任务都不建,也就不会凭空多出回执。
        receipt = set_receipt(receipt_to_session(caller.agent_session_id)) if caller.agent_session_id else None
        try:
            try:
                result = fn(**fitted)
            except TypeError as exc:
                accepted = ", ".join(_accepted_names(fn)) or tr("toolErr_argsNone")
                raise ToolArgumentsError("toolErr_badArgs", detail=str(exc), accepted=accepted) from exc
            except Exception as exc:  # noqa: BLE001 — a failing tool is a result, not a 500
                logger.warning("tool %s failed: %s", definition.name, exc)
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


def opened_card_id(payload: dict[str, Any]) -> str:
    """`confirms` 工具这一次开出来的卡(`_enforce_effect` 已经保证有);别的工具是空串。"""
    body = payload.get("result")
    if hasattr(body, "model_dump"):
        body = body.model_dump()
    if isinstance(body, dict) and body.get("status") == "pending":
        return str(body.get("confirmation_id") or "")
    return ""


def _accepted_names(fn: Any) -> list[str]:
    try:
        signature = inspect.signature(fn, eval_str=True)
    except (TypeError, ValueError):
        return []
    return [
        parameter_external_name(param)
        for param in signature.parameters.values()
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
        signature = inspect.signature(fn, eval_str=True)
    except (TypeError, ValueError):  # 拿不到签名就原样放行,交给下面的 TypeError 兜底
        return dict(arguments), []
    accepts_kwargs = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())
    if accepts_kwargs:
        return dict(arguments), []
    by_external = {
        parameter_external_name(param): param.name
        for param in signature.parameters.values()
        if param.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    }
    fitted = {by_external[key]: value for key, value in arguments.items() if key in by_external}
    dropped = [key for key in arguments if key not in by_external]
    return fitted, dropped


def _enforce_effect(definition: ToolDefinition, payload: dict[str, Any]) -> None:
    """`effect="confirms"` 的工具必须真的立起一张待批的卡。

    此前这条只是工具函数体里的约定:声明了 confirms、却忘了调 `open_card` 的工具会直接执行完,
    而通道完全不看 `effect`。现在契约在**执行边界**上校验。

    **这是兜底,不是第一道闸**:它跑在工具返回之后,一个忘了开卡的工具到这里时副作用已经发生。
    真正拦得住那条的是 `tests/test_tool_consequences_are_declared.py` —— 它按调用图检查每个
    confirms 工具走得到 `open_card`,在部署之前就红,而不是等某次调用先做完再 500。
    """
    if definition.effect == "confirms" and not opened_card_id(payload):
        raise ToolContractBroken("toolErr_noPendingCard", name=definition.name)


def _as_payload(result: Any) -> dict[str, Any]:
    """工具的返回值 → 通道上的形状。

    多数工具返回普通数据,原样放进 `result`。**会给模型看图的工具**返回 MCP 标准内容块
    (文字 + 图片,见 app/agent_tools/registry.with_images):文字解析回数据进 `result`,图片单独放进
    `images`,由调用方交给模型当视觉输入。只有这一种形状,不按工具名特判。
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
