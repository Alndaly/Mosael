"""ComfyUI 保存的工作流(UI 图)→ `/prompt` 吃的 API 图。

两者的转换在 ComfyUI 前端的 `graphToPrompt`(src/utils/executionUtil.ts)和 `ExecutableNodeDTO`
(src/lib/litegraph/src/subgraph/ExecutableNodeDTO.ts)里,后端没有接口。这里照它们的语义复现,
逐条对着前端的行为:

- **widget 的值按节点定义排**:前端按 object_info 的输入顺序(有 `input_order` 就按它)建 widget,
  `widgets_values` 是这些 widget 的值按下标排好的。老版本前端存的图里 `node.inputs` 只列连线和
  「转成输入」的 widget —— 只按 `node.inputs` 数 widget 的话,一张老图的 KSampler 一个值都拿不到;
- 一个 widget 在 `widgets_values` 里可能多占几格:INT 的 seed / noise_seed(或声明了
  `control_after_generate` 的输入)后面跟着「生成后怎样」那一格;读素材的节点在必填输入之后多一个上传按钮
  (`upload`),音频节点再多一个播放器(`audioUI`);
- 值也可能是按名字存的(新版前端的 `widgets_values_named`,VHS 的节点把 `widgets_values` 自己存成对象)——
  认哪一份见 stored_widgets;
- 值是数组的 widget 要包成 `{"__value__": [...]}` —— 数组在 API 图里表示连线;
- **muted(mode 2)的节点**不进图,连到它的输入去掉(是 widget 的就留着 widget 自己的值);
- **bypassed(mode 4)的节点**不进图,但它是透明的:下游从它那儿要的输出,改接到它身上类型对得上的那个
  输入的上游(先同一个序号,再同类型,再兼容的类型)—— 用户关掉一个 LoRA 加载器,模型照样流下去;
- 只在前端存在的节点(注释、Reroute、PrimitiveNode、KJNodes 的 Get / Set …)不进图:Reroute 透传、
  PrimitiveNode 把自己的值写进下游那一格、GetNode 找同名的 SetNode 接它的上游。后端真有的节点
  (`PrimitiveInt` 这类,object_info 里有)照常进图;
- **子图**(新版前端的 subgraph,`definitions.subgraphs`)展开成里面的节点,id 是「外层节点 id:里层节点 id」
  —— 和前端提交时、ComfyUI 在进度消息里用的执行 id 同一套写法;子图的输入口接回外面连进来的线,外面没连线
  的,用子图节点上那一格(提升出来的 widget)的值;
- 连线两种写法都认:老的数组 `[id, 源节点, 源槽, 目标节点, 目标槽, 类型]` 和新的对象(子图里就是这种)。

转换是**尽力而为**:认不出的非常规工作流,用户可以在 ComfyUI 里「导出 (API)」,把那份 JSON 导进工作流库(workflow_import
会把 API 格式转成界面格式)。
"""

from __future__ import annotations

import copy
from typing import Any

import stored_widgets
import subgraphs
from lines import ComfyError, say

#: 前端节点的 mode:2 = 静音(不跑,下游断开)、4 = 旁路(不跑,下游从它的输入直通)。
MODE_NEVER = 2
MODE_BYPASS = 4

#: 只在前端存在、不进 API 图的节点。**只在 object_info 里没有它时**才当它是前端节点 ——
#: 后端真有的同名节点照常进图。
_REROUTES = frozenset({"Reroute", "Reroute (rgthree)"})
_PRIMITIVE = "PrimitiveNode"
_GET, _SET = "GetNode", "SetNode"
#: rgthree 那几个是它前端里的虚拟节点(`isVirtualNode`:继承 RgthreeBaseVirtualNode 的,外加它自己的 Reroute)——
#: 管别的节点开关的 Relay / Repeater、Collector 也在里面,子图里常见,漏一个整张图就被 ComfyUI 以「节点不存在」拒掉。
_FRONTEND_ONLY = _REROUTES | {
    _PRIMITIVE, _GET, _SET, "Note", "MarkdownNote", "Label (rgthree)", "Bookmark (rgthree)",
    "Fast Groups Bypasser (rgthree)", "Fast Groups Muter (rgthree)", "Fast Bypasser (rgthree)",
    "Fast Muter (rgthree)", "Fast Actions Button (rgthree)", "Mute / Bypass Relay (rgthree)",
    "Mute / Bypass Repeater (rgthree)", "Node Collector (rgthree)", "Node Combiner (rgthree)",
    "Random Unmuter (rgthree)", "Power Conductor (rgthree)",
}

#: 前端给这些类型建 widget(src/scripts/widgets.ts 的 ComfyWidgets 加上上传、音频的扩展)。不在这里的
#: 类型是连线的插口(MODEL、IMAGE…);自定义扩展的 widget 类型从存下来的 `node.inputs` 里的 `widget` 标记认。
WIDGET_TYPES = frozenset({
    "INT", "FLOAT", "BOOLEAN", "STRING", "MARKDOWN", "COMBO", "IMAGEUPLOAD", "COLOR", "IMAGECOMPARE",
    "BOUNDING_BOX", "BOUNDING_BOXES", "CHART", "GALLERIA", "PAINTER", "COMPOSITOR", "TEXTAREA", "CURVE", "RANGE",
    "VIDEO_EDIT", "RESOLUTION_PREVIEW", "COLORS", "AUDIO_UI", "AUDIOUPLOAD",
})
#: 老规矩:名字叫这两个的 INT 没写 control_after_generate 也带「生成后怎样」那一格(useIntWidget)。
_LEGACY_SEEDS = ("seed", "noise_seed")
#: 「生成后怎样」那一格在前端的名字(按名字存时用它找)。
_CONTROL_WIDGET = "control_after_generate"
#: 这几种选项说明一个下拉读的是 input 目录里的文件:前端在必填输入之后给它加一个**上传按钮**。
#: **少了 `audio_upload` 是有意的**(见下面的 `_AUDIO_UPLOAD`):音频那一格前端加的是一个播放器 widget,
#: 排在必填输入之后的另一件事。四处标记的**全集**在 `graph.UPLOAD_MEDIA_FLAGS`(`graph` import 着这个模块,
#: 所以这里不能反过来 import 它)—— 由 `backend/tests/test_comfyui_upload_markers.py` 钉住这两者的关系。
_UPLOAD_BUTTON_OPTIONS = ("image_upload", "video_upload", "animated_image_upload")
#: 同上的第四种:它也说明这一格在读 input 目录里的文件(值一样是文件名),只是前端给它的是播放器。
_AUDIO_UPLOAD = "audio_upload"
#: 前端给这些音频节点加一个播放器 widget(uploadAudio.ts),同样排在必填输入之后。
_AUDIO_UI_CLASSES = frozenset({"LoadAudio", "SaveAudio", "PreviewAudio", "SaveAudioMP3", "SaveAudioOpus",
                               "SaveAudioAdvanced"})
