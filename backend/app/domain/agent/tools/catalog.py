"""智能体工具的**登记处**:每个工具叫什么、做了什么(读 / 写 / 立确认卡)、参数长什么样、调哪个函数。

工具本体在组合层 `app/agent_tools/`(它们要用接口层的出参 schema,不能住在领域里);领域里读工具清单的人
(`manifest` 拼给模型的那份、上下文水位、子智能体挑工具)只认这里。此前 `manifest` 反过来延迟 `import mcp_server`
—— 「领域 → 仓库根的模块 → 路由层」,分层测试看不见。现在依赖朝下:`app/agent_tools` 在导入时把工具登记进来,
应用启动时由 `app.main` 导入它一次。

登记处是空的就说明没人导入工具层 —— 那是装配错了,直接报错,不悄悄给模型一份空清单。
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

Effect = Literal["reads", "writes", "confirms"]
#: 工具属于哪一份(ADR 0044 §8):不声明的是通用的,哪儿都发。
Kit = Literal["comfyui", "canvas"]

#: 这个工具给谁(ADR 0125 决定 2):`everyone` 内外都给 —— 外部应用(带 `tools:call` 的令牌)也能直接调;
#: `in_app` 只给 Mosael 自己的智能体。对外清单只有一份,在 `tools/exposure`。
Audience = Literal["everyone", "in_app"]

#: 权限档,词表与确认卡那一侧同一份(domain/agent/confirmable/registry.PERMISSIONS)。
#:
#: **确认卡工具从卡上取档**(`ConfirmableTool.permission`),这里不重复声明;`writes` 工具没有卡,
#: 所以必须在这里声明 —— 它们此前是整个工具面上唯一既不开卡、又不在任何档上的那一类。
Permission = Literal["edit", "destroy", "render-cost", "ai-cost", "external"]

#: 这一次调用会花什么:不花、花渲染算力、花模型调用。只对**免卡**的工具声明 ——
#: 确认卡工具的花费由卡上的 `cost` 说,那是同一个事实的第二份记录就没必要了。
Cost = Literal["none", "render", "ai"]

#: 免卡写入**凭什么**被授权。这不是注释,是可检查的契约:
#: `tool:<名字>` 必须指向一个 `effect="confirms"` 的工具;`gate:<id>` 必须是下面表里的结构性闸门。
#:
#: 「免卡」不等于「没人同意过」:浏览器动作由入口卡(`browser_open` / `browser_pool_open`)同意过一整段
#: 会话,宿主文件由用户配置的可信目录圈住,等等。这张表要把那件事写成一句可核对的话,而不是靠读代码猜。
#:
#: 谁在守它:`tests/test_tool_consequences_are_declared.py`(声明必须完整、指向必须存在)与
#: `docs/PERMISSION_MODEL.md` §2 的闸门表(人读的那一份)。
GATES: dict[str, str] = {
    "gate:caller-scope": "只写调用者自己工作区/这段对话里的数据(可撤回,edit 档)",
    "gate:trusted-paths": "宿主文件只能读写用户配置过的可信目录(domain/host_files.ensure_trusted_path)",
    "gate:workspace-notice": "通知只发给这个工作区的成员",
    "gate:opened-session": "动作发生在用户已经打开过的那段会话里(浏览器池 / Blender / ComfyUI 画布)",
    "gate:sandbox-copy": "只动这段对话自己的沙箱副本,命令在只挂副本、缺省不联网的容器里跑(domain/coding_sandbox)",
}


#: 授权来自 Mosael 里**打开过的一段会话**(浏览器池、Blender、ComfyUI 画布):那段会话在这个应用的窗口里,
#: 外部宿主够不着,它的工具也就不对外。
_OPENED_IN_APP = "gate:opened-session"


def derived_audience(*, kit: Kit | None, awaits_answer: bool, authorized_by: tuple[str, ...]) -> Audience:
    """工具没写 `audience` 时按已有声明推出来(ADR 0125 决定 2)。推导只是起点,结果由快照钉住
    (`tests/external_tools.json`):哪个工具对外与否变了,都出现在那份 diff 里,由人审。

    依赖 Mosael 界面的给 `in_app`:
    - `awaits_answer` —— 停下来在 Mosael 里问人(ask_user);
    - `kit == "comfyui"` —— 改的是工作台里开着的那张 ComfyUI 图;
    - 凭「打开过的会话」或某张入口卡(`tool:`)免卡的 —— 会话开在这个应用里。

    其余给 `everyone`,确认卡照开。推不出来、要人判断的(操作这台电脑、宿主文件、对话内部的工具),
    在登记处显式写 `audience="in_app"`。
    """
    if awaits_answer or kit == "comfyui":
        return "in_app"
    if any(source == _OPENED_IN_APP or source.startswith("tool:") for source in authorized_by):
        return "in_app"
    return "everyone"


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    #: 给模型看的说明(工具函数的文档串,或登记时显式给的那份)。
    description: str
    #: 参数的 JSON Schema(按函数签名生成,见 app/agent_tools/registry)。
    parameters: dict[str, Any]
    effect: Effect
    #: 调用只立起一张选择卡(见 domain/agent/questions)。
    awaits_answer: bool
    #: 只对接了这种插件能力的人才发它(插件清单 `provides` 里的名字);空 = 谁都发。
    needs: str
    kit: Kit | None
    #: 给谁(见 Audience)。登记处没写就由 `derived_audience` 推出来,所以这里总有值。
    audience: Audience
    function: Callable[..., Any]
    #: 免卡的写工具属于哪一档(见 Permission)。`confirms` 从卡上取,`reads` 没有。
    permission: Permission | None = None
    #: 免卡工具花什么(见 Cost)。`confirms` 从卡上取。
    cost: Cost = "none"
    #: 免卡的写工具凭什么被授权(见 GATES 与 `tool:` 前缀)。
    authorized_by: tuple[str, ...] = ()
    #: 这台机器上用不用得了(没有就不进清单)。None = 总用得了。为要宿主环境的工具而设:编码沙箱要 Docker
    #: (ADR 0126 决定 5)—— 没有 Docker 时发给模型一组注定失败的工具,它就会去调、去报错,而不是照旧在信任目录里改。
    available: Callable[[], bool] | None = None

    def usable(self) -> bool:
        return self.available is None or self.available()


_DEFINITIONS: dict[str, ToolDefinition] = {}


def register(definition: ToolDefinition) -> None:
    _check_consequences(definition)
    if definition.name in _DEFINITIONS:
        raise ValueError(f"tool {definition.name} registered twice")
    _DEFINITIONS[definition.name] = definition


def _check_consequences(definition: ToolDefinition) -> None:
    """每个工具的后果都必须有个说法。登记时就拒,不留「先上线再补」的口子。

    - `confirms` 的档与花费在卡上(`ConfirmableTool`),工具这边再写一份就是两个真相。
    - `reads` 没有档;它可以花模型调用(analyze_asset 之类),但不能是「写」。
    - `writes` 必须有档,而且必须说清凭什么免卡 —— 这两样此前一样都没有,于是 38 个工具
      既不开卡也不在任何权限档上。
    """
    name = definition.name
    if definition.effect != "writes" and (definition.permission or definition.authorized_by):
        raise ValueError(f"{name}: only a writes tool declares permission/authorized_by (effect={definition.effect})")
    if definition.effect == "confirms" and definition.cost != "none":
        raise ValueError(f"{name}: a confirms tool's cost lives on its card, not on the tool")
    if definition.effect != "writes":
        return
    if definition.permission is None:
        raise ValueError(f"{name}: a writes tool must declare its permission tier (edit/destroy/render-cost/ai-cost/external)")
    if not definition.authorized_by:
        raise ValueError(
            f"{name}: a writes tool opens no card, so it must name what authorized it: "
            "tool:<confirms tool> or one of the gate: ids"
        )
    for source in definition.authorized_by:
        if source.startswith("gate:"):
            if source not in GATES:
                raise ValueError(f"{name}: unknown gate {source!r}")
        elif source.startswith("tool:"):
            if not source[len("tool:"):]:
                raise ValueError(f"{name}: {source!r} names no tool")
        else:
            raise ValueError(f"{name}: {source!r} must start with 'tool:' or 'gate:'")


def definitions() -> list[ToolDefinition]:
    """登记顺序(也是发给模型的顺序)。"""
    if not _DEFINITIONS:
        raise RuntimeError("no agent tools registered — app.agent_tools was never imported (app.main does that at startup)")
    return list(_DEFINITIONS.values())


def get(name: str) -> ToolDefinition | None:
    definitions()
    return _DEFINITIONS.get(name)


def names(*, effect: Effect | None = None, awaits_answer: bool | None = None) -> frozenset[str]:
    return frozenset(
        one.name
        for one in definitions()
        if (effect is None or one.effect == effect) and (awaits_answer is None or one.awaits_answer == awaits_answer)
    )
