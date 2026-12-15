"""在 ComfyUI 上跑一张图:传素材、提交、看进度、能取消、能接着等、取回产出。

两条路共用这里:**替宿主做一次生成**(`generate`,见 docs/PLUGIN_MANIFEST 的「替宿主做生成」)和
**跑一张工作流**(每张工作流自己的工具,见 tooling.py)。这一侧只做三件宿主做不了的事:

- **说出进度**:WebSocket 上的真实进度(哪个节点、第几步),连不上就退回轮询 `/history` / `/queue`;
- **停下远端**:宿主建了取消文件,就把这一个任务从 ComfyUI 里停掉 —— 在跑的 `/interrupt`,
  在排队的从队列里删掉。不去停的话,ComfyUI 会把它跑完,占着显卡,而结果没人要;
- **交回回执**:提交拿到 `prompt_id` 就交给宿主,宿主落库。后端重启后带着它再来,这里接着等,不再提交。

宿主还可以带着**工作台画布上现在这张图**来(`graph`,ADR 0038 §6):不从文件读、直接提交,`client_id` 用前端的那个
(画布上照常亮起正在跑的节点),`extra_pnginfo.workflow` 带上界面格式(产出拖回 ComfyUI 有布局);只按历史轮询跟到完成,
不另开 WebSocket 去抢那个 `client_id`(ComfyUI 一个 `client_id` 只留一条连接,后连的会把画布那条挤掉)。
"""

from __future__ import annotations

import json
import os
import random
import re
import time
import uuid
from pathlib import Path
from typing import Any, Callable, NamedTuple

import convert
import graph
import known_failures
import models
from comfy_http import Comfy, ComfyUnreachable
from lines import ComfyError, say
from ws import WebSocket, WebSocketClosed

#: 轮询的节奏。WebSocket 在的时候它只是保险(几秒没消息就看一眼 /history)。
POLL_SECONDS = 1.0
QUIET_SECONDS = 5.0

Emit = Callable[[dict[str, Any]], None]


def cancelled() -> bool:
    path = os.environ.get("MOSAEL_PLUGIN_CANCEL_FILE", "")
    return bool(path) and os.path.exists(path)


def progress(emit: Emit, fraction: float, message: str) -> None:
    emit({"event": "progress", "progress": round(max(0.0, min(0.95, fraction)), 4), "message": message})


_SIZE_TEXT = re.compile(r"^\s*(\d+)\s*[x×*]\s*(\d+)\s*$", re.IGNORECASE)


def _size(value: Any) -> tuple[int, int] | None:
    """「宽x高」(`768x1024`、`768 × 1024`、`768*1024` 都认)→ 每边取整到 8 的倍数(graph.snap_side)。"""
    found = _SIZE_TEXT.match(str(value or ""))
    if not found:
        return None
    return graph.snap_side(found.group(1)), graph.snap_side(found.group(2))


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def values_from(prompt: Any, negative: Any, parameters: dict[str, Any], defaults: dict[str, Any], *,
                keep_seed: bool = False) -> dict[str, Any]:
    """宿主主控件的那几样。**只放给了的**(和占位符的默认值)—— 没选尺寸就不改这张图的尺寸。

    提示词、反向提示词空着是「没写」:用这张图自己存着的那句(内置文生图由占位符的默认值兜底),
    不是把它清成空串 —— 宿主对没填的反向提示词发的就是空串。
    """
    values: dict[str, Any] = dict(defaults)
    for key, text in (("prompt", prompt), ("negative", negative)):
        if isinstance(text, str) and text.strip():
            values[key] = text
    # 种子:用户没给就每次随机 —— 通过 API 提交时同一个种子会得到同一张图(ComfyUI 还会整张命中缓存),
    # 而界面上的「每次生成后随机」只是 ComfyUI 前端的行为,API 那一侧没有。`keep_seed` 时留着图里存的。
    seed = parameters.get("seed")
    if _number(seed):
        values["seed"] = int(seed)
    elif not keep_seed:
        values["seed"] = random.randint(0, 2**31 - 1)
    size = _size(parameters.get("size"))
    if size:
        values["width"], values["height"] = size
    for key in ("width", "height"):
        if _number(parameters.get(key)):
            values[key] = graph.snap_side(parameters[key])
    if _number(parameters.get("steps")):
        values["steps"] = parameters["steps"]
    return values


def runs_from(parameters: dict[str, Any]) -> int:
    """「张数」= 跑几遍(见 graph.counts_runs):没给是一遍,最多 graph.MAX_RUNS 遍。"""
    runs = parameters.get("num_images")
    return min(max(int(runs), 1), graph.MAX_RUNS) if _number(runs) else 1


def overrides_from(parameters: dict[str, Any]) -> dict[str, Any]:
    """参数表里动过的那些(`<节点 id>.<输入名>`)。宿主词汇的键(seed / size …)不在这里。"""
    return {key: value for key, value in (parameters or {}).items() if "." in key}


def upload(comfy: Comfy, inputs: list[dict[str, str]]) -> dict[str, list[str]]:
    """把输入素材传上去,按角色记下 ComfyUI 那边的名字(读素材的节点填的就是它)。"""
    uploaded: dict[str, list[str]] = {}
    for item in inputs:
        source = Path(item["path"])
        name = f"mosael-{uuid.uuid4().hex[:8]}-{_safe_name(source.name)}"
        uploaded.setdefault(item["role"], []).append(comfy.upload_image(source, name))
    return uploaded


def _safe_name(name: str) -> str:
    """ComfyUI 的 input 目录里的文件名:去掉路径分隔、控制字符和引号(它要放进 multipart 头里的
    `filename="…"`),留后缀。"""
    cleaned = re.sub(r"[\\/\x00-\x1f\"]+", "_", name).strip() or "input"
    return cleaned[-80:]


#: 加载节点读的模型文件:输入名以 `_name` 结尾(ckpt_name、lora_name、unet_name、vae_name、clip_name、model_name …)、
#: 值带着这几种后缀。值不在 ComfyUI 给的可选值里,就是那台机器上没有这个文件。
_MODEL_SUFFIXES = (".safetensors", ".ckpt", ".pt", ".pth", ".bin", ".gguf", ".sft", ".onnx")
#: 一句话里最多点几个名字(一张大图缺十几个节点时,后面的用「等 n 个」带过)。
_MAX_NAMED = 8


def _options(definition: Any) -> list[str] | None:
    """一个下拉的可选值;**不是下拉**(STRING 这类)是 None。空的下拉是 `[]` —— 那个目录里一个文件都没有(刚装的 ComfyUI
    的 upscale_models),选了什么都没有,不是「不判」。"""
    if not isinstance(definition, list) or not definition:
        return None
    if isinstance(definition[0], list):
        return [str(one) for one in definition[0]]
    extra = definition[1] if len(definition) > 1 and isinstance(definition[1], dict) else {}
    return [str(one) for one in extra.get("options") or []] if definition[0] == "COMBO" else None


def _same_file(name: str) -> str:
    """模型文件名比较时不分 / 和 \\(Windows 上的 ComfyUI 列子目录用反斜杠,别处存的工作流用斜杠)。"""
    return name.replace("\\", "/")


