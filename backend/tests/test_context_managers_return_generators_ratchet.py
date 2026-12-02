"""上下文管理器的返回注解棘轮:`@contextmanager` / `@asynccontextmanager` 装饰的函数写 `-> Generator[X]` /
`-> AsyncGenerator[X]`,不写 `Iterator` / `AsyncIterator`。

后者是旧写法:typeshed 已把 `@asynccontextmanager` 配 `AsyncIterator` 的重载标成弃用(Pylance 划线提示),
`@contextmanager` 同理 —— 被装饰的函数本来就是生成器,`Generator` 才说对了它是什么(3.13 起类型参数有缺省,
不用再写 `Generator[X, None, None]`)。维护者指出过一次;2026-12-02 全仓清零,这里不许回来。

扫后端和 Cloud 两个包(同一套 Python 版本、同一份约定)。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = [REPO / "backend" / "app", REPO / "backend" / "tests", REPO / "backend" / "scripts",
         REPO / "cloud" / "src", REPO / "cloud" / "tests"]
_DECORATORS = {"contextmanager", "asynccontextmanager"}
_OLD = {"Iterator": "Generator", "AsyncIterator": "AsyncGenerator"}


def _name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Subscript):
        node = node.value
    if isinstance(node, ast.Attribute):
        return node.attr
    return node.id if isinstance(node, ast.Name) else None


def _offenders() -> list[str]:
    found: list[str] = []
    for root in ROOTS:
        for path in sorted(root.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or node.returns is None:
                    continue
                if not any(_name(decorator) in _DECORATORS for decorator in node.decorator_list):
                    continue
                old = _name(node.returns)
                if old in _OLD:
                    found.append(f"{path.relative_to(REPO)}:{node.lineno} {node.name} -> {old}[…](改成 {_OLD[old]}[…])")
    return found


def test_context_managers_are_annotated_as_generators() -> None:
    assert _offenders() == []
