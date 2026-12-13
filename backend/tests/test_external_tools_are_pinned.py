"""棘轮:**外部应用能直接调哪些工具,钉在一份快照里**(ADR 0125 决定 2)。

工具给谁(`audience`)大多由登记处按已有声明推出来(catalog.derived_audience)—— 推导会把新工具默认放出去
(确认卡照开)。这条测试把「对外清单」和每个工具的后果(读 / 免卡写在哪一档 / 开哪一档的卡)冻进
`tests/external_tools.json`:加一个对外工具、把一个工具改成只给内部、或者改了对外工具的档位,这里都会红,
于是那一处变化出现在 diff 里、由人审,不靠读代码猜。

确实要变时:先想清楚外部宿主拿到它意味着什么,再跑 `python -m tests.freeze_external_tools`(在 backend/ 里),
连同快照的 diff 一起提交。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import json
import pathlib

import app.agent_tools  # noqa: F401 — 登记工具,不然 catalog.definitions() 直接报「没人导入工具层」
from app.domain.agent.confirmable.registry import tool_spec
from app.domain.agent.tools.catalog import ToolDefinition
from app.domain.agent.tools.exposure import external_definitions

SNAPSHOT = pathlib.Path(__file__).parent / "external_tools.json"


def consequence(definition: ToolDefinition) -> str:
    """一个工具交到外部宿主手里会怎样:`reads`、`writes:<档>`(免卡)、`confirms:<档>`(开卡,档从卡上取)。"""
    if definition.effect == "writes":
        return f"writes:{definition.permission}"
    if definition.effect == "confirms":
        card = tool_spec(definition.name)
        return f"confirms:{card.permission if card else '?'}"
    return "reads"


def external_tools() -> dict[str, str]:
    return {one.name: consequence(one) for one in sorted(external_definitions(), key=lambda one: one.name)}


def test_对外清单和快照一致() -> None:
    recorded: dict[str, str] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    current = external_tools()
    added = sorted(set(current) - set(recorded))
    gone = sorted(set(recorded) - set(current))
    changed = sorted(name for name in set(current) & set(recorded) if current[name] != recorded[name])
    problems = [
        *(f"新对外: {name} ({current[name]})" for name in added),
        *(f"不再对外: {name}" for name in gone),
        *(f"档位变了: {name} {recorded[name]} → {current[name]}" for name in changed),
    ]
    assert not problems, (
        "外部应用能直接调的工具变了。想清楚外部宿主拿到它意味着什么,再跑 python -m tests.freeze_external_tools:\n  "
        + "\n  ".join(problems)
    )


def test_每个对外的确认卡工具都登记了卡() -> None:
    """快照里写着 `confirms:?` 就是登记处和卡登记表对不上 —— 冻进去等于把一个看不出后果的工具放出去。"""
    assert "?" not in "".join(external_tools().values())