def missing(prompt: dict[str, Any], object_info: dict[str, Any],
            targets: list[str] | None = None) -> tuple[list[str], list[str], list[str]]:
    """这张图要、而这台 ComfyUI 上没有 / 已经对不上的东西:

    (没装的节点类型, 「模型文件(#节点 类型 · 输入名)」, 「下拉里没有的值(#节点 类型 · 输入名)」)。

    **两类口径不同,和 ComfyUI 一致**:没装的节点按**整张图**查 —— 图里任何一个它不认识的节点类型,ComfyUI 都整单拒;
    模型文件和下拉里的值只按**会执行的那部分**查(`graph.executed`)—— 走不到输出的节点 ComfyUI 不核它的输入。

    第三类是**存的图和当前的节点对不上**:节点包更新过之后,下拉的选项会变(占位符改个词、选项多一个少一个),
    而工作流里存的是当初那个字符串 —— ComfyUI 到提交时才回一句「Value not in list: prefix: 'X' not in [...]」,
    看着像它自己自相矛盾(那串字明明在列表里),其实列表里的是**另一个**字符串。在这里说清楚。
    """
    nodes: list[str] = []
    files: list[str] = []
    stale: list[str] = []
    #: 读素材的节点的槽位不看「值在不在下拉里」:那几格是插件自己写上上传回来的文件名的,下拉是服务器目录里的文件。
    loaders = graph.loader_inputs(prompt, object_info)
    for node_id in sorted(prompt, key=graph._node_order):  # noqa: SLF001 — 同一个插件里的模块
        class_type = str(prompt[node_id].get("class_type", ""))
        if class_type not in object_info and class_type not in nodes:
            nodes.append(class_type)
    executed = graph.executed(prompt, object_info, targets)
    for node_id in sorted(executed, key=graph._node_order):  # noqa: SLF001
        node = executed[node_id]
        class_type = str(node.get("class_type", ""))
        if class_type not in object_info:
            continue
        defs = graph._input_defs(object_info, class_type)  # noqa: SLF001
        for name, value in (node.get("inputs") or {}).items():
            if (str(node_id), name) in loaders:
                continue
            choices = _options(defs.get(name))
            if choices is None:
                continue
            if not isinstance(value, str):
                continue
            normalized = {_same_file(one) for one in choices}
            if value in choices or _same_file(value) in normalized:
                continue
            #: 模型文件名那条单独说(它有自己的去处:放进模型目录或换一个)—— 已经在 files 里的不重复报。
            marker = f"#{node_id} {class_type} · {name}"
            if name.endswith("_name") and value.lower().endswith(_MODEL_SUFFIXES):
                files.append(f"「{value}」({marker})")
                continue
            stale.append(f"「{value}」({marker})")
    return nodes, files, stale


def _named(names: list[str], sep: str) -> str:
    shown = sep.join(names[:_MAX_NAMED])
    return shown if len(names) <= _MAX_NAMED else f"{shown}{sep}… ({len(names)})"


def preflight(prompt: dict[str, Any], object_info: dict[str, Any], locale: str,
              targets: list[str] | None = None) -> None:
    """提交之前看一眼:这张图要的节点、模型文件这台 ComfyUI 上有没有。缺的**一次说全**,什么都不排上。

    ComfyUI 自己每次只说第一个没装的节点(「Node 'X' not found. The custom node may not be installed.」),装好一个才知道
    下一个;缺模型文件时回一句英文的「Value not in list」,有的加载节点还要执行到它才说找不到。不知道节点定义
    (object_info 拿不到)就不判,交给 ComfyUI 去说。

    必填输入那一关**不在这里**:这张图后面还要接上传回来的素材(`graph.wire_inputs` 把文件名写进读图节点那一格),
    现在判会把「等一下就有值」的格子误报成缺 —— 那一关在接线之后、POST 出去之前(见 required_inputs)。"""
    if not object_info:
        return
    nodes, files, stale = missing(prompt, object_info, targets)
    zh: list[str] = []
    en: list[str] = []
    if nodes:
        zh.append(f"这台 ComfyUI 没装这张工作流用到的节点:{_named(nodes, '、')}。它们多半来自没装的自定义节点包 —— 在 ComfyUI "
                  "的 Manager 里「安装缺失的节点」、重启 ComfyUI 再试。")
        en.append(f"This ComfyUI doesn't have the nodes this workflow uses: {_named(nodes, ', ')}. They most likely come from "
                  "custom node packs that aren't installed; install them from ComfyUI Manager (Install Missing Custom Nodes), "
                  "restart ComfyUI and try again.")
    if files:
        zh.append(f"这台 ComfyUI 上没有这张工作流要的模型文件:{_named(files, '、')}。把文件放进 ComfyUI 对应的模型目录,"
                  "或者在参数里换成已有的文件再试。")
        en.append(f"This ComfyUI doesn't have the model files this workflow needs: {_named(files, ', ')}. Put them in the "
                  "matching ComfyUI models folder, or pick a file it has in the parameters, and try again.")
    if stale:
        zh.append(f"这张工作流里有几格存的还是**旧值**,现在这台 ComfyUI 的下拉里没有它:{_named(stale, '、')}。"
                  "节点包更新过之后选项会变(占位符改个词也算),而存下来的是当初那个字符串。"
                  "打开这张工作流、把这几格重选一次再保存,或者在参数里换一个它现在有的值。")
        en.append("Some stored values in this workflow are no longer among this ComfyUI's options: "
                  f"{_named(stale, ', ')}. A node pack update changes the option strings (even a reworded placeholder), "
                  "while the workflow keeps the old one. Open the workflow, re-pick those fields, and save it — "
                  "or set a value it currently offers in the parameters.")
    if zh:
        raise ComfyError(say(locale, "".join(zh), " ".join(en)))


def required_inputs(prompt: dict[str, Any], object_info: dict[str, Any], locale: str,
                    targets: list[str] | None = None) -> None:
    """这张图该带的必填输入带齐了吗;缺的现在就说,别交给 ComfyUI 去拒(见 `graph.missing_required`)。

    ComfyUI 只在 `/prompt` 回一句英文的「Required input is missing: compare_view」—— 看不出是哪个节点上的哪一格,
    而走到那一步我们的活已经干完了(读工作流、取 object_info、传素材;真机 8120 上这一趟 7.8 秒)。
    真机那次是「快速去水印」的 3 号 ImageCompare:`compare_view` 前端是每次提交都带、却**从不写进工作流文件**的
    一格(见 convert._complete),不补就会少。"""
    if not object_info:
        return
    #: 只核 ComfyUI 会执行的那部分(`graph.executed`):走不到输出的半截节点它不核,这里也不该拦。
    missing_required = graph.missing_required(graph.executed(prompt, object_info, targets), object_info)
    if not missing_required:
        return
    listed = _named(missing_required, "、")
    english = _named(missing_required, ", ")
    raise ComfyError(say(
        locale,
        f"这张工作流有几格**必填输入**既没有值、也没有连线:{listed}。"
        "交上去 ComfyUI 会直接拒掉(「Required input is missing」),所以没有排上。"
        "多半是这张图的文件里没存下那一格的值(有些控件每次提交都带、却不写进工作流文件),"
        "在 ComfyUI 里打开它、把这几格填上(或者接上线)再保存;也可以换一张工作流。",
        f"Some required inputs of this workflow have neither a value nor a link: {english}. "
        "ComfyUI would reject the prompt outright (\"Required input is missing\"), so nothing was queued. "
        "The workflow file often doesn't store a value for those fields (some widgets are sent with every prompt "
        "but never written to the file). Open the workflow in ComfyUI, fill those fields in (or wire them up) and "
        "save — or pick another workflow."))


