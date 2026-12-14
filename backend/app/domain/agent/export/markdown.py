"""导出记录 → Markdown:给人读(ADR 0126 决定 3)。

和 JSONL 读同一串记录,只是写成一篇:每条消息一节,助手那节里思考、正文、工具调用按发生的顺序排;
思考、工具参数与结果收进 `<details>`(GitHub、大多数编辑器都会折叠),正文读起来不被打断。
文案按导出那个人的语言(`tr`)。
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

from app.core.i18n import tr
from app.domain.agent.export.records import Record

ROLE_KEYS = {
    "user": "agentExport_role_user",
    "assistant": "agentExport_role_assistant",
    "system": "agentExport_role_system",
    "job_receipt": "agentExport_role_jobReceipt",
}
TOOL_STATUS_KEYS = {"done": "agentExport_toolDone", "error": "agentExport_toolError"}
HOOK_STATUS_KEYS = {
    "ok": "agentExport_hook_ok",
    "blocked": "agentExport_hook_blocked",
    "failed": "agentExport_hook_failed",
    "timed_out": "agentExport_hook_timedOut",
    "started": "agentExport_hook_started",
    "running": "agentExport_hook_running",
}
HOOK_MOMENT_KEYS = {
    "turn_start": "agentExport_hook_turnStart",
    "before_tool": "agentExport_hook_beforeTool",
    "after_tool": "agentExport_hook_afterTool",
    "turn_end": "agentExport_hook_turnEnd",
}
CARD_STATUS_KEYS = {
    "pending": "agentExport_card_pending",
    "approved": "agentExport_card_approved",
    "executed": "agentExport_card_executed",
    "failed": "agentExport_card_failed",
    "rejected": "agentExport_card_rejected",
    "expired": "agentExport_card_expired",
}
DECISION_MODE_KEYS = {
    "manual": "agentExport_decided_manual",
    "session-allow": "agentExport_decided_sessionAllow",
    "auto": "agentExport_decided_auto",
    "bypass": "agentExport_decided_bypass",
    "no-card": "agentExport_decided_noCard",
    "grant": "agentExport_decided_grant",
    "host": "agentExport_decided_host",
}
THINKING_KEYS = {
    "off": "agentExport_thinking_off",
    "low": "agentExport_thinking_low",
    "medium": "agentExport_thinking_medium",
    "high": "agentExport_thinking_high",
}
PERMISSION_KEYS = {
    "manual": "agentExport_permission_manual",
    "auto": "agentExport_permission_auto",
    "bypass": "agentExport_permission_bypass",
    "plan": "agentExport_permission_plan",
}
OPERATION_KEYS = {
    "agent_turn": "agentExport_billing_turn",
    "agent_subagent": "agentExport_billing_subagent",
    "agent_compaction": "agentExport_billing_compaction",
}


def render_markdown(records: Iterable[Record]) -> str:
    blocks: list[str] = []
    for record in records:
        if record["type"] == "session":
            blocks.append(_session_block(record))
        elif record["type"] == "message":
            blocks.append(_message_block(record))
        elif record["type"] == "confirmation":
            blocks.append(f"> {_card_line(record)}")
    return "\n\n".join(block for block in blocks if block) + "\n"


def _session_block(session: Record) -> str:
    model = session["model"]["model"] or tr("agentExport_defaultModel")
    return "\n".join([
        f"# {session['title']}",
        "",
        f"- {tr('agentExport_exportedAt', at=_moment(session['exported_at']), version=session['app_version'])}",
        "- " + tr(
            "agentExport_settings",
            model=model,
            thinking=_label(THINKING_KEYS, session["thinking_level"]),
            permission=_label(PERMISSION_KEYS, session["permission_mode"]),
        ),
        "",
        "---",
    ])


def _message_block(message: Record) -> str:
    role = message["role"]
    lines = [f"## {_label(ROLE_KEYS, role)} · {_moment(message['created_at'])}", ""]
    steps = message.get("steps")
    if steps:
        for step in steps:
            lines.extend(_step_lines(step, depth=0))
            lines.append("")
    elif message["content"]:
        lines.extend([message["content"], ""])
    if message.get("stopped"):
        lines.extend([f"_{tr('agentExport_stopped')}_", ""])
    if message.get("compacted"):
        lines.extend([f"_{tr('agentExport_compacted')}_", ""])
    if message.get("error"):
        lines.extend([f"> {tr('agentExport_error', error=message['error'])}", ""])
    footer = _usage_line(message)
    if footer:
        lines.append(f"<sub>{footer}</sub>")
    return "\n".join(lines).rstrip()


def _step_lines(step: Record, *, depth: int) -> list[str]:
    if step["kind"] == "text":
        return [step["text"]]
    if step["kind"] == "thinking":
        title = tr("agentExport_thinking")
        if "duration_seconds" in step:
            title += f" · {step['duration_seconds']}s"
        return _details(title, _fenced(step["text"], ""))
    if step["kind"] == "hook":
        return _hook_lines(step)
    # 工具调用:一行说做了什么、结局如何,参数与结果折起来;子智能体的步骤缩进挂在下面。
    prefix = "↳ " * depth
    head = f"{prefix}**`{step['name']}`** · {_label(TOOL_STATUS_KEYS, step['status'])}"
    if "duration_seconds" in step:
        head += f" · {step['duration_seconds']}s"
    lines = [head]
    if step.get("confirmation"):
        lines.extend(["", f"> {_card_line(step['confirmation'])}"])
    lines.extend(["", *_details(tr("agentExport_args"), _fenced(_json(step.get("args")), "json"))])
    if step.get("result") is not None:
        lines.extend(["", *_details(tr("agentExport_result"), _result_text(step["result"]))])
    for child in step.get("steps", []):
        lines.append("")
        lines.extend(_step_lines(child, depth=depth + 1))
    return lines


def _hook_lines(step: Record) -> list[str]:
    """hook 的一次执行:一行说哪条、什么时刻(绑的哪个工具)、结局;它说的话折起来。"""
    moment = _label(HOOK_MOMENT_KEYS, step["moment"])
    if step.get("tool"):
        moment += f" `{step['tool']}`"
    head = f"**hook · {step['label']}** · {moment} · {_label(HOOK_STATUS_KEYS, step['status'])}"
    if "duration_seconds" in step:
        head += f" · {step['duration_seconds']}s"
    if not step.get("output"):
        return [head]
    return [head, "", *_details(tr("agentExport_hookOutput"), _fenced(step["output"], ""))]


def _result_text(result: Record) -> str:
    parts = [_fenced(result["text"], "")] if result.get("text") else []
    if result.get("images"):
        parts.append(tr("agentExport_resultImages", count=result["images"]))
    if result.get("truncated_from"):
        parts.append(tr("agentExport_resultTruncated", total=result["truncated_from"], kept=len(result["text"])))
    return "\n\n".join(parts) or tr("agentExport_resultEmpty")


def _card_line(card: Record) -> str:
    return tr(
        "agentExport_card",
        summary=card["summary"],
        status=_label(CARD_STATUS_KEYS, card["status"]),
        mode=_label(DECISION_MODE_KEYS, card["decision_mode"]),
    )


def _usage_line(message: Record) -> str:
    pieces: list[str] = []
    usage = message.get("usage") or {}
    if "duration_seconds" in usage:
        pieces.append(tr("agentExport_duration", seconds=usage["duration_seconds"]))
    tokens = usage.get("tokens") or {}
    if "input_tokens" in tokens or "output_tokens" in tokens:
        key = "agentExport_tokensEstimated" if usage.get("token_estimate") else "agentExport_tokens"
        pieces.append(tr(key, input=tokens.get("input_tokens", 0), output=tokens.get("output_tokens", 0)))
    if tokens.get("cache_read_tokens"):
        pieces.append(tr("agentExport_cacheRead", tokens=tokens["cache_read_tokens"]))
    for bill in message.get("billing", []):
        pieces.append(f"{bill['model'] or bill['provider']}({_label(OPERATION_KEYS, bill['operation'])})")
    return " · ".join(pieces)


def _details(summary: str, body: str) -> list[str]:
    return ["<details>", f"<summary>{summary}</summary>", "", body, "", "</details>"]


def _fenced(text: str, language: str) -> str:
    """代码块的围栏要比内容里最长的一串反引号还长,否则内容里一个 ``` 就把块截断了。"""
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}{language}\n{text}\n{fence}"


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def _label(keys: dict[str, str], value: str) -> str:
    """认得的值翻成人话,认不得的(新加的状态、插件的操作名)原样写 —— 宁可露出原词,也不写错。"""
    key = keys.get(value)
    return tr(key) if key else value


def _moment(iso: str | None) -> str:
    """`2026-12-14T10:03:27.123456+00:00` → `2026-12-14 10:03 UTC`。读的人要的是哪天几点,不是微秒;
    后端不知道读的人在哪个时区,所以写明是 UTC,不装作是本地时间。"""
    return f"{(iso or '')[:16].replace('T', ' ')} UTC" if iso else ""
