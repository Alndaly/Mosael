"""每个工具的后果都要有个说法 —— 而且这个说法要能被核对,不是注释。

此前工具面分成两半:65 个 `confirms` 有权限档(挂在确认卡上),120 个 `reads`/`writes` **一样都没有**。
`writes` 那 38 个既不开卡、也不在任何档上,于是 manual / auto / bypass、会话白名单、放行准则
这四条放行逻辑对它们一次都不执行 —— 而其中就有 `browser_evaluate`(在用户登录着的站上跑任意 JS)、
`host_move_file`(挪本机文件)、`notify_agent_session`(唤醒另一个会话开跑,花用户的钱)。

「writes 免卡」是有意的:每次点击弹一张卡等于让浏览器自动化不可用。但「免卡」不等于「没人同意过」:
浏览器动作由入口卡同意过一整段会话,宿主文件由用户配的可信目录圈住。所以这一条不要求它们开卡,
要求它们**把那件事写下来**(`catalog.GATES` 与 `tool:` 指向),而且指向必须存在。

第二条:确认卡工具的执行边界校验发生在工具**返回之后**(`app/agent_tools/invocation._enforce_effect`)——
一个忘了开卡的 `confirms` 工具会先产生副作用、再 500。运行时抓不住,静态能:这个文件按调用图检查
每个 `confirms` 工具确实走得到 `open_card`(直接调,或调同目录里一个最终会调它的辅助函数)。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import ast
import pathlib

import pytest

import app.agent_tools  # noqa: F401 — 登记工具,不然 catalog.definitions() 直接报「没人导入工具层」
from app.domain.agent.tools import catalog

TOOLS_DIR = pathlib.Path(app.agent_tools.__file__).parent


def _declared_tools() -> list[catalog.ToolDefinition]:
    return catalog.definitions()


def test_every_writes_tool_declares_its_tier_and_what_authorized_it() -> None:
    missing = [
        one.name
        for one in _declared_tools()
        if one.effect == "writes" and (one.permission is None or not one.authorized_by)
    ]
    assert missing == [], "writes tools without a permission tier / authorization: " + ", ".join(missing)


def test_reads_and_confirms_tools_do_not_carry_a_second_tier() -> None:
    """`confirms` 的档在卡上,`reads` 没有档 —— 两处都写就是两个真相。"""
    doubled = [
        one.name for one in _declared_tools() if one.effect != "writes" and (one.permission or one.authorized_by)
    ]
    assert doubled == [], "only a writes tool declares permission/authorized_by: " + ", ".join(doubled)


def test_every_named_authorizer_is_a_real_confirmation_tool() -> None:
    by_name = {one.name: one for one in _declared_tools()}
    broken: list[str] = []
    for one in _declared_tools():
        for source in one.authorized_by:
            if not source.startswith("tool:"):
                continue
            target = by_name.get(source[len("tool:"):])
            if target is None or target.effect != "confirms":
                broken.append(f"{one.name} -> {source}")
    assert broken == [], "authorized_by must name a confirms tool: " + ", ".join(broken)


def test_gates_are_the_closed_set() -> None:
    """`gate:` 不是自由文本:每个 id 都要在 catalog.GATES 里有一句人能读的定义。"""
    unknown = sorted(
        {source for one in _declared_tools() for source in one.authorized_by if source.startswith("gate:")}
        - set(catalog.GATES)
    )
    assert unknown == []


def test_paid_reads_are_not_handed_to_subagents() -> None:
    """只读但可能计费的工具,不能当「只读工具」交给子智能体:子智能体的中间过程用户不看,
    一次无人值守的回合替人花多少钱,没有人点头。花费声明在工具上(`cost`),不再靠名字猜。"""
    from app.domain.agent.tools import manifest

    specs = {one.name: one for one in manifest.builtin_specs(None, None, None)}
    paid = [one for one in _declared_tools() if one.effect == "reads" and one.cost != "none"]
    assert {one.name for one in paid} == {
        "analyze_asset", "translate_text", "translate_lines", "analyze_document_pages", "locate_subjects", "web_search",
    }
    handed_out = sorted(one.name for one in paid if specs[one.name].read_only)
    assert handed_out == [], "paid reads must not be read_only: " + ", ".join(handed_out)
    # 反方向:免费只读仍然交给子智能体(别把整类都关了)。
    assert specs["list_assets"].read_only is True


def _calls_by_function(path: pathlib.Path) -> dict[str, set[str]]:
    """这个模块里每个函数直接调了哪些函数名(只认裸名调用,够用:工具层内部全按名字调)。"""
    tree = ast.parse(path.read_text())
    out: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        called: set[str] = set()
        for inner in ast.walk(node):
            if isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name):
                called.add(inner.func.id)
        out[node.name] = called
    return out


def _reaches_open_card(called: set[str], graph: dict[str, set[str]], seen: frozenset[str] = frozenset()) -> bool:
    if "open_card" in called:
        return True
    for name in called - seen:
        downstream = graph.get(name)
        if downstream and _reaches_open_card(downstream, graph, seen | {name}):
            return True
    return False


def _confirms_tools() -> list[tuple[pathlib.Path, str]]:
    """(文件, 函数名):装饰器写着 `effect="confirms"` 的那些。"""
    found: list[tuple[pathlib.Path, str]] = []
    for path in sorted(TOOLS_DIR.glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for decorator in node.decorator_list:
                if not (isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Name)):
                    continue
                if decorator.func.id != "tool":
                    continue
                effect = next((kw.value for kw in decorator.keywords if kw.arg == "effect"), None)
                if isinstance(effect, ast.Constant) and effect.value == "confirms":
                    found.append((path, node.name))
    return found


def test_every_confirms_tool_actually_opens_a_card() -> None:
    """忘了开卡的 `confirms` 工具:运行时先做完、再被 `_enforce_effect` 判 500 —— 副作用已经发生了。

    这里在**部署之前**拦住它:函数体必须走得到 `open_card`(直接,或经同目录的辅助函数,
    如 `_skill_card`)。逐模块建调用图,所以「别的模块里有个同名函数」救不了它。
    """
    graphs = {path: _calls_by_function(path) for path in TOOLS_DIR.glob("*.py")}
    silent = [
        f"{path.name}:{name}"
        for path, name in _confirms_tools()
        if not _reaches_open_card(graphs[path].get(name, set()), graphs[path])
    ]
    assert silent == [], "confirms tools that never open a card: " + ", ".join(silent)


def test_the_scan_sees_the_tools_it_claims_to() -> None:
    """防止上一条变成同义反复:扫描必须真的找到全部 confirms 工具。"""
    declared = {one.name for one in _declared_tools() if one.effect == "confirms"}
    scanned = {name for _, name in _confirms_tools()}
    assert declared - scanned == set(), "confirmed tools the AST scan missed"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__]))