#: 提交撞上断连时最多发几遍。
SUBMIT_ATTEMPTS = 3


def _arrived(comfy: Comfy, prompt_id: str) -> bool:
    """这个任务到 ComfyUI 了吗。没等到回答不等于没收到:先问,不重复提交。"""
    running, pending = comfy.queue()
    return prompt_id in running or prompt_id in pending or bool(comfy.history(prompt_id))


def _post_prompt(comfy: Comfy, body: dict[str, Any]) -> Any:
    for attempt in range(1, SUBMIT_ATTEMPTS + 1):
        try:
            return comfy.post("/prompt", body)
        except ComfyUnreachable:
            if not comfy.rides_out_drops or attempt == SUBMIT_ATTEMPTS:
                raise
        if _arrived(comfy, body["prompt_id"]):
            return {"prompt_id": body["prompt_id"]}
    raise AssertionError("unreachable")


def submit(comfy: Comfy, prompt: dict[str, Any], client_id: str, locale: str,
           extra_data: dict[str, Any] | None = None, targets: list[str] | None = None) -> str:
    #: 任务号我们定:断连之后才问得出「刚才那一张到了没有」。
    body: dict[str, Any] = {"prompt": prompt, "client_id": client_id, "prompt_id": str(uuid.uuid4())}
    if extra_data:
        body["extra_data"] = extra_data
    if targets:
        body["partial_execution_targets"] = targets
    try:
        answer = _post_prompt(comfy, body)
    except ComfyError as exc:
        if exc.status == 400:
            try:
                detail = json.loads(exc.body or "{}")
            except ValueError:
                detail = None
            if not isinstance(detail, dict):
                raise ComfyError(say(locale, f"ComfyUI 拒绝了这张工作流:{exc.body}",
                                     f"ComfyUI rejected the workflow: {exc.body}")) from exc
            raise _rejected(detail, locale) from exc
        raise
    prompt_id = str((answer or {}).get("prompt_id") or "")
    if not prompt_id:
        raise ComfyError(say(locale, "ComfyUI 没有交回任务号", "ComfyUI did not return a prompt id"))
    if (answer or {}).get("node_errors"):
        # 一部分输出节点校验不过时 ComfyUI 照样排上,只跑过了的那几个:缺了 checkpoint 的出图那一路不跑,一个只预览
        # 参考图的节点照跑 —— 交回来的就成了那张预览。这张图没有按它本来的样子跑:说出原因,把排上的撤掉。
        stop(comfy, prompt_id)
        raise _rejected({"node_errors": answer["node_errors"]}, locale)
    return prompt_id


def _rejected(detail: dict[str, Any], locale: str) -> ComfyError:
    """ComfyUI 的校验错误 → 一个 `ComfyError`:主句是给人看的中文 / 英文(带节点号),原话进失败卡的「详情」,
    认得出的三类带上「原因 + 怎么修」(见 graph.validation_hint / known_failures)。"""
    summary = say(locale, graph.validation_errors(detail, "zh"), graph.validation_errors(detail, "en"))
    hint = graph.validation_hint(detail)
    return ComfyError(summary, failure={"remote": "failed", "summary": summary.texts,
                                        "detail": graph.validation_detail(detail),
                                        **({"hint": hint} if hint else {})})


def stop(comfy: Comfy, prompt_id: str) -> None:
    """停下这一个任务:在跑就 /interrupt,在排队就从队列里删。

    先看队列再动手:`/interrupt` 停的是**正在跑的那个**,不管它是谁的 —— 同一台 ComfyUI 上别人的
    任务不该因为我这边取消而被掐掉。看不了队列(老版本 / 网络抖一下)才两样都做。
    """
    try:
        running_ids, pending_ids = comfy.queue()
        running, pending = set(running_ids), set(pending_ids)
    except ComfyError:
        running, pending = {prompt_id}, {prompt_id}
    try:
        if prompt_id in running:
            comfy.post("/interrupt", {"prompt_id": prompt_id})
    except ComfyError:
        pass
    try:
        if prompt_id in pending:
            comfy.post("/queue", {"delete": [prompt_id]})
    except ComfyError:
        pass


class _Tracker:
    """把 ComfyUI 的事件折算成一个比例和一句话:「采样 12/20 · 第 3/9 个节点」。

    节点叫什么用**界面上的名字**(用户起的标题,没有就是类名):一张图里两个 KSampler,只说
    「KSampler」分不清是哪一个在跑。
    """

    def __init__(self, prompt: dict[str, Any], locale: str, titles: dict[str, str] | None = None) -> None:
        self.prompt = prompt
        self.total = max(1, len(prompt))
        self.names = {
            node_id: (titles or {}).get(node_id) or str((node.get("_meta") or {}).get("title") or "")
            or str(node.get("class_type", ""))
            for node_id, node in prompt.items()
        }
        self.done: set[str] = set()
        self.current = ""
        self.step = 0.0
        self.locale = locale
        self.started = False

    def fraction(self) -> float:
        return 0.05 + 0.9 * min(1.0, (len(self.done) + self.step) / self.total)

    def message(self, detail: str = "") -> str:
        if not self.started:
            return say(self.locale, "ComfyUI 排队中", "Queued in ComfyUI")
        name = self.names.get(self.current, "")
        if not name:
            return say(self.locale, "ComfyUI 生成中", "Generating in ComfyUI")
        where = min(self.total, len(self.done) + 1)
        position = say(self.locale, f"第 {where}/{self.total} 个节点", f"node {where}/{self.total}")
        return f"{name} {detail} · {position}" if detail else f"{name} · {position}"

    def enter(self, node: str) -> None:
        self.started = True
        if self.current and self.current != node:
            self.done.add(self.current)
        self.current, self.step = node, 0.0


def _follow_ws(comfy: Comfy, socket: WebSocket, prompt_id: str, tracker: _Tracker, emit: Emit, locale: str) -> dict[str, Any]:
    """跟着 WebSocket 等到结束。几秒没消息就看一眼 /history(WebSocket 丢了消息也不至于等到天荒地老)。"""
    last_poll = time.monotonic()
    while True:
        if cancelled():
            stop(comfy, prompt_id)
            raise ComfyError(say(locale, "已取消", "Cancelled"))
        raw = socket.recv(POLL_SECONDS)
        if raw:
            try:
                message = json.loads(raw)
            except ValueError:
                message = {}
            kind = message.get("type")
            data = message.get("data") or {}
            mine = data.get("prompt_id") in (None, prompt_id)
            if kind == "execution_start" and mine:
                tracker.started = True
                progress(emit, tracker.fraction(), tracker.message())
            elif kind == "execution_cached" and mine:
                tracker.started = True
                tracker.done.update(str(node) for node in data.get("nodes") or [])
                progress(emit, tracker.fraction(), tracker.message())
            elif kind == "executing" and mine:
                node = data.get("node")
                if node is None and data.get("prompt_id") == prompt_id:
                    entry = history_entry(comfy, prompt_id)
                    if entry:
                        return entry
                    continue
                tracker.enter(str(node))
                progress(emit, tracker.fraction(), tracker.message())
            elif kind == "progress" and mine:
                value, maximum = data.get("value"), data.get("max")
                if data.get("node") is not None and str(data["node"]) != tracker.current:
                    tracker.enter(str(data["node"]))
                if _number(value) and _number(maximum) and maximum:
                    tracker.step = min(1.0, value / maximum)
                    progress(emit, tracker.fraction(), tracker.message(f"{int(value)}/{int(maximum)}"))
            elif kind == "progress_state" and mine:
                # 新版 ComfyUI:一次报全部节点的状态。挑正在跑的那个说。
                for node_id, state in (data.get("nodes") or {}).items():
                    if not isinstance(state, dict):
                        continue
                    if state.get("state") == "finished":
                        tracker.done.add(str(node_id))
                    elif state.get("state") == "running":
                        if str(node_id) != tracker.current:
                            tracker.enter(str(node_id))
                        value, maximum = state.get("value"), state.get("max")
                        if _number(value) and _number(maximum) and maximum and maximum > 1:
                            tracker.step = min(1.0, value / maximum)
                            progress(emit, tracker.fraction(), tracker.message(f"{int(value)}/{int(maximum)}"))
            elif kind == "execution_error" and data.get("prompt_id") == prompt_id:
                raise failure(locale, str(data.get("node_type") or ""), str(data.get("exception_message") or ""),
                              tracker.prompt, str(data.get("node_id") or ""))
            elif kind == "execution_interrupted" and data.get("prompt_id") == prompt_id:
                raise interrupted(locale)
            elif kind == "execution_success" and data.get("prompt_id") == prompt_id:
                entry = history_entry(comfy, prompt_id)
                if entry:
                    return entry
            last_poll = time.monotonic()
            continue
        if time.monotonic() - last_poll >= QUIET_SECONDS:
            last_poll = time.monotonic()
            entry = history_entry(comfy, prompt_id)
            if entry:
                return entry


