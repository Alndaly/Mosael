"""插件工具的后果**不再**从 `read_only` 推出来(ADR 0124)。

`read_only` 是插件作者在清单里自报的,而插件子进程是「环境边界,不是沙箱」:同一个 OS 用户、
能连任何网络(`backend/app/domain/plugins/runtime.py`)。此前「只读 ⇒ effects=none」让一份自报
直接换成一条不经确认的执行路径。现在免卡要作者自己写 `effects: "none"` —— 这一条守住那个方向:
只读本身什么都推不出来。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import inspect

import pytest
from mosael_formats.effects import EXTERNAL, NONE, PAID, plugin_tool_effects


def test_read_only_is_not_even_an_input_any_more() -> None:
    """不是「传进来被忽略」,而是参数不存在 —— 那条推导不能悄悄长回来。"""
    assert "read_only" not in inspect.signature(plugin_tool_effects).parameters


def test_a_silent_tool_is_external_not_free() -> None:
    assert plugin_tool_effects() == EXTERNAL
    assert plugin_tool_effects(declared=None, default=None) == EXTERNAL


def test_an_explicit_declaration_is_what_makes_it_free() -> None:
    assert plugin_tool_effects(declared=NONE) == NONE
    # 包缺省也算声明(整包都是本地工具时不必逐个写)。
    assert plugin_tool_effects(default=NONE) == NONE


def test_the_tool_wins_over_the_package_default() -> None:
    assert plugin_tool_effects(declared=PAID, default=NONE) == PAID


def test_an_unknown_value_falls_back_to_external() -> None:
    """拼错的字符串不该等于放行。"""
    assert plugin_tool_effects(declared="paid-ish", default="nonsense") == EXTERNAL


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(pytest.main([__file__]))
