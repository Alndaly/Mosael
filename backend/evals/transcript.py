"""一段对话的导出(`?format=jsonl`,ADR 0126 决定 3)→ 打分要看的那几样。

评测不另外记一份过程:导出就是「这段对话做过什么」的正本(时间线、卡、用量、账),打分照它读。
导出的形状变了,这里跟着改 —— 那正好是导出的读者之一该先知道的事。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    name: str
    status: str
    #: 这一步开过的卡的结局(`executed` / `rejected` / …);没开卡为 None。
    card_status: str | None = None


@dataclass(frozen=True)
class Card:
    tool: str
    status: str


@dataclass
class Transcript:
    tool_calls: list[ToolCall] = field(default_factory=list)
    cards: list[Card] = field(default_factory=list)
    #: 最后一条助手消息的正文 —— 「回答里必须有 / 不能有」看的就是它。
    answer: str = ""
    #: 最后一条助手消息的全文。没过的用例报告里摆它 —— 一轮没跑起来(授权过期、模型报错)时,
    #: 原因就写在这里,不用再去翻日志。
    last_message: str = ""
    #: 这段对话里模型答了几轮(每条助手消息算一轮)。
    turns: int = 0
    #: 工具步骤里真正执行失败/参数错误的条数(不含用户在有确认卡时点拒绝)。
    tool_errors: int = 0
    #: 用户明确拒绝确认卡导致的工具错误条数 —— 和工具本身出错分开记，否则拒绝路径会污染错误率。
    tool_rejections: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    #: 按币种加总的费用。供应商没报价的那几笔不在里面(`unpriced_calls` 记了几笔)。
    cost: dict[str, float] = field(default_factory=dict)
    unpriced_calls: int = 0
    #: 模型那边花的时间(每轮 `usage.duration_seconds` 加总),不含等人批卡。
    model_seconds: float = 0.0


def parse_transcript(jsonl: str) -> Transcript:
    out = Transcript()
    for line in jsonl.splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("type") == "confirmation":
            out.cards.append(Card(tool=str(record.get("tool") or ""), status=str(record.get("status") or "")))
        elif record.get("type") == "message":
            _read_message(out, record)
    return out


def _read_message(out: Transcript, message: dict[str, Any]) -> None:
    if message.get("role") != "assistant":
        return
    out.turns += 1
    steps = message.get("steps") or []
    for step in steps:
        _read_step(out, step)
    #: 回答 = 最后一个非正文步骤之后的那几段正文(和界面上「结果」的切法一样,见前端 splitTurn):
    #: 中途的「我先查一下素材」是旁白,不算回答。没有步骤的一轮,正文就在 content 里。
    trailing: list[str] = []
    for step in reversed(steps):
        if step.get("kind") == "thinking":
            continue
        if step.get("kind") != "text":
            break
        trailing.insert(0, str(step.get("text") or ""))
    out.answer = "\n\n".join(trailing) if steps else str(message.get("content") or "")
    out.last_message = str(message.get("content") or "")
    usage = message.get("usage") or {}
    tokens = usage.get("tokens") or {}
    out.input_tokens += int(tokens.get("input_tokens") or 0)
    out.output_tokens += int(tokens.get("output_tokens") or 0)
    out.model_seconds += float(usage.get("duration_seconds") or 0)
    for bill in message.get("billing") or []:
        if "cost" in bill:
            currency = str(bill.get("currency") or "")
            out.cost[currency] = out.cost.get(currency, 0.0) + float(bill["cost"])
        else:
            out.unpriced_calls += 1


def _read_step(out: Transcript, step: dict[str, Any]) -> None:
    if step.get("kind") == "tool":
        card = step.get("confirmation") or {}
        name = str(step.get("name") or "")
        status = str(step.get("status") or "")
        card_status = str(card.get("status") or "") if card else None
        out.tool_calls.append(ToolCall(name=name, status=status, card_status=card_status))
        if status == "error":
            if card_status == "rejected":
                out.tool_rejections += 1
            else:
                out.tool_errors += 1
        if card:
            out.cards.append(Card(tool=name, status=card_status or ""))
        #: 子智能体替它做的那几步也算这段对话调过的工具。
        for child in step.get("steps") or []:
            _read_step(out, child)