#: ComfyUI 的「这个输入是空的」:加载节点交出的东西里缺了这一块。最常见的是 checkpoint 文件里本来就没有
#: 文本编码器(或 VAE)—— Flux、Anima 这类模型的权重单独发,要在图里另加一个加载节点。
_MISSING_PART = re.compile(r"\b(clip|vae) input is invalid: None", re.IGNORECASE)
#: ComfyUI 执行到加载节点才发现文件不在:「Model in folder 'checkpoints' with filename '…' not found.」
_MISSING_FILE = re.compile(r"Model in folder '([^']+)' with filename '([^']+)' not found", re.IGNORECASE)


def no_outputs(locale: str) -> ComfyError:
    """ComfyUI 跑完了、却没有产出文件:远端明确结束了,再取也没有(不摆「重新取回」)。"""
    line = say(locale, "ComfyUI 跑完了,但没有产出文件 —— 工作流里需要一个保存节点(SaveImage 或视频合成)",
               "ComfyUI finished but produced no files. The workflow needs a save node (SaveImage or a video combine node).")
    return ComfyError(line, failure={"remote": "failed", "summary": line.texts})


def interrupted(locale: str) -> ComfyError:
    """ComfyUI 里这个任务被中断了(界面上点了中断、别人 /interrupt 了它):远端明确停了,再问也是这样。"""
    line = say(locale, "ComfyUI 里这个任务被中断了", "The task was interrupted in ComfyUI")
    return ComfyError(line, failure={"remote": "failed", "summary": line.texts})


def failure(locale: str, node: str, said: str, api: dict[str, Any] | None, node_id: str = "") -> ComfyError:
    """ComfyUI 执行失败时给人看的那句,和交给宿主的失败的样子(`ComfyError.failure`:远端明确失败了 —— 再取一次只会拿到同一句)。

    认得出的原因说人话、点名是哪个模型文件、说怎么办;认不出的照旧带上 ComfyUI 的原话。此前一律是
    「ComfyUI 执行失败:CLIPTextEncode: ERROR: clip input is invalid: None If the clip is from a checkpoint…」——
    用户在「模型」里挑了一个不带文本编码器的文件,读完这句也不知道是哪个文件、该换成什么。

    交给宿主的那一句人话(`summary`)只说出错在哪一步(节点在图里的名字,没有就是类名),ComfyUI 的原话(`detail`)收进失败卡的
    「详情」;原话认得出(见 known_failures)再带上原因和怎么修(`hint`:`cause` 一句、`steps` 几步,命令单独放)。
    """
    titles = convert.titles_of(api or {})
    step = titles.get(node_id) or node
    raw = f"{node}: {said}".strip(": ")
    hint = known_failures.hint_for(said)
    told = (say(locale, f"ComfyUI 执行到「{step}」这一步出错", f"ComfyUI hit an error at the “{step}” step").texts if step
            else say(locale, "ComfyUI 执行出错", "ComfyUI hit an error while running the workflow").texts)
    shape = {"remote": "failed", "summary": told, "detail": raw, **({"hint": hint} if hint else {})}
    absent = _MISSING_FILE.search(said or "")
    if absent:
        folder, name = absent.groups()
        return ComfyError(say(
            locale,
            f"ComfyUI 上没有模型文件「{name}」({folder} 目录)。把它放进 ComfyUI 的 models/{folder},或者在参数里换成已有的"
            "文件再试。",
            f"ComfyUI doesn't have the model file “{name}” (folder {folder}). Put it in ComfyUI's models/{folder}, or pick a "
            "file it has in the parameters, and try again.",
        ), failure={**shape, "summary": say(locale, f"ComfyUI 上没有模型文件「{name}」", f"ComfyUI doesn't have the model file “{name}”").texts,
                    "hint": known_failures.fix(None, [known_failures.Step(say(
                        locale, f"把它放进 ComfyUI 的 models/{folder},或者在参数里换成它已有的文件,再生成一次。",
                        f"Put it in ComfyUI's models/{folder}, or pick a file it has in the parameters, and generate again.").texts)])})
    missing = _MISSING_PART.search(said or "")
    if missing:
        files = graph.checkpoint_files(api or {})
        named_zh = "、".join(f"「{one}」" for one in files) or "图里加载的那个"
        named_en = ", ".join(f"“{one}”" for one in files) or "the one this graph loads"
        if missing.group(1).lower() == "clip":
            return ComfyError(say(
                locale,
                f"模型文件{named_zh}里没有文本编码器(CLIP),用普通的 checkpoint 加载节点读不出来 —— Flux、Anima 这类"
                "模型的文本编码器是单独的文件。换一个完整的 checkpoint;或者在 ComfyUI 里搭一张单独加载文本编码器的工作流"
                "并保存,再在 Mosael 里选那个工作流。",
                f"The model file {named_en} has no text encoder (CLIP), so a plain checkpoint loader can't read one. Models "
                "such as Flux or Anima ship their text encoder separately. Pick a complete checkpoint, or save a workflow in "
                "ComfyUI that loads the text encoder on its own and pick that workflow in Mosael.",
            ), failure={**shape, "summary": say(locale, f"模型文件{named_zh}里没有文本编码器(CLIP)",
                                                f"The model file {named_en} has no text encoder (CLIP)").texts,
                        "hint": known_failures.fix(
                            say(locale, "Flux、Anima 这类模型的文本编码器是单独的文件,普通的 checkpoint 加载节点读不出来。",
                                "Models such as Flux or Anima ship their text encoder as a separate file, so a plain checkpoint "
                                "loader can't read one.").texts,
                            [known_failures.Step(say(
                                locale, "换一个完整的 checkpoint;或者在 ComfyUI 里搭一张单独加载文本编码器的工作流并保存,再在 Mosael "
                                        "里选那个工作流。",
                                "Pick a complete checkpoint, or save a workflow in ComfyUI that loads the text encoder on its own "
                                "and pick that workflow in Mosael.").texts)])})
        return ComfyError(say(
            locale,
            f"模型文件{named_zh}里没有 VAE。换一个自带 VAE 的 checkpoint;或者在 ComfyUI 里给工作流加一个 VAE 加载节点"
            "并保存,再在 Mosael 里选那个工作流。",
            f"The model file {named_en} has no VAE. Pick a checkpoint with a baked-in VAE, or add a VAE loader to a "
            "workflow in ComfyUI, save it, and pick that workflow in Mosael.",
        ), failure={**shape, "summary": say(locale, f"模型文件{named_zh}里没有 VAE", f"The model file {named_en} has no VAE").texts,
                    "hint": known_failures.fix(None, [known_failures.Step(say(
                        locale, "换一个自带 VAE 的 checkpoint;或者在 ComfyUI 里给工作流加一个 VAE 加载节点并保存,再在 Mosael 里选那个"
                                "工作流。",
                        "Pick a checkpoint with a baked-in VAE, or add a VAE loader to a workflow in ComfyUI, save it, and "
                        "pick that workflow in Mosael.").texts)])})
    return ComfyError(say(locale, f"ComfyUI 执行失败:{raw or '详见 ComfyUI 日志'}",
                          f"ComfyUI execution failed: {raw or 'see the ComfyUI log'}"), failure=shape)