#: 只在前端的 widget:它们在 `widgets_values` 里占位置,但不进 API 图。
#: ComfyUI 新式节点(V3)的模板输入:定义里只有**一格**,展开出来的具体输入叫 `名字.子名`
#: (`sampling_mode.temperature`、`values.a`……)。读 `widgets_values` 时它们是**占位置的 widget**,
#: 而且位置就在模板那一格**后面** —— 排到最后会把后面的值全挤错位(真机:TextGenerate 的
#: temperature/top_k/… 顶掉了 thinking/use_default_template/mtp)。
_V3_MATCH, _V3_DYNAMIC = "COMFY_MATCHTYPE_V3", "COMFY_DYNAMICCOMBO_V3"

#: 能一格格往下长的一组插口(`COMFY_AUTOGROW_V3`):定义里是 `values` 一格,落到图上是 `values.a`、`values.b`……
#: **这个名字只写在这一处**:`type_of` 按它认类型、`_TEMPLATE_INPUTS` 按它认模板、graph 的必填判定
#: (`required_input_present`)和 diagnose 的展示分支(`V3_GROW`)都引它 —— 此前 graph 里另抄了一份字面量,
#: 两处一起改才不会漏。
AUTOGROW_TYPE = "COMFY_AUTOGROW_V3"

#: **定义里只是模板、自己不是一个格子**的那几种输入(服务端 `_io.DYNAMIC_INPUT_LOOKUP` 里登记的就是这四个,
#: MATCHTYPE 不在里面 —— 它是个普通插口)。它们的具体输入是展开出来的 `名字.子名`,必填性要看这次提交带了哪几格:
#: `COMFY_AUTOGROW_V3` 的 `min` 是 0 时**一格都不必填**,可它在 `object_info` 里照样挂在 `required` 下 ——
#: 真机「快速去水印」的 `TextEncodeQwenImage21.images` 就是这样,照着 `required` 判会把它误报成缺失。
#: 所以这两种地方都要绕开它们:补缺省值时不能补(模板格的值不是字符串),提交前校验时不能当必填。
_TEMPLATE_INPUTS = (AUTOGROW_TYPE, _V3_DYNAMIC, "COMFY_DYNAMICSLOT_V3", "COMFY_DYNAMICGROUP_V3")


def type_of(definition: Any) -> str:
    """一格输入在定义里的**类型名**:`definition[0]`(下拉是 `"COMBO"`,不是一份定义是 `"*"`)。

    纯函数 —— 一个定义进去、一个字符串出来,不碰图也不碰 object_info,所以它住在这一层(叶子,只依赖 lines),
    给 graph / canvas_edit / diagnose / node_types / workflow_import 一起用。此前它叫 `workflow_import._type_of`,
    以私有名被四个模块跨模块 import;graph 还得在函数里懒装载它,于是
    `graph → workflow_import → workflow_library → models → app_form → graph` 圈成一个 9 个模块的环 ——
    调一次「这一格是不是 AUTOGROW」就把整棵工作流库拉起来。
    """
    if isinstance(definition, list) and definition:
        kind = definition[0]
        return "COMBO" if isinstance(kind, list) else str(kind)
    return "*"


def is_template(definition: Any) -> bool:
    """这一格在定义里是个**模板**(`COMFY_AUTOGROW_V3` 那几种),不是一个具体的格子。

    `graph.missing_required` 也要问这一句:模板的必填性得看这次提交带了哪几格,照着 `required` 判会误报。
    """
    return isinstance(definition, list) and bool(definition) and definition[0] in _TEMPLATE_INPUTS


#: 只在前端的控件(上传按钮、播放器)和它们存进文件的值:占位置,不进 API 图。
_FRONTEND_WIDGETS = {"upload": "image", "audioUI": ""}

#: 声明成 widget 却**没给缺省值**时,那一格该带什么(`socketless` 的那几种,见 `_Converter._default`)。
#: ComfyUI 的前端是照 widget 自己的实现给的初值(`useStringWidget` 的 `default ?? ''`、`useColorWidget` 的
#: `'#000000'`、`useImageCompareWidget` 写死的 `['', '']`),这些都不在 `object_info` 里 —— 我们只知道类型,
#: 就按类型给那个「空」。认不出的类型给 `''`:服务端对认不出的类型不做类型检查,空串是这类格子里最中性的一个。
_EMPTY_WIDGET = {"STRING": "", "MARKDOWN": "", "TEXTAREA": "", "INT": 0, "FLOAT": 0.0, "BOOLEAN": False}

