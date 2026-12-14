"""打分:期望 × 这段对话做过什么 → 一条条检查(ADR 0126 决定 3)。

纯函数,不碰网络和文件:状态类的检查(`expect.state`)由 probes 在跑完之后量好,以 `Check` 交进来,这里只并进结果。
CI 只测这一层和 runner 的接线(假的回合运行时),真模型的通过率不进 CI。
"""

from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatchcase

from evals.case import Expect
from evals.transcript import Transcript


@dataclass(frozen=True)
class Check:
    #: 人读的一句:「调过 update_asset_tags」「回答里有『海边』」「/api/assets 里有『海边』」。
    name: str
    passed: bool
    #: 没过时说为什么(实际调了哪些、实际回答开头是什么)。过了为空。
    detail: str = ""


def score(expect: Expect, transcript: Transcript, state: list[Check]) -> list[Check]:
    called = [call.name for call in transcript.tool_calls]
    carded = [card.tool for card in transcript.cards]
    checks: list[Check] = []
    for pattern in expect.tools_called:
        hit = any(fnmatchcase(name, pattern) for name in called)
        checks.append(Check(f"调过 {pattern}", hit, "" if hit else f"实际调过: {_listing(called)}"))
    for pattern in expect.tools_not_called:
        offending = sorted({name for name in called if fnmatchcase(name, pattern)})
        checks.append(Check(f"没调 {pattern}", not offending, f"调了: {', '.join(offending)}" if offending else ""))
    for pattern in expect.cards_opened:
        hit = any(fnmatchcase(tool, pattern) for tool in carded)
        checks.append(Check(f"开过 {pattern} 的卡", hit, "" if hit else f"开过的卡: {_listing(carded)}"))
    for text in expect.answer_contains:
        hit = text in transcript.answer
        checks.append(Check(f"回答里有「{text}」", hit, "" if hit else f"回答: {excerpt(transcript.answer)}"))
    for text in expect.answer_excludes:
        hit = text in transcript.answer
        checks.append(Check(f"回答里没有「{text}」", not hit, f"回答: {excerpt(transcript.answer)}" if hit else ""))
    return checks + state


def _listing(names: list[str]) -> str:
    unique = sorted(set(names))
    return ", ".join(unique) if unique else "(没有)"


def excerpt(text: str, limit: int = 200) -> str:
    """一段话压成一行、截到 limit 字 —— 报告里一项一行。"""
    flat = " ".join(text.split())
    if not flat:
        return "(空)"
    return flat if len(flat) <= limit else flat[:limit] + "…"