def history_entry(comfy: Comfy, prompt_id: str) -> dict[str, Any] | None:
    """这个任务跑完了吗:跑完了回它的那一条历史,失败了直接说原因,还没完回 None。"""
    entry = comfy.history(prompt_id).get(prompt_id)
    if not entry:
        return None
    status = entry.get("status") or {}
    if status.get("status_str") == "error" and graph.interrupted(status):
        raise interrupted(comfy.locale)
    if status.get("status_str") == "error":
        node, said, node_id = graph.execution_error_parts(status) or ("", "", "")
        #: 历史条目里存着提交的那张图(`prompt` 的第三项):接着等上一个进程提交的任务时,手里只有它。
        submitted = entry.get("prompt")
        api = submitted[2] if isinstance(submitted, list) and len(submitted) > 2 and isinstance(submitted[2], dict) else {}
        raise failure(comfy.locale, node, said, api, node_id)
    if status.get("completed") or entry.get("outputs"):
        return entry
    return None


#: VHS 分批(`VHS_BatchManager`)时,视频合成节点在没收尾的那几批里只交回这个标记。
_UNFINISHED_BATCH = "unfinished_batch"
#: 往回找接着跑的那一批时看最近几条历史:一批跑完到我们来问,中间最多夹着几批(一批几十帧,几分钟一批)。
_BATCH_HISTORY_ITEMS = 32


def unfinished_batch(entry: dict[str, Any] | None) -> bool:
    """这条历史是分批里没收尾的一批吗。"""
    return any(isinstance(output, dict) and _UNFINISHED_BATCH in output for output in ((entry or {}).get("outputs") or {}).values())


def _batch_marks(item: list[Any] | tuple[Any, ...]) -> tuple[float, str] | None:
    """一个队列 / 历史条目(`[序号, 任务号, 图, extra_data, …]`)若是分批的一批:(序号, client_id);否则 None。"""
    if len(item) < 4 or not isinstance(item[2], dict) or not isinstance(item[3], dict):
        return None
    if not any(isinstance(node, dict) and node.get("class_type") == "VHS_BatchManager" for node in item[2].values()):
        return None
    number = item[0] if isinstance(item[0], (int, float)) else 0
    return float(number), str(item[3].get("client_id") or "")


def next_batch(comfy: Comfy, entry: dict[str, Any], seen: set[str]) -> str | None:
    """分批里没收尾的这一批,接着它跑的那一批的任务号;还没排上回 None。

    VHS 每跑完一批,把**同一张图、同一个 client_id** 用一个新任务号重新排进队列,序号取负、越来越小(插到队头),
    视频只在最后一批的历史里。所以按 client_id 认、按序号排在它后面认,跑过的(`seen`)不再认:先看队列,
    已经跑完的再看最近的历史。
    """
    marks = _batch_marks(entry.get("prompt") or [])
    if marks is None or not marks[1]:
        return None
    number, client_id = marks

    def follows(item: Any) -> bool:
        found = _batch_marks(item) if isinstance(item, (list, tuple)) else None
        return (found is not None and found[1] == client_id and str(item[1]) not in seen
                and found[0] < min(number, 0))

    running, pending = comfy.queue_entries()
    for item in running + pending:
        if follows(item):
            return str(item[1])
    later = []
    for task_id, value in comfy.history(max_items=_BATCH_HISTORY_ITEMS).items():
        submitted = list((value or {}).get("prompt") or []) if isinstance(value, dict) else []
        if len(submitted) > 1:
            submitted[1] = task_id
            if follows(submitted):
                later.append(submitted)
    #: 最先排上的那一批(序号最大的那个负数)才是紧接着的。
    return str(max(later, key=lambda item: item[0])[1]) if later else None


def follow_poll(comfy: Comfy, prompt_id: str, emit: Emit, locale: str, *, deadline: float | None = None) -> dict[str, Any] | None:
    """没有 WebSocket 时的等法:轮询历史和队列。只看得到排队和结束,中间按时间爬坡。

    给了 `deadline`(time.monotonic 的时刻)就只等到那时,没完回 None —— 智能体那一侧一次调用只等几分钟。
    """
    started = time.monotonic()
    missing = 0
    #: 分批时任务号一批一换(见 next_batch);对外仍是提交时的那一个,这里跟着当前那一批。
    seen = {prompt_id}
    while True:
        if cancelled():
            stop(comfy, prompt_id)
            raise ComfyError(say(locale, "已取消", "Cancelled"))
        entry = history_entry(comfy, prompt_id)
        if entry and not unfinished_batch(entry):
            return entry
        if entry:
            following = next_batch(comfy, entry, seen)
            if following:
                prompt_id = following
                seen.add(following)
                missing = 0
                continue
        running, pending = comfy.queue()
        elapsed = int(time.monotonic() - started)
        if prompt_id in pending:
            progress(emit, 0.05, say(locale, f"ComfyUI 排队中(第 {pending.index(prompt_id) + 1} 位)",
                                     f"Queued in ComfyUI (#{pending.index(prompt_id) + 1})"))
            missing = 0
        elif prompt_id in running:
            progress(emit, min(0.9, 0.15 + elapsed / 120.0), say(locale, f"ComfyUI 生成中(已用 {elapsed}s)",
                                                                 f"Generating in ComfyUI ({elapsed}s)"))
            missing = 0
        else:
            # 队列里没有、历史里也没有:ComfyUI 多半重启过,这个任务已经没了。给它几次机会
            # (刚提交的那一瞬间两边都可能还没登记;分批时一批跑完、下一批还没排上也是这样)。
            missing += 1
            if missing >= 5:
                lost = say(locale, f"ComfyUI 里已经找不到任务 {prompt_id}(它可能重启过)",
                           f"ComfyUI no longer knows task {prompt_id} (it may have restarted)")
                # 那边已经没有这个任务了:再问也找不到(不摆「重新取回」)
                raise ComfyError(lost, failure={"remote": "failed", "summary": lost.texts})
        if deadline is not None and time.monotonic() >= deadline:
            return None
        time.sleep(POLL_SECONDS)


