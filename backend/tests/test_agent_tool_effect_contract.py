"""`effect="confirms"` 是执行边界上的契约,不是函数体里的自觉。

路由此前完全不看 `effect`:声明了 confirms、却忘了开卡的工具会直接跑完。这里钉住执行前的
校验 —— 没返回待批卡就 500,绝不会静默产生副作用。
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes.agent_tools import _enforce_effect


def test_a_confirms_tool_must_return_a_pending_card() -> None:
    definition = SimpleNamespace(name="delete_everything", effect="confirms")
    _enforce_effect(definition, {"result": {"confirmation_id": "c-1", "status": "pending"}})
    for payload in ({"result": {"ok": True}}, {"result": None}, {"result": []}):
        with pytest.raises(HTTPException) as refused:
            _enforce_effect(definition, payload)
        assert refused.value.status_code == 500


def test_reads_and_writes_are_not_card_checked() -> None:
    """只有 confirms 承诺"只开卡";reads/writes 本来就不经过卡,不能拿同一条判据误伤。"""
    for effect in ("reads", "writes"):
        _enforce_effect(SimpleNamespace(name="x", effect=effect), {"result": {"ok": True}})
