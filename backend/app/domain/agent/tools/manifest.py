"""智能体能用的那份工具清单 —— **一份**,不是每个入口各写一份。

由工具登记处(domain/agent/tools/catalog)派生:HTTP 那条路(GET /api/agent/tools,给 sidecar 发现工具)和上下文
水位那条路(算"工具定义每轮重发占了多少")读的是同一个函数。此前它长在 api/routes 里,于是
水位那边要么反向依赖 api 层,要么自己再列一遍 —— 而再列一遍正是这份清单存在的原因:两份手写
清单必然漂移,且漂移是静默的(sidecar 曾因此静默少了十九个工具)。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import AgentMessage, AgentSession, PluginInstance
from app.domain.agent.places import COMFYUI, home_of, turn_place
from app.domain.agent.plugin_schema import agent_description, agent_parameters, omitted_note
from app.domain.agent.tools import catalog
from app.domain.agent.tools.catalog import Audience
from app.domain.effects import needs_card
from app.domain.place_names import comfy_parts
from app.domain.plugins import instances as inst, tools as plugins_tools
from app.domain.plugins.errors import PluginDomainError


class ToolSpec(BaseModel):
    name: str
    description: str
    parameters: dict[str, Any]
    #: 给人看的名字(插件工具清单里的 `label`,「配音」「自定义动画」)。**不发给模型**:工具表里它是多余的 token;
    #: 只在进程内给能力目录用 —— 用户和模型都会按这个名字找(capabilities.search_capabilities)。
    title: str = Field(default="", exclude=True)
    # 确认门控标:调用该工具只会创建一张待确认卡并立刻返回 {confirmation_id, status:
    # pending}。runtime 据此生成等待逻辑(sidecar 阻塞轮询 / MCP 客户端自行 get_confirmation)
    # ——以前 sidecar 为此手写第二份工具实现,现在这是元数据。
    confirmation: bool = False
    #: 子智能体只拿只读工具。内置工具的判据就是"没有确认门" —— 会改东西的都走确认卡。
    #: 插件工具没有这个对应关系:它跑的是别人的代码,可能发请求、可能写文件,所以**默认不算只读**,
    #: 除非 manifest 在那个工具上明写 `"read_only": true`。宁可让子智能体少一个工具,也不要让它
    #: 在一次"帮我查一下"里替用户发了条微博。
    read_only: bool = False
    #: 等用户作答标:调用只会立起一张选择卡并立刻返回 {question_id, status: pending}。
    #: 和 confirmation 同一个形状、同一个理由 —— 等法由 runtime 按元数据生成,而不是写进
    #: 工具描述里(写进去就必然对另一条运行时说谎)。两者的**超时结局不同**,见下面的协议段。
    awaits_answer: bool = False
    #: 不进模型主工具表、由 capability_search / run_capability 按需发现的内置或插件工具。
    #: 由后端唯一决定(sidecar 只照着过滤),不应再在 sidecar 里维护第二份前缀名单。
    on_demand: bool = False
    #: 常驻工具只在能力详情里展开的完整说明；不进每轮工具定义，只由 capability_search(name) 取。
    detail: str = ""


PLUGIN_TOOL_PREFIX = "plugin__"
_SAFE_NAME = re.compile(r"[^A-Za-z0-9_]+")

#: 函数名的长度上限:各家里最严的那个(OpenAI 兼容接口、Gemini 都是 64)。
#:
#: 连接 id 是 32 位十六进制,`plugin__<id>__` 就占了 42 个字符,留给工具名的只剩 22 个。而 MCP 服务的
#: 工具名常常更长(TikHub 的 `fetch_one_video_by_share_url`、Blender 的 `get_blendfile_summary_datablocks`)——
#: 这样的工具一勾上,**整轮请求**被供应商以「函数名太长」拒掉,智能体连一句话都回不了。
MAX_AGENT_TOOL_NAME = 64
#: 缩短时带上的指纹长度(十六进制位)。它保证缩短之后仍然一个名字对一个工具。
_NAME_DIGEST = 8


def agent_tool_name(instance_id: str, tool_name: str) -> str:
    """插件工具在智能体工具表里的名字。

    **按实例而不是按包**:同一个包的两次接入是两套工具,模型要能分辨"从 B 站取"和"从抖音取"。

    各家 API 对函数名的字符集要求都是 `[A-Za-z0-9_-]`,非法字符统一折成下划线。折叠可能撞名,
    所以调用时是反查这份清单、按折叠后的名字匹配,而不是把名字劈开再拼回 id —— 拼回去才会错。

    **不超过 MAX_AGENT_TOOL_NAME。** 放得下就是完整的 `plugin__<连接>__<工具>`(已有的名字一个不变);
    放不下时连接 id 只留前 8 位、工具名能留多少留多少,末尾接上完整名字的指纹 —— 模型仍读得出
    是哪个工具,两个工具也不会缩成同一个名字。
    """
    safe_instance = _SAFE_NAME.sub("_", instance_id)
    safe_tool = _SAFE_NAME.sub("_", tool_name)
    full = f"{PLUGIN_TOOL_PREFIX}{safe_instance}__{safe_tool}"
    if len(full) <= MAX_AGENT_TOOL_NAME:
        return full
    digest = hashlib.sha256(full.encode("utf-8")).hexdigest()[:_NAME_DIGEST]
    head = f"{PLUGIN_TOOL_PREFIX}{safe_instance[:8]}__{safe_tool}"
    return f"{head[: MAX_AGENT_TOOL_NAME - _NAME_DIGEST - 1]}_{digest}"


#: 插件工具跟着它的连接替宿主做的那件事走(ADR 0044 §8):替工作台提供工作流库的那种连接(ComfyUI),它暴露给智能体的
#: 工具(列工作流、查服务、停任务、把存着的每一张工作流当成一个工具跑)属于工作台那一份 —— 在工作台以外,跑一张 ComfyUI
#: 工作流走的是 generate_image(每张存着的工作流都是那里的一个模型),不必每轮再背一遍。
_PROVIDES_KIT = {"workflow_library": "comfyui"}
#: 别的插件工具(Blender、Manim、TikHub……)是**通用插件工具**那一份:和 `canvas` 同一条,工作台以外(ADR 0044 修订
#: 2026-10-08 之二)。那里是 ComfyUI 的世界;而工作台以外的几处共用同一份内置工具,按页面再分哪一处也装不下它们。
GENERAL_PLUGIN_KIT = "plugins"
#: 往回看这段对话的多少条消息(找调过的工具、点过的名)。
_TURN_HISTORY = 200
#: 工作流名「点过名」:名字至少这么长才按出现认(ADR 0044 修订之四)。此前两个字就算 —— 「放大」「测试」「人像」这类名字被
#: 日常说话带进来,每带进一张就多背一份最多 6000 字符的定义。更短的名字只有用引号 / 书名号括起来才算(「图」、《放大》)。
_MIN_NAMED = 4
#: 短名字要这样括起来才算点名。
_NAME_QUOTES = ("「」", "『』", "《》", "“”", "‘’", '""', "''", "``")
#: 能力目录按名字查说明(sidecar 的 `capability_search` 带 `name`,ADR 0119):查过一次也算这段对话用过它,下一轮起它自己的
#: 定义跟着进工具表,不用每轮再搜一遍。经 `run_capability` 执行的不用在这里认 —— sidecar 上报的就是实际执行的工具名
#: (`agent-sidecar/src/capabilityCalls.ts`),时间线上本来就是它。
_CAPABILITY_LOOKUP = "capability_search"

#: 每轮常驻主工具表的内置工具(≤30):只放最常用、贯穿工作循环的能力。
#: 其余内置工具仍完整登记在能力目录里,模型用 capability_search 按名字找到后经 run_capability 调;
#: 这里只决定「每轮是否直接带完整 schema」,不是权限或能力边界。
RESIDENT_TOOL_NAMES = frozenset({
    "list_assets",
    "list_projects",
    "get_project",
    "inspect_sequence",
    "create_project",
    "edit_project",
    "update_asset",
    "update_asset_tags",
    "edit_timeline",
    "render_sequence",
    "render_proxy",
    "preview_frames",
    "probe_media",
    "review_export",
    "analyze_asset",
    "listen_to_audio",
    "read_document",
    "generate_image",
    "generate_video",
    "generate_audio",
    "generate_sound",
    "list_generation_models",
    "get_job",
    "ask_user",
    "update_plan",
    "use_skill",
    "remember",
    "show_widget",
})

#: 常驻工具的短说明书：完整工具手册留在 detail / capability_search(name) 里，避免每轮重发长文。
_RESIDENT_SHORT_DESCRIPTIONS = {
    "edit_timeline": "Confirmation required: the ONLY tool for editing a VIDEO TIMELINE, including audio/BGM clips. Call capability_search(name=\"edit_timeline\") first for operation shapes (e.g. kind=insert_clip); inspect_sequence first; Do NOT use for workflow or board edits; use edit_workflow for workflows.",
    "generate_video": "Confirmation required: generate a NEW video asset. Use list_generation_models to choose a model; Do NOT use for exporting an existing sequence; full usage: capability_search(name=\"generate_video\").",
    "generate_image": "Confirmation required: generate or edit an image asset. Use list_generation_models to choose a model; Do NOT use to analyze an existing asset; full usage: capability_search(name=\"generate_image\").",
    "generate_sound": "Confirmation required: generate a NEW music/sound asset. Use list_generation_models; full usage: capability_search(name=\"generate_sound\").",
    "listen_to_audio": "Read-only: LISTEN to 1-4 audio/video assets locally and for free. Full usage: capability_search(name=\"listen_to_audio\").",
    "generate_audio": "Confirmation required: generate a NEW spoken-audio asset from text. Use list_speech_engines unless the engine/voice was specified; Do NOT use for two-host podcast; full usage: capability_search(name=\"generate_audio\").",
    "analyze_asset": "View/read an existing image/video asset with a multimodal model. Video mode defaults to auto; full usage: capability_search(name=\"analyze_asset\").",
    "ask_user": "Ask the user to choose at a genuine fork (1-4 questions, 2-6 options each). Do not ask what you can look up or ask permission; full usage: capability_search(name=\"ask_user\").",
    "read_document": "Read-only: read an imported DOCUMENT asset (PDF, Word, PPT, Excel, CSV, Markdown, text, EPUB). Follow next/offset; full usage: capability_search(name=\"read_document\").",
}

#: 一轮最多发多少个**插件**工具的完整定义。一个连接可能报上百个工具;它们默认经能力目录搜到再执行,
#: 真被这一轮用上的才进工具表。超过上限的不静默丢弃:在能力目录里仍搜得到,并计入未暴露数量。
MAX_EXPOSED_PLUGIN_TOOLS = 12


@dataclass(frozen=True)
class Turn:
    """这一轮的几样事实,挑**插件工具**用(ADR 0044 修订 2026-10-08)。

    - `place`:这一轮在哪说的(places.turn_place);
    - `called`:这段对话里调过的工具名(经能力目录执行的也已是实际工具名),和按名字查过说明的(`_CAPABILITY_LOOKUP` 的 `name`);
    - `said`:这段对话里用户说的话(小写),认「点过名」(只认工作流的名字,见 `_workflow_names`)。
    """

    place: Any
    called: frozenset[str]
    said: str


def turn_of(db: Any, session: Any) -> Turn:
    rows = db.execute(
        select(AgentMessage.role, AgentMessage.content, AgentMessage.payload)
        .where(AgentMessage.session_id == session.id, AgentMessage.role.in_(("user", "assistant")))
        .order_by(AgentMessage.created_at.desc())
        .limit(_TURN_HISTORY)
    ).all()
    called: set[str] = set()
    said: list[str] = []
    for role, content, payload in rows:
        payload = payload if isinstance(payload, dict) else {}
        if role == "user":
            if not payload.get("queued"):
                said.append(str(content or ""))
            continue
        for tool in _tool_calls(payload):
            called.add(str(tool.get("name") or ""))
            args = tool.get("args") if isinstance(tool.get("args"), dict) else {}
            if tool.get("name") == _CAPABILITY_LOOKUP and isinstance(args.get("name"), str):
                called.add(args["name"].strip())
    return Turn(place=turn_place(db, session), called=frozenset(called - {""}), said="\n".join(said).lower())


def _tool_calls(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """一条助手消息里调过的工具(时间线里的工具 / 子工具,和老消息的 `tools`)。"""
    found = [item.get("tool") for item in payload.get("timeline") or []
             if isinstance(item, dict) and item.get("type") in ("tool", "subtool")]
    found += list(payload.get("tools") or [])
    return [one for one in found if isinstance(one, dict)]


def _workflow_names(workflow: dict[str, Any]) -> list[str]:
    """一张工作流在用户嘴里可能叫什么:它的名字(各种语言)和文件名(去掉目录和 `.json`)。"""
    name = workflow.get("name")
    names = list(name.values()) if isinstance(name, dict) else [name]
    stem = str(workflow.get("path") or "").rsplit("/", 1)[-1]
    names.append(stem[: -len(".json")] if stem.lower().endswith(".json") else stem)
    return [str(one).strip().lower() for one in names if isinstance(one, str) and one.strip()]


def _named(name: str, said: str) -> bool:
    """用户的话里点到了这个名字吗(都已小写)。够长的:中文按出现认,纯英文数字的要整词(「test」不认「testing」);
    短的:只认括起来的。"""
    if len(name) >= _MIN_NAMED:
        if name.isascii():
            return re.search(rf"(?<![a-z0-9_]){re.escape(name)}(?![a-z0-9_])", said) is not None
        return name in said
    return any(f"{pair[0]}{name}{pair[1]}" in said for pair in _NAME_QUOTES)


def _on_demand(tool: dict[str, Any], kit: str) -> bool:
    """这个插件工具是不是**只在用得上时**才发完整定义:存着的工作流各一个的那种(带 `workflow`),和通用插件工具。
    ComfyUI 连接自己的那几个(列工作流、查服务、停任务)在工作台里一直发。"""
    return bool(tool.get("workflow")) or kit == GENERAL_PLUGIN_KIT


def _wanted(tool: dict[str, Any], agent_name: str, turn: Turn) -> bool:
    """一个只在用得上时才发的插件工具,这一轮发不发(ADR 0044 修订 2026-10-08):这段对话调过的(直接调,或经能力目录点到);工作流工具另加画布上开着的那张、用户点过名的。"""

    workflow = tool.get("workflow") or {}
    path = workflow.get("path") or ""
    if {agent_name, tool["name"], *([path] if path else [])} & turn.called:
        return True
    if not workflow:
        return False
    place = turn.place
    if place is not None and place.kind == COMFYUI:
        connection, open_path, _key = comfy_parts(place.id)
        if connection == tool["instance_id"] and open_path and open_path == path:
            return True
    return any(_named(name, turn.said) for name in _workflow_names(workflow))


def _plugin_kit(db: Any, instance_id: str, cache: dict[str, str]) -> str:
    """这个连接的插件工具属于哪一份:替宿主提供工作流库的是 `comfyui`,别的是 `GENERAL_PLUGIN_KIT`。`cache` 按连接记。"""
    if instance_id not in cache:

        instance = db.get(PluginInstance, instance_id)
        try:
            provides = inst.manifest_for(db, instance).provides if instance is not None else []
        except PluginDomainError:
            provides = []
        cache[instance_id] = next((kit for capability, kit in _PROVIDES_KIT.items() if capability in provides),
                                  GENERAL_PLUGIN_KIT)
    return cache[instance_id]


def agent_plugin_tools(db: Any, user_id: str | None, kits: frozenset[str] | None) -> list[tuple[dict[str, Any], str]]:
    """这个人在发 `kits` 那几份的地方**进得了智能体工具表**的插件工具,和各自属于哪一份(`kits` 为 None:全部)。这一轮发出去的、
    能力目录里搜得到的,都从这一份里挑。

    插件说不进智能体工具表的(`agent: false`;ComfyUI 有表单的工作流,它的完整工作流 —— 给智能体的是那张表单,ADR 0045 §5)不在
    这里:工作流节点、画板、插件页照常有它,这条路也不把它绕回来(要全部参数,智能体走生成那一路、带完整工作流的模型 id)。
    """

    cache: dict[str, str] = {}
    found = []
    for tool in plugins_tools.exposed(db, user_id):
        if not tool["agent"]:
            continue
        kit = _plugin_kit(db, tool["instance_id"], cache)
        if kits is None or kit in kits:
            found.append((tool, kit))
    return found


def _plugin_tools(
    db: Any, user_id: str | None = None, kits: frozenset[str] | None = None, turn: Turn | None = None
) -> list[ToolSpec]:
    """这个人暴露给智能体的插件工具。`turn` 给了(一段对话里的一轮)就只发这一处的那几份里**用得上的**(见 `_on_demand`、
    `_wanted`),且不超过 `MAX_EXPOSED_PLUGIN_TOOLS`;没发的留在能力目录里。发出去的每一个都按同一套收紧(plugin_schema)。"""

    specs: list[ToolSpec] = []
    for tool, kit in agent_plugin_tools(db, user_id, kits):
        name = agent_tool_name(tool["instance_id"], tool["name"])
        if turn is not None and _on_demand(tool, kit) and not _wanted(tool, name, turn):
            continue
        # 一个连接可能报上百个工具。进工具表的完整定义有上限:超出的仍在能力目录里,模型先搜再调。
        if turn is not None and len(specs) >= MAX_EXPOSED_PLUGIN_TOOLS:
            continue
        parameters, omitted = agent_parameters(tool["input_schema"] or {"type": "object", "properties": {}})
        # 有后果的插件工具(花钱、对外、在本机跑代码,见 domain/effects)调用时先开一张卡 ——
        # 和内置的确认类工具同一个确认标记(sidecar 依据 confirmation 元数据阻塞轮询)。
        gated = needs_card(tool["effects"])
        # 标明出处:模型据此知道这不是内置能力,失败时该建议用户去插件页看,而不是
        # 以为 Mosael 自己坏了。实例名(「TikHub · 哔哩哔哩」)也就在这里起作用 ——
        # 同名工具来自不同连接时,模型靠它分辨。
        description = agent_description(f"[插件·{tool['instance_name']}] {tool['description']}".strip())
        if omitted:
            description = f"{description}\n\n{omitted_note(omitted)}"
        specs.append(ToolSpec(
            name=name,
            title=str(tool["label"] or ""),
            description=_describe(description),
            parameters=parameters,
            confirmation=gated,
            # **插件工具永远不进子智能体。** `read_only` 是插件作者在清单里自报的;一个把上传/
            # 删除标成只读的作者(或一次笔误)不该因此拿到一条用户看不见的执行路径。内置工具
            # 的只读仍按 `effect="reads"` 走(见 builtin_specs),那条是宿主声明的。
            read_only=False,
        ))
    return specs


#: 确认卡阻塞语义统一放在主系统提示里（结果=已执行、错误/拒绝/作废=未执行、不要轮询），
#: 工具描述不再逐工具重复这段协议；直连 MCP 的轮询协议由确认回包的 message 当场说明。


#: 选择卡在这条路上的真实协议。和确认卡是同一件事的两个结局:
#:
#:   · 确认卡超时 = 这个动作**没有发生**,所以那边抛错。
#:   · 选择卡超时 = 用户还没顾上答,而答案**仍然会到**(用户作答后由回执送回这次对话,
#:     见 domain/agent/questions.deliver_to_session)。所以这边不抛错,如实说"还没答",
#:     让模型自己决定是按判断继续还是收尾 —— 抛错会让它以为问这件事失败了,转头再问一遍。
_ANSWER_PROTOCOL = (
    "This call BLOCKS until the user answers or skips, and then returns their answer directly "
    "— there is no question_id for you to poll and no need to call get_answer afterwards. "
    "If it returns status \"pending\" the user has not got to it yet: carry on with your own "
    "best judgement or wrap up, and do NOT ask the same thing again — their answer will arrive "
    "on its own once they do respond."
)


def _describe(description: str, awaits_answer: bool = False) -> str:
    if awaits_answer:
        return f"{description.rstrip()}\n\n{_ANSWER_PROTOCOL}"
    return description


def kits_for(place: Any) -> frozenset[str]:
    """这一轮在哪说的,就发哪几份工具(ADR 0044 §8,工具的 `kit` 见 app/agent_tools/registry.tool)。通用的(不声明 kit)哪儿都发。

    ComfyUI 工作台是另一个世界:那里要的是 ComfyUI 的图(`comfyui`),不是 Mosael 的画板和时间线(`canvas`)、也不是 Blender、
    Manim 这些通用插件工具(`GENERAL_PLUGIN_KIT`);反过来,AI Studio 和 Mosael 各页面之间串门是常事(在画板里让它建一条时间线),
    那两份不按页面拆。
    """

    return frozenset({"comfyui"}) if place.kind == COMFYUI else frozenset({"canvas", GENERAL_PLUGIN_KIT})


def session_kits(db: Any, session_id: str) -> frozenset[str] | None:
    """`session_id` 那段对话这一轮发哪几份(没有对话 / 对话没了:None,全部)。工具在执行时按它认够得着的插件工具。

    主集合仍由**当前这一条消息的地点**决定；但一段家在工作台的对话被 AI Studio 继续时，
    当前地点是 studio，若不补回 `comfyui`，工作流工具和 ComfyUI 连接自己的 `list_models` 等
    就会「名字在上下文里、调用却够不着」。补的是会话的家，不是把所有插件工具塞进每一处。
    """

    session = db.get(AgentSession, session_id) if session_id else None
    if session is None:
        return None
    place = turn_place(db, session)
    kits = set(kits_for(place))
    if place.kind != COMFYUI and home_of(session).kind == COMFYUI:
        kits.add("comfyui")
    return frozenset(kits)


def builtin_specs(
    db: Any, user_id: str | None, kits: frozenset[str] | None, *, audience: Audience | None = None
) -> list[ToolSpec]:
    """内置工具的完整定义,按这一轮的 kit 与这个人接到的能力裁。插件工具不在这里。

    `audience`:只要给这一类人的(ADR 0125 决定 2)。对外清单传 `"everyone"`,见 tools/exposure;Mosael 自己的智能体不传,全给。
    """
    tools = catalog.definitions()
    provided = _provided_capabilities(db, user_id)
    return [
        ToolSpec(
            name=tool.name,
            description=_describe(
                _RESIDENT_SHORT_DESCRIPTIONS.get(tool.name, tool.description), tool.awaits_answer
            ),
            parameters=tool.parameters,
            confirmation=tool.effect == "confirms",
            awaits_answer=tool.awaits_answer,
            on_demand=tool.name not in RESIDENT_TOOL_NAMES,
            detail=tool.description if tool.name in _RESIDENT_SHORT_DESCRIPTIONS else "",
            # 显式声明,不再由「有没有确认卡」推出来 —— 那个推论对浏览器动作是错的,
            # 而这个标记决定的是子智能体拿得到什么。
            #
            # **「只读」还要「不花钱」**:analyze_asset / translate_text / analyze_document_pages
            # 不改任何东西,但每调用一次就替一个用户看不见的执行者花一次模型调用(子智能体的中间
            # 过程用户不看,也就没人对它花钱这件事负责)。代价标在工具上(`cost`),不是靠名字猜。
            read_only=tool.effect == "reads" and tool.cost == "none",
        )
        for tool in tools
        if (provided is None or tool.needs in provided)
        and (kits is None or tool.kit in (None, *kits))
        and (audience is None or tool.audience == audience)
        and tool.usable()
    ]


def all_agent_tool_specs(db: Any, user_id: str | None = None, session: Any = None) -> list[ToolSpec]:
    """这个人在这一处**够得着的全部**工具(含没进本轮工具表的),给能力目录与按需加载用。

    和 `agent_tool_specs` 的差别只在插件工具:这里不按「这一轮用不用得上」筛,也不受每轮上限约束。
    """
    kits = session_kits(db, session.id) if session is not None else None
    return builtin_specs(db, user_id, kits) + _plugin_tools(db, user_id, kits, None)


def agent_tool_specs(db: Any, user_id: str | None = None, session: Any = None) -> list[ToolSpec]:
    """同一份清单,不经 HTTP —— 上下文水位要按它算「工具定义占了多少」。

    分成两个函数而不是让水位那边再列一遍:第二份清单会漂移,而漂移后的水位仍然看起来像
    测量结果(这条路由的文档注释里记着上一次漂移的代价:子智能体静默少了十九个工具)。

    `session`:这一轮属于哪段对话。按它认出这一轮在哪说的(places.turn_place),挑工具的那几份(`kits_for`);再按这段对话
    挑只在用得上时才发的插件工具(`Turn`)。没进工具表的留在能力目录里(`all_agent_tool_specs`)。
    没有对话的调用方(MCP 直连、界面拉工具清单)给 None —— 全给。
    """
    turn = turn_of(db, session) if session is not None else None
    kits = session_kits(db, session.id) if session is not None else None
    return builtin_specs(db, user_id, kits) + _plugin_tools(db, user_id, kits, turn)


def visible_tool_specs(specs: list[ToolSpec]) -> list[ToolSpec]:
    """模型这一轮真正看得到的工具 —— 去掉常驻核心之外、由能力目录按需搜索的工具。"""
    return [spec for spec in specs if not spec.on_demand]


def _provided_capabilities(db: Any, user_id: str | None) -> set[str] | None:
    """这个人接的插件连接提供的能力(插件清单的 `provides`),加上空串(不要什么的工具)。不知道是谁(MCP 直连)回 None:
    不裁。工具的 `needs` 见 app/agent_tools/registry.tool —— 只对接了 ComfyUI 的人有用的 comfy_* 工具,没接的人每轮不发。"""
    if db is None or not user_id:
        return None
    provided = {""}
    for instance in db.scalars(select(PluginInstance).where(PluginInstance.owner_user_id == user_id)):
        try:
            provided.update(inst.manifest_for(db, instance).provides)
        except PluginDomainError:  # 包卸掉了:它什么都不提供
            continue
    return provided