def _open_socket(comfy: Comfy, client_id: str) -> WebSocket | None:
    try:
        return WebSocket(comfy.ws_url(client_id), headers=comfy.headers)
    except (OSError, WebSocketClosed, ValueError):
        return None


def run_prompt(comfy: Comfy, prompt: dict[str, Any], emit: Emit, locale: str,
               titles: dict[str, str] | None = None, receipt: dict[str, Any] | None = None
               ) -> tuple[str, dict[str, Any] | None]:
    """提交一张填好的 API 图并等它跑完。返回 (任务号, 历史条目)。`receipt` 是回执里多记的东西(循环到第几次)。"""
    client_id = uuid.uuid4().hex
    # 先连 WebSocket 再提交:ComfyUI 只把事件推给**已经连着**的那个 clientId,晚连就错过开头。
    socket = _open_socket(comfy, client_id)
    try:
        prompt_id = submit(comfy, prompt, client_id, locale)
        emit({"event": "task", "task": {"prompt_id": prompt_id, "client_id": client_id, **(receipt or {})}})
        tracker = _Tracker(prompt, locale, titles)
        progress(emit, 0.02, tracker.message())
        if socket is not None:
            try:
                entry = _follow_ws(comfy, socket, prompt_id, tracker, emit, locale)
                #: WebSocket 只跟提交的那一个任务;分批的后面几批由轮询接着跟。
                return prompt_id, follow_poll(comfy, prompt_id, emit, locale) if unfinished_batch(entry) else entry
            except WebSocketClosed:
                pass
        return prompt_id, follow_poll(comfy, prompt_id, emit, locale)
    finally:
        if socket is not None:
            socket.close()


_DEFAULT_SUFFIX = {"image": ".png", "video": ".mp4", "audio": ".wav"}
#: 用量按宿主的计量单位记(见 ai/providers/contracts/generation.metering_from_request)。
_USAGE_UNITS = {"image": "images", "video": "videos", "audio": "audios"}


def download(comfy: Comfy, files: list[dict[str, Any]], stem: str) -> list[dict[str, Any]]:
    """把产出取回到 MOSAEL_PLUGIN_OUTPUT_DIR,交回宿主认得的 artifact 项(`path` + 给人看的名字)。"""
    out_dir = Path(os.environ["MOSAEL_PLUGIN_OUTPUT_DIR"])
    stem = re.sub(r"[^\w.-]+", "-", stem).strip("-.")[:60] or "comfyui"
    artifacts: list[dict[str, Any]] = []
    for index, one in enumerate(files, start=1):
        item = one["item"]
        original = Path(str(item["filename"])).name
        suffix = Path(original).suffix or _DEFAULT_SUFFIX.get(one.get("media", ""), ".bin")
        target = out_dir / f"{stem}-{index:02d}{suffix}"
        comfy.download(item, target)
        artifacts.append({"path": target.name, "filename": original or target.name, "node": one.get("node", ""),
                          "media": one.get("media", "")})
    return artifacts


class Repeated(NamedTuple):
    """跑 N 遍的结果:跑出来的那几遍 (任务号, 历史条目, 种子),和没出来的那几遍 (第几遍, 原因)。"""

    runs: list[tuple[str, dict[str, Any], int]]
    failures: list[tuple[int, str]]
    count: int


def run_repeated(comfy: Comfy, build: Callable[[int], dict[str, Any]], count: int, given_seed: int | None, emit: Emit,
                 locale: str, titles: dict[str, str] | None, resume: dict[str, Any] | None = None) -> Repeated:
    """跑 N 遍(「张数」,见 graph.counts_runs):循环提交 N 次,每次换一个种子 —— 给了种子就从它开始依次 +1,没给就
    每次随机。每遍按工作流原样,一遍出几张是它自己的批量。

    `build(种子)` 交回这一次要提交的图。一次一次来(跑完一遍再提交下一遍,不往 ComfyUI 的队列里灌);取消了剩下的
    不再提交,在跑的那一次由 run_prompt 停下。某一次失败不拖垮别的:记下原因接着跑,出来的照样交回。
    回执里记着这是第几次、前面几次的任务号和种子(`repeat`):后端重启后带着它回来,接着等在跑的那一次,剩下的照常提交。
    """
    state = (resume or {}).get("repeat") if isinstance(resume, dict) else None
    seeds: list[int] = [int(one) for one in (state or {}).get("seeds") or []]
    done: list[str] = [str(one) for one in (state or {}).get("done") or []]
    runs: list[tuple[str, dict[str, Any], int]] = []
    failures: list[tuple[int, str]] = []

    def step_emit(index: int) -> Emit:
        def relay(event: dict[str, Any]) -> None:
            if event.get("event") == "progress":
                share = (index + float(event.get("progress") or 0)) / count
                head = say(locale, f"第 {index + 1}/{count} 遍", f"Run {index + 1}/{count}")
                event = {**event, "progress": round(min(0.95, share), 4), "message": f"{head} · {event.get('message', '')}"}
            emit(event)
        return relay

    def settle(index: int, prompt_id: str, waiting: Callable[[], dict[str, Any] | None]) -> None:
        try:
            entry = waiting()
        except ComfyError as exc:
            if cancelled():
                raise
            failures.append((index + 1, str(exc)))
            return
        if entry:
            runs.append((prompt_id, entry, seeds[index]))

    for index, prompt_id in enumerate(done):  # 重启之前已经跑完的那几次:历史里取
        settle(index, prompt_id, lambda pid=prompt_id: follow_poll(comfy, pid, step_emit(index), locale))
    start = len(done)
    if state and resume.get("prompt_id"):  # 重启时在跑的那一次:接着等,不再提交
        current = str(resume["prompt_id"])
        settle(start, current, lambda: follow_poll(comfy, current, step_emit(start), locale))
        done.append(current)
        start += 1
    for index in range(start, count):
        if cancelled():
            raise ComfyError(say(locale, "已取消", "Cancelled"))
        seed = given_seed + index if given_seed is not None else random.randint(0, 2**31 - 1)
        seeds = seeds[:index] + [seed]
        prompt = build(seed)
        receipt = {"repeat": {"count": count, "index": index, "done": list(done), "seeds": list(seeds)}}
        try:
            prompt_id, entry = run_prompt(comfy, prompt, step_emit(index), locale, titles, receipt=receipt)
        except ComfyError as exc:
            if cancelled():
                raise
            failures.append((index + 1, str(exc)))
            continue
        done.append(prompt_id)
        if entry:
            runs.append((prompt_id, entry, seed))
    return Repeated(runs, failures, count)


def repeat_note(result: Repeated, locale: str) -> str:
    """有几遍没出来时给人看的那一句:跑了几遍、出来了几遍、哪几遍没出来、为什么。都出来了是空串。"""
    if not result.failures:
        return ""
    which = "、".join(str(index) for index, _ in result.failures)
    reasons = ";".join(dict.fromkeys(reason for _, reason in result.failures))
    return say(locale, f"跑了 {result.count} 遍,出来 {len(result.runs)} 遍;第 {which} 遍没出来:{reasons}",
               f"{len(result.runs)} of {result.count} runs came out; run {which.replace('、', ', ')} failed: {reasons}")


