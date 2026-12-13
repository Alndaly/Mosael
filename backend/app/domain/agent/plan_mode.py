"""「先计划」权限档(`plan`,ADR 0125 决定 6,修订 ADR 0007)。

在这一档里智能体只能**读**:`effect="reads"` 的工具照用,问人的选择卡照问(它不改任何东西);改东西的工具(`writes`)、
开确认卡的工具(`confirms`)、插件工具一律回「先提计划」。想清楚了用 `propose_plan` 开一张卡,人批了才回到进这一档之前的档位(批准那一下在 confirmable/plan)。

**这是权限层的事,不是提示词里的一句请求**:闸在两个收口点上 ——

- 工具调用的入口(`api/routes/agent_tools`,经 `tool_refusal`):这一次调用是谁、属于哪段对话由凭据认出来;
- 开卡的入口(`proposals.propose`,经 `ensure_card_allowed`):`POST /api/confirmations`、以后的 MCP 服务端,
  不经工具入口的开卡也拦得住。`propose_plan` 反过来只在这一档里开得出来。

档位本身记在会话上:`permission_mode = "plan"`,进来之前那一档在 `plan_return_mode`(见 autopilot.set_permission_mode)。
这个模块只管「这一档里什么能做」,不改档位 —— 所以它不依赖 autopilot,开卡与提示词都能引它而不成环。
"""

from __future__ import annotations

from app.core.i18n import LocalizedError, tr
from app.db.models import AgentSession
from app.domain.agent.tools import catalog
from app.domain.agent.tools.manifest import PLUGIN_TOOL_PREFIX

MODE = "plan"
#: 这一档里唯一开得出来的确认卡。
PLAN_TOOL = "propose_plan"
#: 不是只读、却在这一档里照用的:计划卡本身,和对话自己的任务清单(`update_plan` 只写这段对话的待办,
#: 列计划正是这一档要做的事 —— 拒了它,模型会在「先列步骤」和「先提计划」之间来回撞墙)。
PLANNING_TOOLS = frozenset({PLAN_TOOL, "update_plan"})


class PlanModeRefusal(LocalizedError):
    """在「先计划」档里开别的卡,或不在这一档时开计划卡。api 回 409(状态不对,不是没权限,见 api/domain_errors)。"""


def in_plan_mode(session: AgentSession | None) -> bool:
    return session is not None and session.permission_mode == MODE


def tool_refusal(session: AgentSession | None, tool: str) -> str | None:
    """这一次工具调用在当前档位下该不该拒;拒就回一句给模型看的话,放行回 None。

    放行的:只读工具、问人的选择卡、`PLANNING_TOOLS`。别的一律拒 —— 包括插件工具(它们的后果是插件作者自报的,
    「只读」不由宿主声明)。不在对话里的调用(登录令牌直连、外部应用)没有档位可言,不管。
    """
    if not in_plan_mode(session):
        return None
    if tool.startswith(PLUGIN_TOOL_PREFIX):
        return tr("planErr_toolNeedsPlan", tool=tool)
    definition = catalog.get(tool)
    if definition is None or definition.effect == "reads" or definition.awaits_answer or tool in PLANNING_TOOLS:
        return None
    return tr("planErr_toolNeedsPlan", tool=tool)


def ensure_card_allowed(session: AgentSession | None, tool: str) -> None:
    """开卡之前:「先计划」档里只开得出 `propose_plan`;反过来,不在这一档时它开不出来。"""
    planning = in_plan_mode(session)
    if planning and tool != PLAN_TOOL:
        raise PlanModeRefusal("planErr_toolNeedsPlan", tool=tool)
    if not planning and tool == PLAN_TOOL:
        raise PlanModeRefusal("planErr_notPlanning")