#: 转换时写进 `_meta` 的:每个带「生成后怎样」的 widget 存着的设定(randomize / fixed / increment / decrement)。
#: API 图里没有这一格(它是前端的行为),可「这张图的种子每次换不换」只有它说得清。
CONTROLS = "control_after_generate"
#: 写进 `_meta` 的:哪几格下拉存的值已经不在选项里、按定义缺省复位过(见 _restore_stale_combo)。
RESET_COMBOS = "reset_stale_combos"
#: 写进 `_meta` 的:这一格在**画布上**叫什么(`<输入名> → <一句名字>`,见 `_own_labels`)。API 图里没有这一格
#: (它是界面上的一个显示名),可「维护者在 ComfyUI 右侧 Parameters 里把 `mask_expand_pixels` 叫成『遮罩像素扩展』」
#: 只有它说得清 —— 取名时排在 `/i18n` 前面(见 labels.describe)。
INPUT_LABELS = "input_labels"

#: 子图输入口 / 输出口的节点 id 缺省值(前端的 SUBGRAPH_INPUT_ID / SUBGRAPH_OUTPUT_ID)。
_SUBGRAPH_INPUT, _SUBGRAPH_OUTPUT = -10, -20
#: 子图最多套几层(一个子图里又放了它自己 —— 坏文件 —— 不该让转换转到栈溢出)。
#:
#: **就是 `subgraphs.MAX_DEPTH`(16),不是另一个数。** 这里的 32 是第二份独立的实现:两处量的是同一件事
#: (「一张图里的子图定义往下能走几层」),`convert` 这一份管采集定义与展开,`subgraphs` 那一份管画布摘要、
#: 应用表单和路径定位。两份值不同时**不会有任何报错**:`subgraphs` 在 16 层停,`convert` 走到 32,
#: 于是 17 层往里的那些定义里,画布摘要看不见、应用表单放不进去、`12:5:3…` 也指不到(ADR 0042 §6 的 16 层、
#: 以及三处节点路径正则的 `{0,16}`,说的都是 16)—— 而转换照样把它们展开发给 ComfyUI。
#: 值取 16 而不是 32,是因为**16 是那个已经被三处实现认下来的上限**(画布摘要、表单、路径判据),
#: 而转换是链路里最下游、该跟着它们走的那一环。
MAX_DEPTH = subgraphs.MAX_DEPTH


def is_api_graph(graph: Any) -> bool:
    """已经是 API 格式了吗(「导出 (API)」出来的那种:节点 id → {class_type, inputs})。"""
    return (
        isinstance(graph, dict)
        and bool(graph)
        and "nodes" not in graph
        and all(isinstance(node, dict) and "class_type" in node for node in graph.values())
    )


def titles_of(api: dict[str, Any]) -> dict[str, str]:
    """节点 id → 界面上的名字(`_meta.title`:用户起的标题,没起就是类名)。转换时写进去,导出的 API 图自己带着。"""
    titles: dict[str, str] = {}
    for node_id, node in api.items():
        meta = node.get("_meta") if isinstance(node.get("_meta"), dict) else {}
        titles[str(node_id)] = str(meta.get("title") or node.get("class_type") or "")
    return titles


def to_api(ui_graph: dict[str, Any], object_info: dict[str, Any], locale: str = "zh") -> dict[str, Any]:
    """UI 图 → API 图。已经是 API 图的原样(拷一份)交回。"""
    if is_api_graph(ui_graph):
        return copy.deepcopy(ui_graph)
    return _Converter(ui_graph, object_info, locale).run()


def widget_values(node: dict[str, Any], object_info: dict[str, Any]) -> dict[str, Any]:
    """一个界面格式节点上各个 widget 的值,按名字 —— 和转成 API 图时同一套认法(`widgets_values` 按定义里 widget 的先后,
    「生成后怎样」那一格跳过,存的值缺了用定义里的缺省值)。这台 ComfyUI 上没有这类节点时只认存下来标着 widget 的那几格。
    诊断(diagnose)、画布摘要(canvas)用它。"""
    scope = _Scope({"nodes": [node]}, (), None)
    values = _Converter({"nodes": [node]}, object_info, "zh")._widget_values(_Node(scope, node), {})
    return {name: value["__value__"] if isinstance(value, dict) and set(value) == {"__value__"} else value
            for name, value in values.items()}


def connectable(output_type: Any, input_type: Any) -> bool:
    """一个输出能不能连到一个输入(LiteGraph 的判法,见 _valid_connection)。"""
    return _valid_connection(output_type, input_type)


def widget_layout(node: dict[str, Any], object_info: dict[str, Any]) -> list[tuple[str, Any, int]]:
    """一个界面格式节点的 widget 在 `widgets_values` 里怎么排:(名字, 定义, 后面多占几格)—— 和转换时同一套(改画布时
    往 `widgets_values` 里写一格、给新节点排一份,见 canvas_edit)。只在前端的那几格(上传按钮、播放器)也在里面。"""
    scope = _Scope({"nodes": [node]}, (), None)
    return _Converter({"nodes": [node]}, object_info, "zh")._widget_specs(_Node(scope, node))


def declared_inputs(spec: dict[str, Any], section: str) -> list[tuple[str, Any]]:
    """节点定义里 `section`(required / optional)这一段的输入,按前端建它们的顺序(有 `input_order` 就按它):(名字, 定义)。"""
    declared = spec.get("input") if isinstance(spec.get("input"), dict) else {}
    order = spec.get("input_order") if isinstance(spec.get("input_order"), dict) else {}
    defs = declared.get(section) if isinstance(declared.get(section), dict) else {}
    names = [one for one in order.get(section) or [] if one in defs]
    return [(name, defs[name]) for name in [*names, *(one for one in defs if one not in names)]]


def fresh_widget_values(layout: list[tuple[str, Any, int]], *, control: str, given: dict[str, Any] | None = None,
                        controls: dict[str, str] | None = None) -> list[Any]:
    """给一个**新建的**节点排一份 `widgets_values`(`layout` 见 widget_layout):`given` 里有的用它,没有的用定义的缺省值;
    「生成后怎样」那一格用 `controls` 里这一格的,没有就是 `control`。"""
    values: list[Any] = []
    for name, definition, extra in layout:
        if name in _FRONTEND_WIDGETS:
            values.append(_FRONTEND_WIDGETS[name])
            continue
        value = (given or {}).get(name)
        if value is None:
            _present, value = _Converter._default(definition)
        values.append(value)
        values += [(controls or {}).get(name) or control] * extra
    return values


