"""界面格式的节点上,控件的值存在哪儿 —— 读和写都只走这里。

ComfyUI 的工作流文件里,一个节点的控件值有三种存法:

- **按位置**:`widgets_values` 是一张表,按控件的先后排(「生成后怎样」那一格也占一个位置);
- **按位置 + 按名字**:新版前端保存时两份一起写,多出来的 `widgets_values_named` 是 `{控件名: 值}`;
- **`widgets_values` 自己就是按名字的对象**:VHS 那类扩展自己改成这样。

页面载入时认哪一份(真机实测,ComfyUI 前端 1.59.6,2026-12-15;普通节点、子图节点、PrimitiveNode、Set / Note 一致):

1. `widgets_values` 是对象 → 认它(扩展自己载入的,盖过按名字那份);
2. 有 `widgets_values_named` → **只认它**,缺了哪一格就用那一格的缺省值,不回头去按位置找;
3. 都不是 → 按位置。

所以**读**照这个先后,跑的才是页面上看到的那些值;**写**要把在场的每一份都改到 —— 只改按位置的那份,新版页面上看到的
还是旧值(内置范例、换过模型文件的官方模板都这样错过)。只有按位置那一份的文件不给它补第二份:页面照样认得。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

_POSITIONAL = "widgets_values"
_NAMED = "widgets_values_named"


def by_name(node: dict[str, Any]) -> dict[str, Any] | None:
    """按名字存的那一份(页面认的就是它);这个节点只按位置存时是 None。"""
    stored = node.get(_POSITIONAL)
    if isinstance(stored, dict):
        return stored
    named = node.get(_NAMED)
    return named if isinstance(named, dict) else None


def by_position(node: dict[str, Any]) -> list[Any]:
    """按位置存的那一份;没有时是空表。**先问 by_name**:两份都在时页面不看这一份。"""
    stored = node.get(_POSITIONAL)
    return stored if isinstance(stored, list) else []


def in_order(node: dict[str, Any]) -> list[Any]:
    """这个节点存着的值,按控件的先后 —— 不需要知道控件叫什么时用(注释的正文、SetNode 的名字、用到哪些文件)。"""
    named = by_name(node)
    return list(by_position(node) if named is None else named.values())


def read(node: dict[str, Any], name: str, position: int) -> tuple[bool, Any]:
    """`name` 这一格(按位置排在 `position`)存着的值:(存着没有, 值)。"""
    named = by_name(node)
    if named is not None:
        return name in named, named.get(name)
    stored = by_position(node)
    return (True, stored[position]) if 0 <= position < len(stored) else (False, None)


def write(node: dict[str, Any], name: str, position: int, value: Any) -> None:
    """把 `name` 这一格改成 `value`,在场的每一份都改到。"""
    for named in _named_copies(node):
        named[name] = value
    if isinstance(node.get(_POSITIONAL), dict):
        return
    values = list(by_position(node))
    values += [None] * (position + 1 - len(values))
    values[position] = value
    node[_POSITIONAL] = values


def insert(node: dict[str, Any], name: str, position: int, value: Any) -> None:
    """在 `position` 插进新的一格 `name`(后面的往后挪)。"""
    for named in _named_copies(node):
        named[name] = value
    if isinstance(node.get(_POSITIONAL), dict):
        return
    values = list(by_position(node))
    values += [None] * (position - len(values))
    values.insert(position, value)
    node[_POSITIONAL] = values


def remove(node: dict[str, Any], name: str, position: int) -> None:
    """去掉 `name` 这一格(后面的往前挪)。"""
    for named in _named_copies(node):
        named.pop(name, None)
    stored = by_position(node)
    if 0 <= position < len(stored):
        stored.pop(position)


def replace(node: dict[str, Any], matches: Callable[[Any], bool], new: Any) -> int:
    """把值对得上 `matches` 的格子都换成 `new`。回这个节点上换了几格(同一格存了两份只算一次)。"""
    counts = [0]
    for named in _named_copies(node):
        keys = [key for key, value in named.items() if matches(value)]
        named.update(dict.fromkeys(keys, new))
        counts.append(len(keys))
    stored = by_position(node)
    positions = [index for index, value in enumerate(stored) if matches(value)]
    for index in positions:
        stored[index] = new
    counts.append(len(positions))
    return max(counts)


def _named_copies(node: dict[str, Any]) -> list[dict[str, Any]]:
    """在场的、按名字存的每一份(VHS 那类扩展的节点由新版前端存出来时有两份)。"""
    return [one for one in (node.get(_POSITIONAL), node.get(_NAMED)) if isinstance(one, dict)]


__all__ = ["by_name", "by_position", "in_order", "insert", "read", "remove", "replace", "write"]
