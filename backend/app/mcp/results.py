"""我们这一侧的结果 → MCP 的 `CallToolResult`。

工具通道的形状是 `{"result": …, "images": […]}` 或 `{"error": …}`(app/agent_tools/invocation)。翻成 MCP:
- 数据进一段文字(JSON),同时放进 `structured_content` —— 宿主的模型读文字,脚本读结构;
- 图片成 `ImageContent`,模型当视觉输入看;
- `error` 是 `is_error=True` 的结果,不是协议错误:模型据这句话改了再来(MCP 对工具失败的约定就是这样)。
"""

from __future__ import annotations

import json
from typing import Any

import mcp_types as types
from pydantic_core import to_jsonable_python


def from_payload(payload: dict[str, Any]) -> types.CallToolResult:
    if "error" in payload:
        return failure(str(payload["error"]))
    value = to_jsonable_python(payload.get("result"), fallback=str)
    content: list[types.TextContent | types.ImageContent] = [_text(value)]
    content += [types.ImageContent(data=image["data"], mime_type=image["mime_type"]) for image in payload.get("images") or []]
    structured = {"result": value}
    if payload.get("warning"):
        structured["warning"] = payload["warning"]
        content.append(types.TextContent(text=str(payload["warning"])))
    return types.CallToolResult(content=content, structured_content=structured)


def data(value: dict[str, Any]) -> types.CallToolResult:
    """一份数据(卡的结局、智能体这一轮的结论)原样交回。"""
    plain = to_jsonable_python(value, fallback=str)
    return types.CallToolResult(content=[_text(plain)], structured_content=plain)


def failure(message: str) -> types.CallToolResult:
    return types.CallToolResult(content=[types.TextContent(text=message)], is_error=True)


def _text(value: Any) -> types.TextContent:
    return types.TextContent(text=value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