def generate(request: dict[str, Any], comfy: Comfy, locale: str, emit: Emit) -> dict[str, Any]:
    """替宿主生成一次(见 main 的 `op: generate`)。交出去之后才出的错,没说清是远端明确失败的(执行出错、被中断、那边已经没有
    这个任务、跑完了没有产出),就是「交出去了、没等到或没拿到」:连不上 ComfyUI、取产出文件时断了 —— 远端可能照样做完,
    交给宿主的失败的样子标 `remote: pending`,宿主据此摆「重新取回」(见 lines.ComfyError.failure)。还没交出去就出的错不标。
    两段的失败原因(第一行给人看,下面是地址和底层原话)拆成一句人话和原话。"""
    comfy.ride_out_drops()
    resume = request.get("resume")
    submitted = {"yes": isinstance(resume, dict) and bool(resume.get("prompt_id"))}

    def watching(event: dict[str, Any]) -> None:
        if event.get("event") == "task":
            submitted["yes"] = True
        emit(event)

    try:
        return _generate(request, comfy, locale, watching)
    except ComfyError as exc:
        if exc.failure is None:
            shape = {**({"remote": "pending"} if submitted["yes"] else {}), **_split(exc)}
            exc.failure = shape or None
        raise


def _split(exc: ComfyError) -> dict[str, Any]:
    """「连不上这台 ComfyUI,确认它在运行、地址填对\n<地址>:<底层原因>」这类两段的:第一行是给人看的那一句(两种语言),下面那段
    (地址和底层原话,不分语言)是原话。"""
    texts = exc.texts or {}
    if not texts or not all("\n" in one for one in texts.values()):
        return {}
    rest = str(exc).split("\n", 1)[1].strip()
    return {"summary": {lang: one.split("\n", 1)[0].strip() for lang, one in texts.items()}, **({"detail": rest} if rest else {})}


def _generate(request: dict[str, Any], comfy: Comfy, locale: str, emit: Emit) -> dict[str, Any]:
    kind = str(request.get("kind") or "image")
    resume = request.get("resume")
    #: 「接着等」那条路没有读工作流的这一步(提交是上一个进程做的):没有复位要报。
    resume_ask = not (isinstance(resume, dict) and resume.get("prompt_id") and not resume.get("repeat"))
    #: 「结果取自」(见 graph._output_choice):没选就是缺省的「最终结果」,中间一步的预览不交回、不跑;选了一个节点
    #: 只要它的;「全部」是这一种交回的每一个。
    choice = str((request.get("parameters") or {}).get(graph.OUTPUT_CHOICE) or "")
    if isinstance(resume, dict) and resume.get("prompt_id") and not resume.get("repeat"):
        # 接着等上一个进程提交过的那个任务。**不再提交**:它可能已经跑了一半,也可能已经跑完。交回哪几个节点的,
        # 提交时记在回执里(`outputs`,见下面 run_prompt 的 receipt)—— 这里不再读工作流,不能凭「历史里有什么」收:
        # 提交的图里可能留着只看输入的预览(被别的节点接着用,摘不掉),它们的图也在历史里。
        wanted = {str(one) for one in resume.get("outputs") or ()} or None
        prompt_id = str(resume["prompt_id"])
        progress(emit, 0.05, say(locale, "接着等 ComfyUI 里的任务", "Resuming the ComfyUI task"))
        entry = follow_poll(comfy, prompt_id, emit, locale)
    elif isinstance(request.get("graph"), dict):
        return _generate_canvas(request["graph"], comfy, locale, emit, kind)
    else:
        object_info = comfy.object_info()
        model_id = str(request.get("model") or "")
        # 模型 id 是一个入口(ADR 0045):完整工作流是全部能填的项,表单入口是那张表
        loaded, entry = models.pick(comfy, model_id, object_info, locale)
        api, defaults, titles, form = loaded.api, loaded.defaults, loaded.titles, entry.form
        parameters = request.get("parameters") or {}
        if form.app:
            # 有应用表单时只认表单里的键(ADR 0038 §4):画板格子、工作流节点里存着的旧键不再写进图 —— 没挑的项照工作流原样跑
            allowed = set(graph.describe(model_id, "", api, object_info, titles, form)["parameters"])
            parameters = {key: value for key, value in parameters.items() if key in allowed}
        # 提示词空着 = 用这张图自己存着的那句(模型声明了 `prompt: optional`,见 graph.prompt_requirement)。应用表单里
        # 没挑种子的:照工作流自己的设定(固定的留着,每次随机的换一个),不再每次换一个
        values = values_from(request.get("prompt"), request.get("negative_prompt"), parameters, defaults,
                             keep_seed=form.app and not form.graph_item("seed"))
        # 「张数」是跑几遍(见 graph.counts_runs),缺省一遍;每遍按工作流原样,画布上存着的 batch_size 照旧 ——
        # 宿主照目录说的「跑几遍 × 一遍几张」摆占位,做的是同一件事。
        runs = runs_from(parameters)
        wanted = graph.chosen_outputs(api, kind, choice, object_info, titles, locale, form.results)
        if isinstance(resume, dict) and resume.get("repeat") or (runs > 1 and graph.counts_runs(api)):
            # 跑 N 遍:循环提交 N 次(重启时带着循环的回执回来,接着跑)
            return _generate_repeated(request, comfy, locale, emit, kind, wanted, runs,
                                      (object_info, api, titles, values, parameters, form))
        prompt = graph.keep_outputs(graph.fill(api, values, overrides_from(parameters), object_info, form.prompts()),
                                    kind, wanted, object_info, titles)
        preflight(prompt, object_info, locale)
        uploaded = upload(comfy, request.get("inputs") or [])
        if uploaded:
            prompt = graph.wire_inputs(prompt, graph.kind_of(prompt), uploaded, form.slots() if form.app else None,
                                       object_info)
        required_inputs(prompt, object_info, locale)
        prompt_id, entry = run_prompt(comfy, prompt, emit, locale, titles, receipt={"outputs": sorted(wanted)})
    delivered = _delivered(comfy, entry, kind, wanted, prompt_id, locale)
    #: 接着等上一次提交的那个任务时没有「读工作流」这一步(提交是上一个进程做的),不会有复位要报。
    return _with_resets(delivered, api, locale) if resume_ask else delivered


def resets_note(api: dict[str, Any], locale: str) -> str:
    """这张图里哪几格下拉存的是**不在选项里的值**(多半是节点包上一版留下的)、已经按节点定义缺省复位(`#节点 类型 · 输入名`)。

    为什么复位、哪些下拉才复位见 convert._restore_stale_combo。
    「跑出来的参数和文件里存的不是同一个」这件事得看得见:这句话会作为这次生成的说明落进记录里。
    痕迹由转换那一步写进节点的 `_meta`(见 convert.RESET_COMBOS)。
    """
    fields: list[str] = []
    for node_id in sorted(api, key=graph._node_order):  # noqa: SLF001 — 同一个插件里的模块
        node = api[node_id]
        for name in (node.get("_meta") or {}).get(convert.RESET_COMBOS) or []:
            fields.append(f"#{node_id} {node.get('class_type')} · {name}")
    if not fields:
        return ""
    return say(
        locale,
        f"这张工作流里有 {len(fields)} 格下拉存的值不在选项里(多半是上一版节点包留下的),已按节点默认值复位:{_named(fields, '、')}。",
        f"{len(fields)} dropdown value(s) in this workflow are not among the options (usually left by an older node pack) and were reset to the "
        f"node default: {_named(fields, ', ')}.",
    )


def _with_resets(output: dict[str, Any], api: dict[str, Any], locale: str) -> dict[str, Any]:
    """把「哪几格下拉的旧值被复位了」并进这次交回的那句说明里(循环那条路径可能已经有话了)。"""
    note = resets_note(api, locale)
    if not note:
        return output
    return {**output, "note": " ".join(one for one in (output.get("note"), note) if one)}