# ---------------------------------------------------------------------------
# 一层图:根图,或展开到某个子图节点里的那一份
# ---------------------------------------------------------------------------


def _links(raw: Any) -> dict[Any, tuple[Any, int, Any, int, Any]]:
    """连线 id → (源节点, 源槽, 目标节点, 目标槽, 类型)。数组和对象两种写法都认。"""
    found: dict[Any, tuple[Any, int, Any, int, Any]] = {}
    for link in raw or []:
        if isinstance(link, list) and len(link) >= 5:
            found[link[0]] = (link[1], _slot(link[2]), link[3], _slot(link[4]), link[5] if len(link) > 5 else None)
        elif isinstance(link, dict) and "id" in link:
            found[link["id"]] = (link.get("origin_id"), _slot(link.get("origin_slot")), link.get("target_id"),
                                 _slot(link.get("target_slot")), link.get("type"))
    return found


def _slot(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _same(left: Any, right: Any) -> bool:
    """两个节点 id 是不是同一个(存下来的有的是数字、有的是字符串)。"""
    return left is not None and right is not None and str(left) == str(right)


class _Scope:
    def __init__(self, raw: dict[str, Any], path: tuple[str, ...], instance: "_Node | None") -> None:
        self.nodes: dict[str, dict[str, Any]] = {}
        for node in raw.get("nodes") or []:
            if isinstance(node, dict) and node.get("id") is not None:
                self.nodes[str(node["id"])] = node
        self.links = _links(raw.get("links"))
        self.path = path
        #: 这一层是哪个子图节点展开出来的(根图是 None)
        self.instance = instance
        self.input_node = (raw.get("inputNode") or {}).get("id", _SUBGRAPH_INPUT)
        self.output_node = (raw.get("outputNode") or {}).get("id", _SUBGRAPH_OUTPUT)


class _Node:
    def __init__(self, scope: _Scope, raw: dict[str, Any]) -> None:
        self.scope = scope
        self.raw = raw
        self.id = ":".join((*scope.path, str(raw.get("id"))))
        self.type = str(raw.get("type") or "")
        self.mode = raw.get("mode")

    @property
    def inputs(self) -> list[dict[str, Any]]:
        return [entry for entry in self.raw.get("inputs") or [] if isinstance(entry, dict)]

    @property
    def outputs(self) -> list[dict[str, Any]]:
        return [entry for entry in self.raw.get("outputs") or [] if isinstance(entry, dict)]


def _valid_connection(left: Any, right: Any) -> bool:
    """LiteGraph.isValidConnection:`*` / 空认一切,逗号分开的类型有交集就行。"""
    if left in ("", "*", 0, None) or right in ("", "*", 0, None) or left == right:
        return True
    left_types = {one.strip().lower() for one in str(left).split(",")}
    right_types = {one.strip().lower() for one in str(right).split(",")}
    return bool(left_types & right_types)


def _wrap(value: Any) -> Any:
    """数组在 API 图里表示连线:值本身是数组的 widget 包一层(后端执行时自己拆开)。"""
    return {"__value__": value} if isinstance(value, list) else value


def _own_labels(node: _Node) -> dict[str, str]:
    """画布上这个节点**每一格写着的名字**:输入名 → 那一句(`inputs[].label`)。

    这一格是**界面上改出来的名字**:维护者在 ComfyUI 右侧「Parameters」里直接改那一格的标题(前端的
    `WidgetItem.vue` → `widgetUtil.renameWidget` 写 `input.label`),随工作流一起存下来;节点包自己给了
    `display_name` 时前端也往这里写(见 litegraphService 的 `addInputWidget`)。同一个输入名在不同节点上
    可以是不同的名字,所以它挂在**节点**上,不是挂在节点类上。

    和输入名一模一样的那一句**不是名字,是身份**(真机上存下来的过半都是这种:`MiniMaxH3SigmaShift` 的
    `model` 存的就是 `"model"`):收进来只会让 `mask_expand_pixels` 顶掉「Mask expand pixels」。空白的、不是
    一句字符串的也不收。
    """
    found: dict[str, str] = {}
    for entry in node.inputs:
        name = entry.get("name")
        label = entry.get("label")
        if not isinstance(name, str) or not name or not isinstance(label, str):
            continue
        label = label.strip()
        if label and label != name:
            found[name] = label
    return found


class _Converter:
    def __init__(self, ui_graph: dict[str, Any], object_info: dict[str, Any], locale: str) -> None:
        self.ui = ui_graph
        self.object_info = object_info or {}
        self.locale = locale
        self.definitions: dict[str, dict[str, Any]] = {}
        self._collect_definitions(ui_graph)
        #: 子图节点的执行 id → 它展开出来的那一层
        self.children: dict[str, _Scope] = {}
        self.api: dict[str, Any] = {}

    def _collect_definitions(self, graph: dict[str, Any], depth: int = 0) -> None:
        if depth > MAX_DEPTH:
            return
        for definition in ((graph.get("definitions") or {}).get("subgraphs") or []):
            if isinstance(definition, dict) and definition.get("id"):
                self.definitions.setdefault(str(definition["id"]), definition)
                self._collect_definitions(definition, depth + 1)

    # --- 走一遍 -------------------------------------------------------------

    def run(self) -> dict[str, Any]:
        self._reject_group_nodes()
        self._walk(_Scope(self.ui, (), None), 0)
        # 连到不在图里的节点的输入去掉(前端 graphToPrompt 最后那一步)
        for node in self.api.values():
            inputs = node["inputs"]
            for name in [name for name, value in inputs.items()
                         if isinstance(value, list) and len(value) == 2 and str(value[0]) not in self.api]:
                del inputs[name]
        return self.api

    def _reject_group_nodes(self) -> None:
        """旧式的「组节点」(workflow>名字)已经被子图取代,前端自己也只在载入时把它转成子图。"""
        groups = ((self.ui.get("extra") or {}).get("groupNodes") or {})
        for node in self.ui.get("nodes") or []:
            kind = str((node or {}).get("type") or "") if isinstance(node, dict) else ""
            if kind.startswith(("workflow>", "workflow/")) and (not self.object_info or kind not in self.object_info):
                name = kind.split(">", 1)[-1].split("/", 1)[-1]
                if not groups or name in groups:
                    raise ComfyError(say(
                        self.locale,
                        f"这张工作流用了旧式的「组节点」({name}):请在 ComfyUI 里把它转成子图后再保存",
                        f"This workflow uses a legacy group node ({name}). Convert it to a subgraph in ComfyUI and save again.",
                    ))

    def _walk(self, scope: _Scope, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise ComfyError(say(self.locale, "子图套得太深(或者套了它自己)", "Subgraphs are nested too deeply (or contain themselves)"))
        for raw in scope.nodes.values():
            node = _Node(scope, raw)
            if node.mode in (MODE_NEVER, MODE_BYPASS):
                continue
            if node.type in self.definitions:
                child = self._child(node)
                self._walk(child, depth + 1)
                continue
            if self._frontend_only(node):
                continue
            self.api[node.id] = self._emit(node)

    def _child(self, node: _Node) -> _Scope:
        child = self.children.get(node.id)
        if child is None:
            child = _Scope(self.definitions[node.type], (*node.scope.path, str(node.raw.get("id"))), node)
            self.children[node.id] = child
        return child

    def _frontend_only(self, node: _Node) -> bool:
        return node.type in _FRONTEND_ONLY and node.type not in self.object_info

    # --- 一个节点 -----------------------------------------------------------

    def _emit(self, node: _Node) -> dict[str, Any]:
        controls: dict[str, str] = {}
        resets: list[str] = []
        inputs = self._widget_values(node, controls, resets)
        for entry in node.inputs:
            name = entry.get("name")
            if not name or entry.get("link") is None:
                continue
            resolved = self._resolve_input(node, entry, set())
            if resolved is None:
                continue  # 上游被静音 / 断了:是 widget 的留着它自己的值,是插口的就不连
            if resolved[0] == "value":
                inputs[name] = _wrap(resolved[1])
                if len(resolved) > 2 and resolved[2]:
                    controls[name] = resolved[2]  # PrimitiveNode 自己的「生成后怎样」说了算
            else:
                inputs[name] = [resolved[1], resolved[2]]
        self._complete(node, inputs)
        meta: dict[str, Any] = {"title": str(node.raw.get("title") or node.type)}
        labels = _own_labels(node)
        if labels:
            meta[INPUT_LABELS] = labels
        if controls:
            # 后端不看 _meta;插件据此在没给种子时照工作流的设定办(见 graph.fill)
            meta[CONTROLS] = controls
        if resets:
            #: 哪几格的下拉存的是节点包上一版的值、已经按定义缺省复位(和 ComfyUI 页面的行为一致):
            #: 留在图上是个痕迹,不至于「跑出来的东西和文件里存的不一样」而没人说得清为什么。
            meta[RESET_COMBOS] = resets
        return {"class_type": node.type, "inputs": inputs, "_meta": meta}

    def _widget_specs(self, node: _Node) -> list[tuple[str, Any, int]]:
        """这个节点的 widget,按它们在 `widgets_values` 里的顺序:(名字, 定义, 后面多占几格)。

        顺序**和前端一致**:定义里声明的格子按定义顺序,其中 V3 模板(`COMFY_DYNAMICCOMBO_V3` /
        `COMFY_AUTOGROW_V3`)展开出来的子输入**紧跟在模板那一格后面**(名字前缀 `模板名.`),
        定义里没有、文件里却标着 widget 的(动态加出来的)排在最后。

        此前子输入被排到最后,于是模板之后的值整体错位(真机:TextGenerate 的 sampling_mode.temperature
        顶掉了 thinking,mtp 拿到了 top_p 的 0.95)。
        """
        marked = [str(entry.get("name")) for entry in node.inputs if "widget" in entry and entry.get("name")]
        spec = self.object_info.get(node.type)
        if not isinstance(spec, dict):
            # 这台 ComfyUI 上没有这个节点(自定义节点没装):只能信存下来的 widget 标记,提交时 ComfyUI 会说它缺什么
            types = {str(entry.get("name")): entry.get("type") for entry in node.inputs}
            return [(name, None, 1 if types.get(name) == "INT" and name in _LEGACY_SEEDS else 0) for name in marked]
        found: list[tuple[str, Any, int]] = []
        seen: set[str] = set()

        def add(name: str, definition: Any) -> None:
            found.append((name, definition, self._extra_slots(name, definition) if definition is not None else 0))
            seen.add(name)

        for section in ("required", "optional"):
            inputs = declared_inputs(spec, section)
            for name, definition in inputs:
                dynamic = isinstance(definition, list) and bool(definition) and definition[0] == _V3_DYNAMIC
                if name in marked or dynamic or self._is_widget(definition):
                    add(name, definition)
                    #: 这一格是模板时,紧跟它后面、以 `名字.` 开头的标记就是它这次展开出来的子输入。
                    children = self._v3_children(marked, name)
                    if dynamic and not children:
                        #: 文件里没标(新版前端存的图不标):按 `widgets_values` 里这一格**选中的那一项**展开 ——
                        #: 「Set Reference Multi Latent」的 resolution 选 resize 就多一格 megapixels(官方模板,真机)。
                        children = self._dynamic_children(node, name, definition, found)
                    for sub in children:
                        if sub not in seen:
                            add(sub, self._definition_of(node.type, sub))
            if section == "required":
                if node.type in _AUDIO_UI_CLASSES:
                    add("audioUI", None)
                if any(self._uploads(definition) for _name, definition in inputs):
                    add("upload", None)
        # 定义里没有、存下来却标着 widget 的(动态加出来的输入):按文件顺序排在最后
        for name in marked:
            if name not in seen:
                add(name, None)
        return found

    def _dynamic_children(self, node: _Node, base: str, definition: Any, found: list[tuple[str, Any, int]]) -> list[str]:
        """动态下拉 `base` 这次选中的那一项展开出来的子输入(`base.子名`,按选项里声明的先后)。选中的是哪一项,
        看它这一格存着的值(按位置存时,前面已经排好的格子各占 1 + 多占的格数);读不到就当没有子输入。"""
        _present, chosen = stored_widgets.read(node.raw, base, sum(1 + extra for _name, _definition, extra in found) - 1)
        for option in self._options(definition).get("options") or []:
            if isinstance(option, dict) and option.get("key") == chosen:
                inputs = option.get("inputs") or {}
                names = [*(inputs.get("required") or {}), *(inputs.get("optional") or {})]
                return [f"{base}.{one}" for one in names]
        return []

    @staticmethod
    def _v3_children(marked: list[str], base: str) -> list[str]:
        """文件里紧跟在 `base` 之后、名字是 `base.子名` 的那几格 —— V3 模板这次展开出来的子输入。"""
        children: list[str] = []
        if base not in marked:
            return children
        prefix = f"{base}."
        for name in marked[marked.index(base) + 1:]:
            if not name.startswith(prefix):
                break
            children.append(name)
        return children

    def _definition_of(self, node_type: str, name: str) -> Any:
        """一个 widget 名字在这台 ComfyUI 上的定义:顶层声明里的,或者 V3 模板展开出来的。

        `sampling_mode.temperature` 这种在顶层声明里找不到 —— 它在 `sampling_mode` 那一格
        的选项里。认不出来就当它已经不存在了(节点包删掉过这个格子):那个值要**跳过**,
        不能让后面的值往前挤一格。
        """
        spec = self.object_info.get(node_type)
        declared = (spec or {}).get("input") if isinstance(spec, dict) else None
        if not isinstance(declared, dict):
            return None
        for section in ("required", "optional"):
            defs = declared.get(section) or {}
            if isinstance(defs, dict) and name in defs:
                return defs[name]
        base, _, rest = name.partition(".")
        if not rest:
            return None
        base_definition = None
        for section in ("required", "optional"):
            defs = declared.get(section) or {}
            if isinstance(defs, dict) and base in defs:
                base_definition = defs[base]
                break
        kind = base_definition[0] if isinstance(base_definition, list) and base_definition else None
        options = self._options(base_definition)
        if kind == _V3_DYNAMIC:
            for option in options.get("options") or []:
                found = ((option.get("inputs") or {}).get("required") or {})
                found.update((option.get("inputs") or {}).get("optional") or {})
                if rest in found:
                    return found[rest]
            return None
        if kind == AUTOGROW_TYPE:
            template = ((options.get("template") or {}).get("input") or {})
            merged = {**(template.get("required") or {}), **(template.get("optional") or {})}
            return merged.get(rest)
        return None

    @staticmethod
    def _options(definition: Any) -> dict[str, Any]:
        if isinstance(definition, list) and len(definition) > 1 and isinstance(definition[1], dict):
            return definition[1]
        return {}

    def _is_widget(self, definition: Any) -> bool:
        if not isinstance(definition, list) or not definition:
            return False
        options = self._options(definition)
        if options.get("forceInput"):
            return False
        kind = options.get("widgetType") or definition[0]
        return isinstance(kind, list) or kind in WIDGET_TYPES

    def _uploads(self, definition: Any) -> bool:
        options = self._options(definition)
        return any(options.get(flag) for flag in _UPLOAD_BUTTON_OPTIONS) or bool(options.get(_AUDIO_UPLOAD))

    @staticmethod
    def _v2_combo_options(definition: Any) -> list[Any] | None:
        """**新版下拉**的选项(`["COMBO", {"options": [...]}]`)。老式的(`[["a.safetensors", ...]]`)返回 None ——
        两者不能一样对待(见 _restore_stale_combo)。"""
        if not isinstance(definition, list) or len(definition) < 2 or definition[0] != "COMBO":
            return None
        if not isinstance(definition[1], dict):
            return None
        options = definition[1].get("options")
        return options if isinstance(options, list) else None

    def _restore_stale_combo(self, definition: Any, value: Any) -> tuple[Any, bool]:
        """**新版下拉**里存的值已经不在选项里了:按节点定义里的缺省值复位。

        这种值原样交出去,ComfyUI 必回 `Value not in list`、整张图一步都不跑。它多半是节点包换代留下的:
        上一版的占位符(真机 2026-10-11),或者**连类型都不对**的值 —— 「MOSS + Krea2 动漫串联」里 `TextGenerateV2`
        的 `mtp` 存着数字 `0`,选项却是 `"auto"` / `"off"` / `"2"` …(真机 2026-12-15)。所以字符串、数字、布尔一视同仁。

        只差类型的(存着 `2`、选项是 `"2"`)说的就是那一项,换成选项自己的写法,不算复位。
        多选下拉的值是一张表,不归这里管。**老式列表下拉**(模型文件那种)也不动:换一个模型就是另一件事了,
        缺哪个文件由 run.preflight 在提交前说清。

        页面自己的做法随前端版本变过:2026-10-11 的真机会在渲染后换回缺省值,1.59.6 则原样提交、照样报错。
        我们不跟着它摇摆 —— 复位过哪几格记进 `_meta`(RESET_COMBOS),由 run.resets_note 说给用户。

        返回 (值, 是否复位过)。
        """
        options = self._v2_combo_options(definition)
        if not options or not isinstance(value, (str, int, float)) or value in options:
            return value, False
        same_text = next((one for one in options if str(one) == str(value)), None)
        if same_text is not None:
            return same_text, False
        default = self._options(definition).get("default")
        return (default if default in options else options[0]), True

    def _extra_slots(self, name: str, definition: Any) -> int:
        """「生成后怎样」那一格:显式写了就照它,INT 的 seed / noise_seed 没写也有(老规矩)。"""
        options = self._options(definition)
        control = options.get("control_after_generate")
        if control is None:
            kind = definition[0] if isinstance(definition, list) and definition else None
            return 1 if kind == "INT" and name in _LEGACY_SEEDS else 0
        return 1 if control else 0

    @staticmethod
    def _default(definition: Any) -> tuple[bool, Any]:
        """这一格在定义里写着的缺省值是什么:(有没有, 值)。

        四种写法,从前到后:

        1. 显式写了 `"default"`(`{"default": 1024, ...}`);
        2. 老式下拉:定义的第 0 位**就是**选项表(`[["a.safetensors", "b.safetensors"], {...}]`),第一个选项;
        3. 新式下拉 `["COMBO", {"options": [...]}]`,第一个选项;
        4. **只声明成 widget、连缺省值都没给**(`["IMAGECOMPARE", {"socketless": true}]`):前端照样给这一格建控件、
           `widget.options.serialize` 照样是 `true`,于是它每次提交都带着一个值 —— 可那个值是 widget 实现里写死的,
           `object_info` 里查不到。给它一个按类型的「空」(见 `_EMPTY_WIDGET`),总比交一张少一格的图强:
           服务端对认不出的类型不做类型检查,而这一格本来就是界面上的状态。

        **模板不是格子**:`COMFY_DYNAMICCOMBO_V3` 的 `options` 是「选项对象」的列表(每个对象里才是它的子输入),
        拿 `options[0]` 当缺省值会把一个 dict 塞进图里 —— 这里绕开它们(它们的具体输入是 `名字.子名`)。
        """
        if not isinstance(definition, list) or not definition:
            return False, None
        if is_template(definition):
            return False, None
        options = _Converter._options(definition)
        if "default" in options:
            return True, options["default"]
        choices = definition[0] if isinstance(definition[0], list) else options.get("options")
        if isinstance(choices, list) and choices:
            return True, choices[0]
        if options.get("socketless") and isinstance(definition[0], str):
            return True, _EMPTY_WIDGET.get(definition[0], "")
        return False, None

    def _complete(self, node: _Node, inputs: dict[str, Any]) -> None:
        """**定义里写 required 的,交出去就得有这一格。**这里把它补齐(就地改 `inputs`)。

        为什么会有缺的:一张图交出去的值只有两个来源 —— `widgets_values` 里存着的、和连上的线。可 ComfyUI 的
        前端有的格子**根本不往文件里存**:`compare_view` 的 widget 是 `options.serialize = true`(每次都进 API 图)
        配 `serialize = false`(从不写进工作流文件),于是文件里 `widgets_values` 是空的、这一格又没有插口可连,
        我们读文件就永远读不到它 —— 交出去的图少一格,ComfyUI 到 `/prompt` 才回一句
        「#3 Required input is missing: compare_view」(真机 8120,2026-10-12)。节点包升级后新加的格子同理。

        **这不是按白名单重建 `inputs`**:`inputs` 里已有的(存下来的 widget 值、连上的线、上游传下来的值)一个都不动,
        这里只**补**定义里写了 required、而上面那两条路都没给出来的格子;补不出缺省值的原样留着,
        由 `graph.missing_required` 在提交之前说清是哪个节点哪一格(见 run.required_inputs),不让 ComfyUI 跑到一半才拒。

        `hidden` 不看:那几格(`prompt`、`extra_pnginfo`、`unique_id`……)是服务端自己塞的,图上带着反而多余。
        """
        spec = self.object_info.get(node.type)
        declared = (spec.get("input") if isinstance(spec, dict) else None) or {}
        required = declared.get("required") if isinstance(declared, dict) else None
        if not isinstance(required, dict):
            return
        for name, definition in required.items():
            if name in inputs or is_template(definition):
                continue
            present, value = self._default(definition)
            if present:
                inputs[name] = _wrap(value)

    def _widget_values(self, node: _Node, controls: dict[str, str],
                       resets: list[str] | None = None) -> dict[str, Any]:
        """widget 的值;顺手把「生成后怎样」那一格(randomize / fixed / …)记进 `controls`。"""
        values: dict[str, Any] = {}
        index = 0
        specs = self._widget_specs(node)
        in_file = {str(entry.get("name")) for entry in node.inputs if "widget" in entry}
        for name, definition, extra in specs:
            present, value = stored_widgets.read(node.raw, name, index)
            if extra:
                _present, control = stored_widgets.read(node.raw, _CONTROL_WIDGET, index + 1)
                if isinstance(control, str):
                    controls[name] = control
            index += 1 + extra
            if name in _FRONTEND_WIDGETS:
                continue
            if not present or value is None:
                # 定义后来多了一个输入(节点升级过):前端载入时给它的是缺省值
                present, value = self._default(definition)
                if not present:
                    continue
            value, restored = self._restore_stale_combo(definition, value)
            if restored and resets is not None:
                resets.append(name)
            values[name] = _wrap(value)
        #: 定义里有、文件里没有的(节点包新加了一格):它不是这些值里的一个,用定义里的缺省值 ——
        #: 此前按位置硬走,新加的格子会顶掉下一个值(和上面 V3 那张错位是同一类)。文件自己标着的
        #: 格子(哪怕当前定义里查不到,如 API 里有值的 V3 子输入)照旧算数:它才是这些值的作者。
        for name, definition, _extra in self._widget_specs(node):
            if not in_file or name in in_file or name in values or name in _FRONTEND_WIDGETS:
                continue
            present, value = self._default(definition)
            if present:
                values[name] = _wrap(value)
        return values

    # --- 顺着连线找到真正的上游 ----------------------------------------------

    def _resolve_input(self, node: _Node, entry: dict[str, Any], visited: set[tuple[str, str, int]],
                       wanted: Any = None) -> tuple | None:
        """一个输入接到哪儿:("link", 执行 id, 槽位) / ("value", 值) / None(没接上)。"""
        link = node.scope.links.get(entry.get("link"))
        if link is None:
            return None
        origin, origin_slot = link[0], link[1]
        wanted = wanted if wanted is not None else (entry.get("type") or link[4])
        scope = node.scope
        if scope.instance is not None and _same(origin, scope.input_node):
            return self._from_subgraph_input(scope.instance, origin_slot, visited)
        source = scope.nodes.get(str(origin))
        if source is None:
            return None
        return self._resolve_output(_Node(scope, source), origin_slot, wanted, visited)

    def _from_subgraph_input(self, instance: _Node, slot: int, visited: set) -> tuple | None:
        """子图里接在输入口第 `slot` 格(子图定义的 `inputs` 里的第几个)上的:外面连了线就顺着外面走,没连就用子图节点上
        那一格(提升出来的 widget)的值。

        子图节点自己的 `inputs` **按名字找、不按下标**:前端导出的图(`graphToPrompt` 的 workflow —— 工作台导出的画布、
        「导出」的 JSON、PNG 里带的)会把没连线、没起名的 widget 输入口删掉(前端的 compressWidgetInputSlots),下标就
        对不上了 —— 此前按下标取,取不到就落回子图里那个节点自己存的旧值:MiniMax H3 那张选的 UNET 是
        minimaxH3INT8INT4_fl2vaINT8Pruned,缺失项却报模板默认的 minimax_h3_fl2va_pruned_int8_convrot。
        `widgets_values` 不压,按子图定义里**是 widget 的那几格**排:子图节点上标着 widget 的,或者被删掉了的(被删的只会是
        没连线的 widget)。"""
        definition = self.definitions.get(instance.type) or {}
        declared = [one for one in definition.get("inputs") or [] if isinstance(one, dict)]
        if slot >= len(declared):
            return None
        name = declared[slot].get("name")
        entries = {one.get("name"): one for one in instance.inputs if one.get("name")}
        entry = entries.get(name)
        if entry is not None and entry.get("link") is not None:
            return self._resolve_input(instance, entry, visited)
        if entry is not None and "widget" not in entry:
            return None  # 是插口,外面没连
        promoted = subgraphs.promoted_names(instance.raw, definition)
        _present, value = stored_widgets.read(instance.raw, name, promoted.index(name) if name in promoted else -1)
        return None if value is None else ("value", value)  # 没存值:用子图里那个节点自己的 widget 值

    def _resolve_output(self, node: _Node, slot: int, wanted: Any, visited: set) -> tuple | None:
        key = (node.id, "out", slot)
        if key in visited:
            return None  # 绕成了环(坏文件):当没接上
        visited.add(key)
        if node.mode == MODE_NEVER:
            return None
        if node.mode == MODE_BYPASS:
            index = self._bypass_input(node, slot, wanted)
            # 前端在这里不带类型往上找:按旁路节点那个输入自己的类型
            return None if index < 0 else self._resolve_input(node, node.inputs[index], visited)
        if node.type in self.definitions:
            return self._from_subgraph_output(node, slot, wanted, visited)
        if self._frontend_only(node):
            return self._through_frontend_node(node, slot, wanted, visited)
        return ("link", node.id, slot)

    def _from_subgraph_output(self, node: _Node, slot: int, wanted: Any, visited: set) -> tuple | None:
        child = self._child(node)
        for origin, origin_slot, target, target_slot, _ in child.links.values():
            if _same(target, child.output_node) and target_slot == slot:
                if _same(origin, child.input_node):
                    return self._from_subgraph_input(node, origin_slot, visited)
                inner = child.nodes.get(str(origin))
                return None if inner is None else self._resolve_output(_Node(child, inner), origin_slot, wanted, visited)
        return None

    def _through_frontend_node(self, node: _Node, slot: int, wanted: Any, visited: set) -> tuple | None:
        if node.type == _PRIMITIVE:
            # PrimitiveNode 在提交前把自己的值写进下游那一格(applyToGraph);第二格是它的「生成后怎样」
            stored = stored_widgets.in_order(node.raw)
            if not stored or stored[0] is None:
                return None
            control = stored[1] if len(stored) > 1 and isinstance(stored[1], str) else ""
            return ("value", stored[0], control)
        source: _Node | None = node
        if node.type == _GET:
            source = self._set_node(node)
        if source is None:
            return None
        if source.type in _REROUTES or source.type == _SET:
            entries = source.inputs
            return self._resolve_input(source, entries[0], visited, wanted) if entries else None
        return None  # 别的前端节点(注释、rgthree 的开关)没有能往下流的东西

    @staticmethod
    def _set_node(node: _Node) -> _Node | None:
        """KJNodes 的 GetNode:同一层里标着同一个名字的 SetNode。"""
        name = next(iter(stored_widgets.in_order(node.raw)), None)
        if not name:
            return None
        for raw in node.scope.nodes.values():
            if raw.get("type") == _SET and next(iter(stored_widgets.in_order(raw)), None) == name:
                return _Node(node.scope, raw)
        return None

    @staticmethod
    def _bypass_input(node: _Node, slot: int, wanted: Any) -> int:
        """旁路节点的第 `slot` 个输出直通到哪个输入(ExecutableNodeDTO._getBypassSlotIndex)。"""
        inputs, outputs = node.inputs, node.outputs
        if not inputs:
            return -1
        if wanted in ("*", "", None):
            return slot if len(inputs) > slot else 0
        output_type = outputs[slot].get("type") if slot < len(outputs) else None
        if slot < len(inputs):
            opposite = inputs[slot].get("type")
            if _valid_connection(opposite, output_type) and _valid_connection(opposite, wanted):
                return slot
        for index, entry in enumerate(inputs):
            if entry.get("type") == wanted:
                return index
        for index, entry in enumerate(inputs):
            if _valid_connection(entry.get("type"), output_type) and _valid_connection(entry.get("type"), wanted):
                return index
        return -1
