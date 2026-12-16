"""确认门控工具在 sidecar 这条路上的协议,必须写在它拿到的那份描述里。

sidecar 建完确认卡会**阻塞轮询**,用户批完才把最终结果交给模型(agent-sidecar/src/tools.ts)
—— 模型从头到尾看不到 confirmation_id。而工具描述里一旦留着「拿 confirmation_id 去
get_confirmation 轮询」那套(那是**直连 MCP** 才成立的协议),模型就会去找一个永远收不到的
东西:真机上它在对话里说「我没有收到 confirmation_id」,然后多跑 get_job / sleep 两步去查
一件已经做完的事。

所以:描述只说事实,协议由各自的表面自己讲——这条钉的是 sidecar 那一面。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:确认协议只保留一处、不能重新复制到每个工具描述。
RATCHET = True

from app import agent_tools
from app.domain.agent.tools.manifest import agent_tool_specs
from tests.util import fresh_client


def test_确认门控工具靠元数据标阻塞_协议只由系统提示说明一次() -> None:
    fresh_client()  # 建库
    from app.core.db import SessionLocal

    with SessionLocal() as db:
        specs = {spec.name: spec for spec in agent_tool_specs(db)}

    gated = [name for name in agent_tools.CONFIRMATION_TOOLS if name in specs]
    assert gated, "一个确认门控工具都没进清单?"

    for name in gated:
        assert specs[name].confirmation is True, f"{name}:确认门控标记丢了"
        # 描述不再逐工具重复阻塞协议,也不能留旧 MCP 轮询文案。
        assert "BLOCKS until the user approves" not in specs[name].description, f"{name}:描述仍在重复确认协议"
        assert "get_confirmation returns" not in specs[name].description, f"{name}:还在教模型轮询 get_confirmation"

    for name in ("list_assets", "get_current_time"):
        assert specs[name].confirmation is False, f"{name}:不该标确认门控"
        assert "BLOCKS until the user approves" not in specs[name].description, f"{name}:不该带确认协议"


def test_系统提示也不教模型去轮询确认卡() -> None:
    """系统提示每轮都发,它和每个确认类工具的说明是同一个模型读的。此前它还留着阻塞协议之前的三句话
    (「创建后用 get_confirmation 轮询结果」「只有工具返回 confirmation_id/status=pending 时才可以说已提交」
    「修改后告诉用户你提交了什么等待确认」)—— 和工具说明正好相反:这条路上模型拿到结果就是已经做了。"""
    from app.domain.agent.prompt import SYSTEM_PROMPT_TEMPLATE

    for stale in ("get_confirmation", "confirmation_id", "等待确认"):
        assert stale not in SYSTEM_PROMPT_TEMPLATE, f"系统提示里还有「{stale}」"
    assert "卡已作废" in SYSTEM_PROMPT_TEMPLATE, "批 / 拒 / 作废三种结局,模型都要知道各自意味着什么"
    assert "拿到结果就是已经做了" in SYSTEM_PROMPT_TEMPLATE, "阻塞语义必须由系统提示统一承担"
    assert "不要轮询" in SYSTEM_PROMPT_TEMPLATE, "模型不能去轮询确认卡"
