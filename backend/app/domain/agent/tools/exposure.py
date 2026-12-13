"""对外的工具清单(ADR 0125 决定 2):**登记处 ∩ `audience == "everyone"` ∩ 令牌作用域**。

外部应用能直接调哪些工具,只在这里算一次。HTTP 那条(`/api/agent/tools`)、以后的 MCP 服务端与命令行都读这里,
不各抄一份 —— 抄出来的清单一定会漂,而漂是无声的(agent_tools 路由的文档串里记着上一次的代价)。

- **登记处**:`tools/catalog` 里登记的内置工具。
- **audience**:工具自己声明给谁;没写的由登记处推出来(catalog.derived_audience)。
  结果由快照钉住(`tests/external_tools.json`),对外清单变了就出现在 diff 里,由人审。
- **作用域**:令牌要有 `tools:call`。只有 `agent:run` 的应用是把事交给 Mosael 的智能体去办 ——
  那一轮在 Mosael 里跑,拿的是 Mosael 自己的全部工具,不经这里。

**插件工具不对外**:它们是这个人按连接接进来的,清单随人、随时变,快照钉不住;
要对外得先有它们自己的 `audience` 声明,留给以后。

对外的工具照样开确认卡;卡由谁来点,见 domain/agent/confirmations.approve_via_host。
"""

from __future__ import annotations

from typing import Any

from app.core.app_scopes import AppGrant
from app.domain.agent.tools import catalog
from app.domain.agent.tools.catalog import ToolDefinition
from app.domain.agent.tools.manifest import PLUGIN_TOOL_PREFIX, ToolSpec, builtin_specs
from app.domain.permissions import PermissionDenied

#: 外部应用能直接调工具的那个作用域。
TOOLS_SCOPE = "tools:call"


def external_definitions() -> list[ToolDefinition]:
    """对外的那几个工具,登记顺序。不看是谁 —— 快照、文档读的是这一份。"""
    return [one for one in catalog.definitions() if one.audience == "everyone"]


def external_tool_specs(db: Any, user_id: str, app: AppGrant) -> list[ToolSpec]:
    """这个应用此刻能直接调的工具的完整定义(名字、说明、参数 schema 都来自登记处)。没有 `tools:call` 是空的。

    和 Mosael 自己的智能体一样,还按这个人接到的插件能力裁(工具的 `needs`)—— 没接参考库的人,参考库的工具对谁都不发。
    """
    if not app.may(TOOLS_SCOPE):
        return []
    return builtin_specs(db, user_id, None, audience="everyone")


def ensure_exposed(app: AppGrant, name: str) -> None:
    """这个应用能不能直接调 `name`。不能就 403,说清是「只给 Mosael 自己的智能体」—— 外部宿主据此改走 `agent:run`。

    插件工具(`plugin__…`)一律不对外,理由见模块文档。没登记的名字不在这里管:调用路由按「找不到」回 404,还会给相近的名字。
    """
    if not app.may(TOOLS_SCOPE):
        raise PermissionDenied("toolErr_appNoToolsScope")
    if name.startswith(PLUGIN_TOOL_PREFIX):
        raise PermissionDenied("toolErr_inAppOnly", name=name)
    definition = catalog.get(name)
    if definition is not None and definition.audience != "everyone":
        raise PermissionDenied("toolErr_inAppOnly", name=name)