def _delivered(comfy: Comfy, entry: dict[str, Any] | None, kind: str, wanted: set[str] | None, prompt_id: str,
               locale: str) -> dict[str, Any]:
    """跑完的这一次交回什么:这一种的产出(`wanted` 只要那几个节点的),取回到本地,每份带上它来自的节点。"""
    files = graph.collect_outputs(entry or {}, kind, wanted)
    if not files:
        raise no_outputs(locale)
    # 每份产出带上它来自的节点(ADR 0038 §5):宿主记进生成记录和素材的生成参数。不叫 `output_node` —— 那是「结果取自」
    # 的参数键,记进去之后「用同样的参数再来一次」会被当成选了那一个节点
    outputs = [{"path": one["path"], "parameters": {"source_node": one["node"]}}
               for one in download(comfy, [{**one, "media": kind} for one in files], "comfyui")]
    usage = {_USAGE_UNITS.get(kind, "images"): len(outputs)}
    return {"outputs": outputs, "usage": usage, "raw": {"prompt_id": prompt_id}}


#: 前端的 clientId:ComfyUI 前端自己生成的一串(uuid 去掉横线,或带横线);认不出就换成我们自己的。
_CLIENT_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


def _generate_canvas(canvas: dict[str, Any], comfy: Comfy, locale: str, emit: Emit, kind: str) -> dict[str, Any]:
    """跑工作台画布上现在这张(ADR 0038 §6,含没存的改动):宿主给的是前端 `graphToPrompt` 出来的 API 图、界面格式、前端的
    `clientId`。不读文件、不填参数(画布上就是用户要的样子),提交之前照样查一遍缺的节点和模型;只按历史轮询跟到完成 ——
    不开 WebSocket,免得把画布那条连接挤掉(细进度工作台自己看前端的事件)。交回这一种的**全部**产出、各带来自哪个节点:
    工作台按节点分组摆出来,用户在那里挑「以后只要这张」。"""
    prompt = canvas.get("prompt")
    if not isinstance(prompt, dict) or not prompt or not all(
            isinstance(node, dict) and isinstance(node.get("class_type"), str) and isinstance(node.get("inputs"), dict)
            for node in prompt.values()):
        raise ComfyError(say(locale, "画布上的图形状不对,没有提交", "The canvas graph is malformed; nothing was submitted."))
    workflow = canvas.get("workflow")
    client_id = str(canvas.get("client_id") or "")
    if not _CLIENT_ID.match(client_id):
        client_id = uuid.uuid4().hex
    info = comfy.object_info()
    raw_targets = canvas.get("partial_execution_targets")
    targets: list[str] | None = None
    if raw_targets is not None:
        if not isinstance(raw_targets, list) or not raw_targets or len(raw_targets) > 50 or not all(
                isinstance(one, str) and one.strip() and len(one) <= 200 for one in raw_targets):
            raise ComfyError(say(locale, "「只跑这个节点」的节点号不对,没有提交", "The partial-execution node id is invalid; nothing was submitted"))
        targets = [one.strip() for one in raw_targets]
        missing = [one for one in targets if one not in prompt]
        if missing:
            raise ComfyError(say(locale, f"画布上没有节点 #{'、#'.join(missing)},没有提交",
                                     f"The canvas has no node #{', #'.join(missing)}; nothing was submitted"))
        not_output = [one for one in targets
                      if not (info.get(str((prompt.get(one) or {}).get("class_type") or "")) or {}).get("output_node")]
        if not_output:
            raise ComfyError(say(
                locale,
                f"ComfyUI 的「只跑这个节点」只能跑输出节点;#{'、#'.join(not_output)} 不是输出节点。"
                "先选一个会产出图片 / 视频 / 音频的输出节点,或者不指定节点跑整张。",
                f"ComfyUI partial execution can only target output nodes; #{', #'.join(not_output)} is not an output node. "
                "Pick an output node that produces media, or omit the node to run the whole canvas."))
    preflight(prompt, info, locale, targets)
    required_inputs(prompt, info, locale, targets)
    extra = ({"extra_pnginfo": {"workflow": workflow}}
             if isinstance(workflow, dict) and isinstance(workflow.get("nodes"), list) else None)
    prompt_id = submit(comfy, prompt, client_id, locale, extra, targets)
    emit({"event": "task", "task": {"prompt_id": prompt_id, "client_id": client_id}})
    progress(emit, 0.02, say(locale, "已交给 ComfyUI(画布上这张)", "Submitted to ComfyUI (the canvas graph)"))
    entry = follow_poll(comfy, prompt_id, emit, locale)
    return _delivered(comfy, entry, kind, None, prompt_id, locale)


def _generate_repeated(request: dict[str, Any], comfy: Comfy, locale: str, emit: Emit, kind: str,
                       wanted: set[str], runs: int,
                       loaded: tuple[dict[str, Any], dict[str, Any], dict[str, str], dict[str, Any], dict[str, Any],
                                     graph.Form],
                       ) -> dict[str, Any]:
    """跑 N 遍:循环提交 N 次(run_repeated),每份产出带着它那一遍用的种子和它来自的节点;有几遍没出来时说明一句。

    `loaded` 是 generate 已经取好的 (object_info, 图, 节点名字, 主控件的值, 参数表, 表单),不再拉第二遍。"""
    object_info, api, titles, values, parameters, form = loaded
    given = int(parameters["seed"]) if _number(parameters.get("seed")) else None
    overrides = overrides_from(parameters)
    uploaded: dict[str, list[str]] | None = None

    def build(seed: int) -> dict[str, Any]:
        nonlocal uploaded
        prompt = graph.keep_outputs(graph.fill(api, {**values, "seed": seed}, overrides, object_info, form.prompts()),
                                    kind, wanted, object_info, titles)
        if uploaded is None:  # 第一次提交之前查一遍、传一次素材,之后每次都接这一份
            preflight(prompt, object_info, locale)
            uploaded = upload(comfy, request.get("inputs") or [])
        if uploaded:
            prompt = graph.wire_inputs(prompt, graph.kind_of(prompt), uploaded, form.slots() if form.app else None,
                                       object_info)
        required_inputs(prompt, object_info, locale)
        return prompt

    result = run_repeated(comfy, build, runs, given, emit, locale, titles, request.get("resume"))
    if not result.runs:
        raise ComfyError(result.failures[0][1] if result.failures else say(locale, "一遍都没出来", "No run came out"))
    files: list[dict[str, Any]] = []
    seeds: list[int] = []
    for _, entry, seed in result.runs:
        for one in graph.collect_outputs(entry, kind, wanted):
            files.append({**one, "media": kind})
            seeds.append(seed)
    if not files:
        raise no_outputs(locale)
    outputs = [{"path": one["path"], "parameters": {"seed": seed, "source_node": one["node"]}}
               for one, seed in zip(download(comfy, files, "comfyui"), seeds, strict=True)]
    output: dict[str, Any] = {
        "outputs": outputs,
        "usage": {_USAGE_UNITS.get(kind, "images"): len(outputs)},
        "raw": {"prompt_ids": [prompt_id for prompt_id, _, _ in result.runs], "seeds": [seed for _, _, seed in result.runs]},
    }
    note = repeat_note(result, locale)
    if note:
        output["note"] = note
    return _with_resets(output, api, locale)
