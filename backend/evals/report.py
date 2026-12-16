"""一趟评测的报告:一张表(每条用例过没过、用时、token、费用)+ 没过的那几条逐项写原因。

Markdown 给人看(发版前贴进发布记录、和上一次比);同名的 `.json` 给程序读(比两次之间哪条变了)。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime

from evals.runner import CaseResult
from evals.scoring import excerpt


@dataclass
class RunReport:
    #: 「连接名:模型」,和命令行上 `--model` 给的一样。
    model: str
    commit: str
    started_at: datetime
    results: list[CaseResult]
    #: 连接的鉴权方式；OAuth 订阅计划的目录价只是参考价，不是逐 token 扣费。
    auth_type: str = "api_key"

    @property
    def passed(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def subscription(self) -> bool:
        return self.auth_type == "oauth"


def render_markdown(report: RunReport) -> str:
    total = len(report.results)
    lines = [
        f"# 智能体评测 · {report.model}",
        "",
        f"- 代码:`{report.commit}`",
        f"- 开始:{report.started_at:%Y-%m-%d %H:%M}",
        f"- 通过:**{report.passed} / {total}**" + (f"({report.passed / total:.0%})" if total else ""),
        (
            f"- 费用:订阅计划 · 目录参考价 {_money(_sum_cost(report.results))}（非实际扣费）"
            if report.subscription
            else f"- 花费:{_money(_sum_cost(report.results))}"
        ),
        "",
        f"| 用例 | 结果 | 用时 | 轮次 | 工具 | 失败 | 拒绝 | 确认卡 | 输入 / 输出 token | "
        f"{'参考价' if report.subscription else '费用'} |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for result in report.results:
        transcript = result.transcript
        tokens = f"{transcript.input_tokens:,} / {transcript.output_tokens:,}" if transcript else "—"
        cost = _money(transcript.cost, transcript.unpriced_calls) if transcript else "—"
        turns = str(transcript.turns) if transcript else "—"
        tools = str(len(transcript.tool_calls)) if transcript else "—"
        errors = str(transcript.tool_errors) if transcript else "—"
        rejections = str(transcript.tool_rejections) if transcript else "—"
        cards = str(len(transcript.cards)) if transcript else "—"
        verdict = "✅" if result.passed else "❌"
        lines.append(
            f"| `{result.case.id}` {result.case.title} | {verdict} | {result.wall_seconds:.0f}s | {turns} | "
            f"{tools} | {errors} | {rejections} | {cards} | {tokens} | {cost} |"
        )
    failed = [result for result in report.results if not result.passed]
    if failed:
        lines += ["", "## 没过的"]
        for result in failed:
            lines += ["", f"### `{result.case.id}` {result.case.title}", ""]
            if result.error:
                lines.append(f"- **没跑完**:{result.error}")
            lines += [f"- ❌ {check.name}:{check.detail}" for check in result.checks if not check.passed]
            if result.transcript is not None and result.transcript.last_message:
                lines.append(f"- 它最后说的:{excerpt(result.transcript.last_message)}")
    return "\n".join(lines) + "\n"


def render_json(report: RunReport) -> str:
    return json.dumps({
        "model": report.model,
        "commit": report.commit,
        "started_at": report.started_at.isoformat(),
        "passed": report.passed,
        "total": len(report.results),
        "auth_type": report.auth_type,
        "cost_basis": "subscription_reference" if report.subscription else "usage_estimate",
        "cases": [
            {
                "id": result.case.id,
                "passed": result.passed,
                "error": result.error,
                "wall_seconds": round(result.wall_seconds, 1),
                "turns": result.transcript.turns if result.transcript else None,
                "input_tokens": result.transcript.input_tokens if result.transcript else None,
                "output_tokens": result.transcript.output_tokens if result.transcript else None,
                "cost": result.transcript.cost if result.transcript else None,
                "tool_calls": len(result.transcript.tool_calls) if result.transcript else None,
                "tool_errors": result.transcript.tool_errors if result.transcript else None,
                "tool_rejections": result.transcript.tool_rejections if result.transcript else None,
                "tool_steps": [
                    {"name": call.name, "status": call.status, "card_status": call.card_status}
                    for call in result.transcript.tool_calls
                ] if result.transcript else [],
                "cards": [{"tool": card.tool, "status": card.status} for card in result.transcript.cards] if result.transcript else [],
                "tools": [call.name for call in result.transcript.tool_calls] if result.transcript else [],
                "last_message": result.transcript.last_message if result.transcript else None,
                "checks": [{"name": check.name, "passed": check.passed, "detail": check.detail} for check in result.checks],
            }
            for result in report.results
        ],
    }, ensure_ascii=False, indent=2)


def _sum_cost(results: list[CaseResult]) -> dict[str, float]:
    total: dict[str, float] = {}
    for result in results:
        for currency, amount in (result.transcript.cost if result.transcript else {}).items():
            total[currency] = total.get(currency, 0.0) + amount
    return total


def _money(cost: dict[str, float], unpriced: int = 0) -> str:
    parts = [f"{amount:.4f} {currency}".strip() for currency, amount in sorted(cost.items())]
    if unpriced:
        parts.append(f"另有 {unpriced} 笔没报价")
    return ";".join(parts) if parts else "—"
