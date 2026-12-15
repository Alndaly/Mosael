"""ComfyUI 插件的工作流导入与补齐(ADR 0035 §5):认出要导入的那份东西、换成界面格式、预览;存进 workflows/ 不覆盖;
经 ComfyUI-Manager 装缺的节点包、重启 ComfyUI。

对着一台假的 ComfyUI(tests/fake_comfyui.py:userdata 的写照源码语义,Manager 的排队 / 历史 / 重启照 V4.2.1 的接口)
直接调插件的函数 —— **从不在真机器上装节点**:

- 认得出:界面格式 / API 格式的 JSON 原文;PNG(tEXt / iTXt)、WebP(EXIF 的 Make / Model)里嵌的工作流,界面格式优先;
  压缩包里的第一张;链接只去取认得的站(HuggingFace、Civitai、ModelScope、这台 ComfyUI 自己),网页不是文件就说清楚;
- API 格式没有布局:按 object_info 把值排回 `widgets_values`、按连线重建 `links`、按依赖分层排位置,转回 API 和原来一样;
- 预览带着图摘要、识别出的参数、缺的节点(和节点包)和缺的模型;一张新的图 id,建议一个不撞名的路径;
- 存进去一律 `overwrite=false`,撞名回建议名;
- 装节点包:经 Manager 排队(registry 里的包按 `latest`,只在 git 上的按 `unknown`)、等历史出结果、说要重启;被安全策略
  拒绝时说人话和下一步;重启经 Manager,等它停下再起来。
"""

from __future__ import annotations

import base64
import io
import json
import struct
import sys
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest

from tests.fake_comfyui import MANAGER_POLICY_MESSAGE, OBJECT_INFO, FakeComfyUI

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "bundled" / "comfyui"
TOOLS = PLUGIN / "tools"
_MODULES = ("graph", "convert", "labels", "models", "run", "lines", "ws", "comfy_http", "main", "server", "service", "shared_models", "workflows",
            "tooling", "library", "sources", "install", "model_files", "families", "workflow_library", "workflow_import", "bundled")

#: 文生图的 API 格式(ComfyUI「导出 (API)」那种):没有位置,值和连线都在 inputs 里。
TXT2IMG_API: dict[str, Any] = {
    "3": {"class_type": "KSampler", "_meta": {"title": "采样"}, "inputs": {
        "model": ["4", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0],
        "seed": 42, "steps": 20, "cfg": 7.0, "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0}},
    "4": {"class_type": "CheckpointLoaderSimple", "_meta": {"title": "Load Checkpoint"},
          "inputs": {"ckpt_name": "sd_xl_base.safetensors"}},
    "5": {"class_type": "EmptyLatentImage", "_meta": {"title": "Empty Latent Image"},
          "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
    "6": {"class_type": "CLIPTextEncode", "_meta": {"title": "正向"}, "inputs": {"text": "一只猫", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "_meta": {"title": "反向"}, "inputs": {"text": "", "clip": ["4", 1]}},
    "8": {"class_type": "VAEDecode", "_meta": {"title": "VAE Decode"}, "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "_meta": {"title": "保存"}, "inputs": {"images": ["8", 0], "filename_prefix": "mosael"}},
}

#: 节点的输出口(真的 object_info 里有;假 ComfyUI 那份子集里没写)。
OUTPUTS = {
    "KSampler": (["LATENT"], ["LATENT"]),
    "CheckpointLoaderSimple": (["MODEL", "CLIP", "VAE"], ["MODEL", "CLIP", "VAE"]),
    "EmptyLatentImage": (["LATENT"], ["LATENT"]),
    "CLIPTextEncode": (["CONDITIONING"], ["CONDITIONING"]),
    "VAEDecode": (["IMAGE"], ["IMAGE"]),
    "SaveImage": ([], []),
    "LoadImage": (["IMAGE", "MASK"], ["IMAGE", "MASK"]),
}

#: 一张界面格式的工作流:一个没装的节点、一个声明了下载地址又缺的模型。
UI_FLOW: dict[str, Any] = {
    "id": "6f1b8c5e-2f0e-4b8a-9d55-1a2b3c4d5e6f", "revision": 0, "last_node_id": 3, "last_link_id": 1,
    "nodes": [
        {"id": 1, "type": "CheckpointLoaderSimple", "pos": [0, 0], "size": [300, 100], "mode": 0,
         "outputs": [{"name": "MODEL", "type": "MODEL", "links": [1]}], "widgets_values": ["sd_xl_base.safetensors"]},
        {"id": 2, "type": "CR Prompt Text", "pos": [400, 0], "size": [300, 120], "mode": 0, "widgets_values": ["猫"]},
        {"id": 3, "type": "LoraLoader", "pos": [400, 200], "size": [300, 120], "mode": 0,
         "inputs": [{"name": "model", "type": "MODEL", "link": 1}],
         "properties": {"models": [{"name": "detail_v2.safetensors", "directory": "loras",
                                    "url": "https://huggingface.co/x/y/resolve/main/detail_v2.safetensors"}]},
         "widgets_values": ["detail_v2.safetensors", 1.0, 1.0]},
    ],
    "links": [[1, 1, 0, 3, 0, "MODEL"]], "groups": [], "config": {}, "extra": {}, "version": 0.4,
}


def _object_info() -> dict[str, Any]:
    info = json.loads(json.dumps(OBJECT_INFO))
    for name, (types, names) in OUTPUTS.items():
        if name in info:
            info[name]["output"], info[name]["output_name"] = types, names
    info["LoraLoader"] = {"input": {"required": {
        "model": ["MODEL"], "clip": ["CLIP"], "lora_name": [["detail.safetensors"]],
        "strength_model": ["FLOAT", {"default": 1.0}], "strength_clip": ["FLOAT", {"default": 1.0}]}},
        "output": ["MODEL", "CLIP"], "output_name": ["MODEL", "CLIP"]}
    return info


@pytest.fixture
def comfy():
    with FakeComfyUI() as server:
        server.state.object_info = _object_info()
        server.state.manager = "V4.2.1"
        server.state.manager_mappings = {
            "ComfyUI_Comfyroll_CustomNodes": [["CR Prompt Text", "CR Text"], {"title_aux": "Comfyroll Studio"}],
            "https://github.com/someone/ComfyUI-Only-On-Git": [["CR Prompt Text"], {"title_aux": "Only on git"}],
        }
        yield server


@pytest.fixture
def plugin(monkeypatch, tmp_path):
    monkeypatch.setenv("MOSAEL_PLUGIN_DATA_DIR", str(tmp_path / "data"))
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
        monkeypatch.delenv(key, raising=False)
        monkeypatch.delenv(key.lower(), raising=False)
    saved = {name: sys.modules.pop(name) for name in _MODULES if name in sys.modules}
    sys.path.insert(0, str(TOOLS))
    try:
        import convert
        import install
        import workflow_import
        from comfy_http import Comfy

        monkeypatch.setattr(install, "MANAGER_POLL_SECONDS", 0.01)
        monkeypatch.setattr(workflow_import, "REBOOT_POLL_SECONDS", 0.01)
        yield workflow_import, Comfy, convert
    finally:
        sys.path.remove(str(TOOLS))
        for name in _MODULES:
            sys.modules.pop(name, None)
        sys.modules.update(saved)


def _inspect(plugin, comfy, **payload) -> dict[str, Any]:
    module, Comfy, _convert = plugin
    return module.inspect_import({"op": "inspect_import", **payload}, Comfy(comfy.url), "zh")


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _png(texts: dict[str, str], *, itxt: bool = False) -> bytes:
    """一张 1×1 的 PNG,带着 ComfyUI 存图时写的那几段文字(tEXt;`itxt` 时写成压缩过的 iTXt)。"""
    out = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
    for key, value in texts.items():
        if itxt:
            out += _chunk(b"iTXt", key.encode() + b"\x00\x01\x00\x00\x00" + zlib.compress(value.encode("utf-8")))
        else:
            out += _chunk(b"tEXt", key.encode("latin-1") + b"\x00" + value.encode("latin-1"))
    return out + _chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00")) + _chunk(b"IEND", b"")


def _webp(tags: dict[int, str]) -> bytes:
    """一张 WebP,EXIF 里放着 ComfyUI 写的那几项(Make = `workflow:…`、Model = `prompt:…`),带 PIL 写的 `Exif\\0\\0` 头。"""
    values = [text.encode("utf-8") + b"\x00" for text in tags.values()]
    offset = 8 + 2 + 12 * len(tags) + 4
    ifd, body = struct.pack("<H", len(tags)), b""
    for tag, value in zip(tags, values):
        ifd += struct.pack("<HHII", tag, 2, len(value), offset + len(body))
        body += value
    exif = b"Exif\x00\x00" + b"II*\x00" + struct.pack("<I", 8) + ifd + struct.pack("<I", 0) + body
    image = b"VP8L" + struct.pack("<I", 5) + b"/\x00\x00\x00\x00" + b"\x00"
    exif_chunk = b"EXIF" + struct.pack("<I", len(exif)) + exif + (b"\x00" if len(exif) % 2 else b"")
    payload = b"WEBP" + image + exif_chunk
    return b"RIFF" + struct.pack("<I", len(payload)) + payload


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_界面格式的JSON_认出来_预览带缺的节点和节点包_缺的模型_新的图id(plugin, comfy) -> None:
    out = _inspect(plugin, comfy, text=json.dumps(UI_FLOW, ensure_ascii=False), filename="人像 精修.json")
    assert out["format"] == "ui" and out["source"] == "json"
    assert out["workflow"]["nodes"] == UI_FLOW["nodes"]
    assert out["workflow"]["id"] != UI_FLOW["id"], "存进去是一张新的图:换一个图 id,不和原来那张的工具名撞"
    assert out["suggested_path"] == "人像 精修.json"
    assert [node["role"] for node in out["graph"]["nodes"]] == ["model", "missing", "model"]
    assert out["missing_nodes"] == [{"type": "CR Prompt Text", "count": 1, "core": False, "packs": [
        {"id": "ComfyUI_Comfyroll_CustomNodes", "title": "Comfyroll Studio", "source": "registry",
         "page": "https://registry.comfy.org/nodes/ComfyUI_Comfyroll_CustomNodes", "repository": "",
         "wanted_version": "", "wanted_is_commit": False, "installed": False, "enabled": False,
         "installed_version": "", "state": "not_installed"},
        {"id": "https://github.com/someone/ComfyUI-Only-On-Git", "title": "Only on git", "source": "git",
         "page": "https://github.com/someone/ComfyUI-Only-On-Git",
         "repository": "https://github.com/someone/ComfyUI-Only-On-Git",
         "wanted_version": "", "wanted_is_commit": False, "installed": False, "enabled": False,
         "installed_version": "", "state": "not_installed"}],
        "spots": [{"node": "2", "subgraph": None, "subgraph_name": ""}]}]
    assert out["missing_models"] == [{"folder": "loras", "name": "detail_v2.safetensors",
                                      "url": "https://huggingface.co/x/y/resolve/main/detail_v2.safetensors",
                                      "spots": [{"node": "3", "subgraph": None, "subgraph_name": ""}]}]
    assert out["notes"] == []


def test_建议的路径不撞已有的(plugin, comfy) -> None:
    out = _inspect(plugin, comfy, text=json.dumps(UI_FLOW), filename="portrait.json")
    assert out["suggested_path"] == "portrait (1).json"
    assert _inspect(plugin, comfy, text=json.dumps(UI_FLOW))["suggested_path"] == "导入的工作流.json"


def test_API格式换成界面格式_位置按依赖排_值和连线排回去_转回API和原来一样(plugin, comfy) -> None:
    out = _inspect(plugin, comfy, text=json.dumps(TXT2IMG_API, ensure_ascii=False))
    assert out["format"] == "api"
    assert any("没有布局" in note for note in out["notes"])
    flow = out["workflow"]
    assert isinstance(flow["nodes"], list) and len(flow["nodes"]) == 7
    by_type = {node["type"]: node for node in flow["nodes"]}
    assert by_type["KSampler"]["widgets_values"] == [42, "fixed", 20, 7.0, "euler", "normal", 1.0], \
        "seed 后面跟着「生成后怎样」那一格:定成 fixed,导进来的值不被前端换掉"
    assert by_type["KSampler"]["title"] == "采样"
    assert by_type["CheckpointLoaderSimple"]["outputs"][1]["name"] == "CLIP"
    assert len(by_type["CheckpointLoaderSimple"]["outputs"][1]["links"]) == 2, "CLIP 接给了两个文本编码"
    assert by_type["SaveImage"]["pos"][0] > by_type["VAEDecode"]["pos"][0] > by_type["KSampler"]["pos"][0] > \
        by_type["CheckpointLoaderSimple"]["pos"][0], "按依赖从左往右排"
    column = [node for node in flow["nodes"] if node["pos"][0] == by_type["CLIPTextEncode"]["pos"][0]]
    tops = sorted((node["pos"][1], node["pos"][1] + node["size"][1]) for node in column)
    assert all(upper[1] <= lower[0] for upper, lower in zip(tops, tops[1:])), "同一列里不叠在一起"
    _module, _Comfy, convert = plugin
    back = convert.to_api(flow, comfy.state.object_info)
    assert {key: (node["class_type"], node["inputs"]) for key, node in back.items()} == \
        {key: (node["class_type"], node["inputs"]) for key, node in TXT2IMG_API.items()}
    assert out["kind"] == "image" and any(one["key"].endswith("steps") for one in out["parameters"])


def test_新版的动态下拉_API里是值的也排回widget(plugin, comfy) -> None:
    comfy.state.object_info["SaveVideo"] = {"input": {"required": {
        "video": ["VIDEO"], "filename_prefix": ["STRING", {"default": "video/ComfyUI"}],
        "format": ["COMFY_DYNAMICCOMBO_V3", {"options": [{"key": "auto", "inputs": {"required": {}}}]}]},
        "optional": {"codec": ["COMFY_DYNAMICCOMBO_V3", {"options": []}]}}, "output": [], "output_node": True}
    comfy.state.object_info["LoadVideo"] = {"input": {"required": {"file": [["a.mp4"]]}}, "output": ["VIDEO"]}
    api = {"1": {"class_type": "LoadVideo", "inputs": {"file": "a.mp4"}},
           "2": {"class_type": "SaveVideo", "inputs": {"video": ["1", 0], "filename_prefix": "v", "format": "mp4",
                                                       "format.codec": "h264", "codec": "auto"}}}
    out = _inspect(plugin, comfy, text=json.dumps(api))
    _module, _Comfy, convert = plugin
    back = convert.to_api(out["workflow"], comfy.state.object_info)
    assert back["2"]["inputs"] == api["2"]["inputs"]


def test_缺的节点和模型各在画布上哪几处_由插件说(plugin, comfy) -> None:
    """工作台的「定位」只用这份,前端不再自己扫图:判「缺」和判「在哪」是同一套规则(按名字存的值、路径写法都认)。"""
    sub = {"id": "sg-1", "name": "细节", "inputs": [], "outputs": [], "links": [],
           "nodes": [{"id": 5, "type": "CR Prompt Text", "mode": 0, "inputs": [], "outputs": []},
                     {"id": 6, "type": "CheckpointLoaderSimple", "mode": 0, "inputs": [], "outputs": [],
                      "widgets_values": ["旧的.safetensors"], "widgets_values_named": {"ckpt_name": "wan\\gone.safetensors"}}]}
    flow = {"nodes": [{"id": 4, "type": "CheckpointLoaderSimple", "mode": 0, "inputs": [], "outputs": [], "widgets_values": ["wan/gone.safetensors"]},
                      {"id": 7, "type": "CR Prompt Text", "mode": 0, "inputs": [], "outputs": []},
                      {"id": 12, "type": "sg-1", "mode": 0, "inputs": [], "outputs": []}],
            "links": [], "definitions": {"subgraphs": [sub]}, "version": 0.4}
    out = _inspect(plugin, comfy, text=json.dumps(flow))
    inner = {"subgraph": "sg-1", "subgraph_name": "细节"}
    outer = {"subgraph": None, "subgraph_name": ""}
    nodes = {one["type"]: one["spots"] for one in out["missing_nodes"]}
    models = {one["name"]: one["spots"] for one in out["missing_models"]}
    assert nodes == {"CR Prompt Text": [{"node": "7", **outer}, {"node": "5", **inner}]}
    assert models["wan/gone.safetensors"] == [{"node": "4", **outer}, {"node": "6", **inner}]


def test_新版下拉存着上一版节点包的值_按定义缺省复位(plugin, comfy) -> None:
    """真机(2026-10-11,常用/krea2-text-2-image):「easy prompt」的 prefix 存着节点包上一版的占位符
    `Select the prefix to add to the text`,而这台 ComfyUI 的选项已经变成 `Select the prefix add to the text`。

    实测(真机页面):这种**新版**下拉(`["COMBO", {"options": [...]}]`)渲染之后会把不认识的值换回定义里的
    默认值 —— 所以同一张图在 ComfyUI 界面里跑得通。我们照同一套语义办,并把复位过的那几格记进 `_meta`。
    """
    comfy.state.object_info["EasyPrompt"] = {"input": {"required": {
        "text": ["STRING", {"multiline": True}],
        "prefix": ["COMBO", {"default": "Select the prefix add to the text", "options": [
            "Select the prefix add to the text", "Detailed photo of"]}]}}, "output": ["STRING"], "output_node": True}
    ui = {"nodes": [{"id": 30, "type": "EasyPrompt", "pos": [0, 0], "size": [240, 120], "flags": {}, "order": 0, "mode": 0,
                     "outputs": [{"name": "STRING", "type": "STRING", "links": []}],
                     "inputs": [{"name": "text", "type": "STRING", "widget": {"name": "text"}},
                                {"name": "prefix", "type": "COMBO", "widget": {"name": "prefix"}}],
                     "widgets_values": ["一个好看的女孩子", "Select the prefix to add to the text"]}], "links": []}
    _module, _Comfy, convert = plugin
    node = convert.to_api(ui, comfy.state.object_info)["30"]
    assert node["inputs"]["prefix"] == "Select the prefix add to the text", "按定义缺省复位"
    assert node["_meta"][convert.RESET_COMBOS] == ["prefix"], "复位过哪几格留个痕迹"


def _text_generate_v2(comfy, mtp: object) -> dict:
    """「MOSS + Krea2 动漫串联」里 #53 的真形状:动态下拉带七个子输入,`mtp` 排在最后一格。"""
    comfy.state.object_info["TextGenerateV2"] = {"input": {
        "required": {
            "prompt": ["STRING", {"default": "", "multiline": True}],
            "max_length": ["INT", {"default": 512, "min": 1, "max": 32768}],
            "sampling_mode": ["COMFY_DYNAMICCOMBO_V3", {"options": [
                {"key": "on", "inputs": {"required": {
                    "temperature": ["FLOAT", {"default": 0.7}], "top_k": ["INT", {"default": 64}],
                    "top_p": ["FLOAT", {"default": 0.95}], "min_p": ["FLOAT", {"default": 0.05}],
                    "repetition_penalty": ["FLOAT", {"default": 1.05}], "presence_penalty": ["FLOAT", {"default": 0.0}],
                    "seed": ["INT", {"default": 0}]}}},
                {"key": "off", "inputs": {"required": {}}}]}]},
        "optional": {
            "thinking": ["BOOLEAN", {"default": False}],
            "use_default_template": ["BOOLEAN", {"default": True}],
            "mtp": ["COMBO", {"default": "auto", "multiselect": False, "options": ["auto", "off", "2", "3", "4", "5"]}]}},
        "output": ["STRING"], "output_node": True}
    names = ["prompt", "max_length", "sampling_mode", *(f"sampling_mode.{one}" for one in (
        "temperature", "top_k", "top_p", "min_p", "repetition_penalty", "presence_penalty", "seed")),
        "thinking", "use_default_template", "mtp"]
    return {"nodes": [{"id": 53, "type": "TextGenerateV2", "pos": [150, -750], "size": [400, 516], "flags": {}, "order": 14,
                       "mode": 0, "outputs": [], "inputs": [{"name": name, "type": "*", "widget": {"name": name}} for name in names],
                       "widgets_values": ["", 4096, "on", 0.6, 64, 0.95, 0.05, 1, 0, 7, False, True, mtp]}], "links": []}


def test_新版下拉存着数字_不在选项里一样按缺省复位(plugin, comfy) -> None:
    """真机(2026-12-15,5090 上的「MOSS + Krea2 动漫串联」):文件里 `mtp` 存的是数字 `0`,ComfyUI 拒掉整张图
    (`Value not in list: mtp: 0`)。复位此前只认字符串,数字漏了过去。"""
    _module, _Comfy, convert = plugin
    node = convert.to_api(_text_generate_v2(comfy, 0), comfy.state.object_info)["53"]
    assert node["inputs"]["mtp"] == "auto"
    assert node["_meta"][convert.RESET_COMBOS] == ["mtp"], "复位过哪几格要说得出来"
    assert (node["inputs"]["sampling_mode.temperature"], node["inputs"]["sampling_mode.seed"],
            node["inputs"]["use_default_template"]) == (0.6, 7, True), "别的格子不动、也没错位"


def test_新版下拉只差类型的值_换成选项自己的写法_不算复位(plugin, comfy) -> None:
    _module, _Comfy, convert = plugin
    node = convert.to_api(_text_generate_v2(comfy, 2), comfy.state.object_info)["53"]
    assert node["inputs"]["mtp"] == "2", "存着 2 说的就是「2」这一项,不该换成 auto"
    assert convert.RESET_COMBOS not in (node.get("_meta") or {})


def test_多选下拉的值是一张表_不当成旧值复位(plugin, comfy) -> None:
    _module, _Comfy, convert = plugin
    ui = _text_generate_v2(comfy, ["2", "3"])
    comfy.state.object_info["TextGenerateV2"]["input"]["optional"]["mtp"][1]["multiselect"] = True
    node = convert.to_api(ui, comfy.state.object_info)["53"]
    assert convert.RESET_COMBOS not in (node.get("_meta") or {})


def test_老式列表下拉存着没有的文件_照样原样交出去_由提交前检查说话(plugin, comfy) -> None:
    """模型文件那种下拉是老式列表(`[["a.safetensors", ...]]`)。实测:前端**不**纠正它,原样提交、后端回
    `Value not in list: unet_name: ...` —— 圈里常见的那个报错。所以我们也不换(换一个模型就是另一件事了),
    交给 run.preflight 在提交前说清缺哪个文件。"""
    comfy.state.object_info["UNETLoader"] = {"input": {"required": {
        "unet_name": [["krea2_turbo.safetensors", "flux1-dev.safetensors"]]}}, "output": ["MODEL"], "output_node": True}
    ui = {"nodes": [{"id": 1, "type": "UNETLoader", "pos": [0, 0], "size": [240, 60], "flags": {}, "order": 0, "mode": 0,
                     "outputs": [{"name": "MODEL", "type": "MODEL", "links": []}],
                     "inputs": [{"name": "unet_name", "type": "COMBO", "widget": {"name": "unet_name"}}],
                     "widgets_values": ["gone-model.safetensors"]}], "links": []}
    _module, _Comfy, convert = plugin
    node = convert.to_api(ui, comfy.state.object_info)["1"]
    assert node["inputs"]["unet_name"] == "gone-model.safetensors", "老式下拉不动它"
    assert convert.RESET_COMBOS not in (node.get("_meta") or {})


def test_动态下拉展开出来的子输入_读值时就排在模板那一格后面(plugin, comfy) -> None:
    """真机(2026-10-11,常用/minimax-text-image-2-video 的「提示词优化(Qwen3VL)」):`TextGenerate` 的
    `sampling_mode` 是 COMFY_DYNAMICCOMBO_V3,选了 on 之后长出 temperature/top_k/top_p/min_p/repetition_penalty/
    seed/presence_penalty 七格,它们在 `widgets_values` 里**紧跟模板那一格**,后面才是 thinking/use_default_template/mtp。

    此前转换器把「定义里没有、文件里标着 widget」的那几格一律排到最后,于是这些子输入抢了后面三格的位子:
    temperature 的值落到 thinking、top_k 落到 use_default_template、top_p 落到 mtp,而 presence_penalty 拿到了
    mtp 的 'auto' —— ComfyUI 回一句「mtp: 0.95 not in ['auto', ...]」「presence_penalty, auto, could not convert
    string to float」。认值的顺序必须和前端一致。"""
    comfy.state.object_info["TextGenerate"] = {"input": {
        "required": {"clip": ["CLIP"], "prompt": ["STRING", {"multiline": True}], "max_length": ["INT", {"default": 1024}],
                     "sampling_mode": ["COMFY_DYNAMICCOMBO_V3", {"options": [
                         {"key": "on", "inputs": {"required": {"temperature": ["FLOAT", {"default": 0.7}],
                                                               "top_k": ["INT", {"default": 64}],
                                                               "top_p": ["FLOAT", {"default": 0.95}],
                                                               "presence_penalty": ["FLOAT", {"default": 0.0}]}}},
                         {"key": "off", "inputs": {"required": {}}}]}]},
        "optional": {"thinking": ["BOOLEAN", {"default": False}], "use_default_template": ["BOOLEAN", {"default": True}],
                     "mtp": [["auto", "off", "2", "3", "4", "5"]]}},
        "output": ["STRING"], "output_node": True}
    comfy.state.object_info["LoadClip"] = {"input": {"required": {"clip_name": [["qwen3vl.safetensors"]]}}, "output": ["CLIP"]}
    ui = {"nodes": [
        {"id": 1, "type": "LoadClip", "pos": [0, 0], "size": [200, 60], "flags": {}, "order": 0, "mode": 0,
         "outputs": [{"name": "CLIP", "type": "CLIP", "links": [1]}], "widgets_values": ["qwen3vl.safetensors"]},
        {"id": 22, "type": "TextGenerate", "pos": [300, 0], "size": [240, 300], "flags": {}, "order": 1, "mode": 0,
         "outputs": [{"name": "STRING", "type": "STRING", "links": []}],
         "inputs": [{"name": "clip", "type": "CLIP", "link": 1},
                    {"name": "prompt", "type": "STRING", "widget": {"name": "prompt"}},
                    {"name": "max_length", "type": "INT", "widget": {"name": "max_length"}},
                    {"name": "sampling_mode", "type": "COMBO", "widget": {"name": "sampling_mode"}},
                    {"name": "sampling_mode.temperature", "type": "FLOAT", "widget": {"name": "sampling_mode.temperature"}},
                    {"name": "sampling_mode.top_k", "type": "INT", "widget": {"name": "sampling_mode.top_k"}},
                    {"name": "sampling_mode.top_p", "type": "FLOAT", "widget": {"name": "sampling_mode.top_p"}},
                    {"name": "sampling_mode.presence_penalty", "type": "FLOAT", "widget": {"name": "sampling_mode.presence_penalty"}},
                    {"name": "thinking", "type": "BOOLEAN", "widget": {"name": "thinking"}},
                    {"name": "use_default_template", "type": "BOOLEAN", "widget": {"name": "use_default_template"}},
                    {"name": "mtp", "type": "COMBO", "widget": {"name": "mtp"}}],
         "widgets_values": ["一个好看的女孩子", 1024, "on", 0.7, 64, 0.95, 0, False, True, "auto"]}],
        "links": [[1, 1, 0, 22, 0, "CLIP"]]}
    _module, _Comfy, convert = plugin
    inputs = convert.to_api(ui, comfy.state.object_info)["22"]["inputs"]
    assert inputs["sampling_mode.temperature"] == 0.7 and inputs["sampling_mode.top_k"] == 64
    assert inputs["sampling_mode.top_p"] == 0.95 and inputs["sampling_mode.presence_penalty"] == 0
    assert inputs["thinking"] is False and inputs["use_default_template"] is True and inputs["mtp"] == "auto", \
        "模板之后的那三格拿的是自己的值"


def test_文件里没标的动态下拉_也按选中的那一项展开子输入(plugin, comfy) -> None:
    """真机(2026-11-10,ComfyUI 0.44 官方模板 image_flux3_klein_distilled_image_edit):「Set Reference Multi Latent」的
    `resolution` 是 COMFY_DYNAMICCOMBO_V3,新版前端存的图里它**不在 node.inputs 里标 widget**,`widgets_values` 是
    `["resize", 1]`。此前只认标了的模板,这一格整个漏掉,ComfyUI 回「execute() missing 1 required positional argument:
    'resolution'」。没标的动态下拉照样是一格 widget,子输入按选中那一项的声明展开。"""
    comfy.state.object_info["ReferenceMultiLatent"] = {"input": {
        "required": {"positive": ["CONDITIONING", {}],
                     "resolution": ["COMFY_DYNAMICCOMBO_V3", {"options": [
                         {"key": "keep resolution", "inputs": {"required": {}}},
                         {"key": "resize", "inputs": {"required": {"megapixels": ["FLOAT", {"default": 1.0}]}}}]}]},
        "optional": {"vae": ["VAE", {}]}}, "output": ["CONDITIONING"]}
    comfy.state.object_info["Cond"] = {"input": {"required": {}}, "output": ["CONDITIONING"]}
    ui = {"nodes": [
        {"id": 1, "type": "Cond", "pos": [0, 0], "size": [100, 60], "flags": {}, "order": 0, "mode": 0,
         "outputs": [{"name": "CONDITIONING", "type": "CONDITIONING", "links": [1]}], "widgets_values": []},
        {"id": 17, "type": "ReferenceMultiLatent", "pos": [200, 0], "size": [200, 100], "flags": {}, "order": 1, "mode": 0,
         "inputs": [{"name": "positive", "type": "CONDITIONING", "link": 1}],
         "outputs": [{"name": "positive", "type": "CONDITIONING", "links": []}], "widgets_values": ["resize", 1.5]}],
        "links": [[1, 1, 0, 17, 0, "CONDITIONING"]]}
    _module, _Comfy, convert = plugin
    inputs = convert.to_api(ui, comfy.state.object_info)["17"]["inputs"]
    assert inputs["resolution"] == "resize" and inputs["resolution.megapixels"] == 1.5
    ui["nodes"][1]["widgets_values"] = ["keep resolution"]
    inputs = convert.to_api(ui, comfy.state.object_info)["17"]["inputs"]
    assert inputs["resolution"] == "keep resolution" and "resolution.megapixels" not in inputs


def test_缺节点的API格式_值和连线也留着(plugin, comfy) -> None:
    api = {"1": {"class_type": "CR Prompt Text", "inputs": {"prompt": "猫", "extra": 3}},
           "2": {"class_type": "CLIPTextEncode", "inputs": {"text": ["1", 0], "clip": ["3", 1]}},
           "3": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "v1-5.ckpt"}}}
    out = _inspect(plugin, comfy, text=json.dumps(api))
    nodes = {node["type"]: node for node in out["workflow"]["nodes"]}
    assert nodes["CR Prompt Text"]["widgets_values"] == ["猫", 3]
    assert nodes["CR Prompt Text"]["outputs"][0]["links"], "缺的节点的输出口照连线补出来"
    text_input = next(one for one in nodes["CLIPTextEncode"]["inputs"] if one["name"] == "text")
    assert text_input["widget"] == {"name": "text"} and text_input["link"] is not None, "接了线的 widget 变成输入口"
    assert out["missing_nodes"][0]["type"] == "CR Prompt Text"


def test_PNG里的工作流_界面格式优先_只有prompt时按API格式(plugin, comfy) -> None:
    both = _png({"prompt": json.dumps(TXT2IMG_API), "workflow": json.dumps(UI_FLOW)})
    out = _inspect(plugin, comfy, data=_b64(both), filename="ComfyUI_00012_.png")
    assert out["source"] == "png" and out["format"] == "ui" and out["suggested_path"] == "ComfyUI_00012_.json"
    only_prompt = _png({"prompt": json.dumps(TXT2IMG_API, ensure_ascii=False)}, itxt=True)
    out = _inspect(plugin, comfy, data=_b64(only_prompt), filename="mosael.png")
    assert out["source"] == "png" and out["format"] == "api" and len(out["workflow"]["nodes"]) == 7
    assert any("没有布局" in note for note in out["notes"])


def test_WebP的EXIF里的工作流(plugin, comfy) -> None:
    data = _webp({0x010F: "workflow:" + json.dumps(UI_FLOW), 0x0110: "prompt:" + json.dumps(TXT2IMG_API)})
    out = _inspect(plugin, comfy, data=_b64(data), filename="x.webp")
    assert out["source"] == "webp" and out["format"] == "ui"


def test_压缩包里取第一张_另外几张写在说明里(plugin, comfy) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("__MACOSX/._a.json", b"junk")
        archive.writestr("readme.txt", "说明")
        archive.writestr("flows/a.json", json.dumps(UI_FLOW))
        archive.writestr("flows/b.json", json.dumps(TXT2IMG_API))
    out = _inspect(plugin, comfy, data=_b64(buffer.getvalue()), filename="pack.zip")
    assert out["source"] == "zip" and out["format"] == "ui" and out["suggested_path"] == "a.json"
    assert any("b.json" in note for note in out["notes"])


def test_链接_这台ComfyUI自己的地址去取_别的站不替你去取(plugin, comfy) -> None:
    url = f"{comfy.url}/api/userdata/workflows%2Fportrait.json"
    out = _inspect(plugin, comfy, url=url)
    assert out["source"] == "url" and out["format"] == "ui" and out["suggested_path"] == "portrait (1).json"
    module, Comfy, _convert = plugin
    from lines import ComfyError

    with pytest.raises(ComfyError, match="下载下来拖进来"):
        module.inspect_import({"op": "inspect_import", "url": "https://example.com/flow.json"}, Comfy(comfy.url), "zh")


def test_网页不是文件_说清楚(plugin, comfy) -> None:
    comfy.state.static["/some/page"] = ("text/html; charset=utf-8", b"<html>workflow page</html>")
    module, Comfy, _convert = plugin
    from lines import ComfyError

    with pytest.raises(ComfyError, match="网页"):
        module.inspect_import({"op": "inspect_import", "url": f"{comfy.url}/some/page"}, Comfy(comfy.url), "zh")


@pytest.mark.parametrize("payload", [
    {"text": "随便写的几个字"},
    {"text": json.dumps({"hello": "world"})},
    {"data": _b64(_png({"parameters": "a cat, steps: 20"})), "filename": "sd-webui.png"},
])
def test_不是工作流的东西说清楚(plugin, comfy, payload) -> None:
    module, Comfy, _convert = plugin
    from lines import ComfyError

    with pytest.raises(ComfyError, match="认不出"):
        module.inspect_import({"op": "inspect_import", **payload}, Comfy(comfy.url), "zh")


def test_存进workflows_不覆盖_撞名给建议名(plugin, comfy) -> None:
    module, Comfy, _convert = plugin
    clash = module.save_workflow({"path": "portrait.json", "content": json.dumps(UI_FLOW)}, Comfy(comfy.url), "zh")
    assert clash == {"conflict": True, "suggestion": "portrait (1).json"}
    done = module.save_workflow({"path": "导入/人像.json", "content": json.dumps(UI_FLOW)}, Comfy(comfy.url), "zh")
    assert done == {"path": "导入/人像.json"}
    assert comfy.state.workflows["导入/人像.json"]["nodes"] == UI_FLOW["nodes"]
    writes = [one for one in comfy.state.calls if one[0] == "WRITE"]
    assert len(writes) == 2 and all(one[2]["overwrite"] is False for one in writes)
    with pytest.raises(Exception, match="不是一个能用的工作流路径"):
        module.save_workflow({"path": "../出去.json", "content": json.dumps(UI_FLOW)}, Comfy(comfy.url), "zh")
    with pytest.raises(Exception, match="不是一张界面格式的工作流"):
        module.save_workflow({"path": "x.json", "content": json.dumps(TXT2IMG_API)}, Comfy(comfy.url), "zh")


def test_装节点包_经Manager排队_registry里的按latest_git上的按unknown_装完说要重启(plugin, comfy) -> None:
    module, Comfy, _convert = plugin
    events: list[dict[str, Any]] = []
    out = module.install_nodes({"packs": ["ComfyUI_Comfyroll_CustomNodes", "https://github.com/someone/ComfyUI-Only-On-Git"]},
                               Comfy(comfy.url), "zh", events.append)
    tasks = [one[2] for one in comfy.state.calls if one[1] == "/v2/manager/queue/task"]
    assert [task["kind"] for task in tasks] == ["install", "install"]
    assert tasks[0]["params"] == {"id": "ComfyUI_Comfyroll_CustomNodes", "version": "latest", "selected_version": "latest",
                                  "mode": "cache", "channel": "default"}
    assert tasks[1]["params"]["id"] == "ComfyUI-Only-On-Git" and tasks[1]["params"]["selected_version"] == "unknown"
    assert out["installed"] == ["ComfyUI_Comfyroll_CustomNodes", "https://github.com/someone/ComfyUI-Only-On-Git"]
    assert out["restart"] is True
    assert any("重启" in (one.get("message") or "") for one in events)


def test_Manager的安全策略拒绝装节点_说人话和下一步(plugin, comfy) -> None:
    comfy.state.manager_outcome = "policy"
    module, Comfy, _convert = plugin
    from lines import ComfyError

    with pytest.raises(ComfyError, match="personal_cloud"):
        module.install_nodes({"packs": ["ComfyUI_Comfyroll_CustomNodes"]}, Comfy(comfy.url), "zh", lambda _event: None)
    assert any(MANAGER_POLICY_MESSAGE.split("\n")[0][:30] in entry["m"] for entry in comfy.state.log_entries)


def test_没装Manager_装不了_说怎么手动装(plugin, comfy) -> None:
    comfy.state.manager = None
    module, Comfy, _convert = plugin
    from lines import ComfyError

    with pytest.raises(ComfyError, match="custom_nodes"):
        module.install_nodes({"packs": ["ComfyUI_Comfyroll_CustomNodes"]}, Comfy(comfy.url), "zh", lambda _event: None)


def test_重启_经Manager_等它停下再起来(plugin, comfy) -> None:
    comfy.state.reboot_down_polls = 3
    module, Comfy, _convert = plugin
    out = module.reboot({"op": "reboot"}, Comfy(comfy.url), "zh")
    assert out == {"back": True}
    reboots = [one for one in comfy.state.calls if one[1] == "/v2/manager/reboot"]
    assert len(reboots) == 1 and reboots[0][2] == {}, "POST 带 JSON 正文(Manager 拒绝简单表单 POST)"


def test_本机服务_不经Manager重启_请宿主停了再起(plugin, comfy, monkeypatch) -> None:
    """宿主起停的本机服务(ADR 0041,宿主经 MOSAEL_LOCAL_SERVICE 告诉插件):Manager 在 Windows 上重启是另起一个进程、
    旧的退出,宿主会以为它崩了、再也停不掉它 —— 插件交回 host_restart,一个请求都不发给 Manager。"""
    monkeypatch.setenv("MOSAEL_LOCAL_SERVICE", "comfyui")
    module, Comfy, _convert = plugin
    assert module.reboot({"op": "reboot"}, Comfy(comfy.url), "zh") == {"host_restart": True}
    assert not [one for one in comfy.state.calls if one[1].startswith("/v2/manager")]


def test_Manager不让重启_说为什么(plugin, comfy) -> None:
    comfy.state.manager_reboot_allowed = False
    module, Comfy, _convert = plugin
    from lines import ComfyError

    with pytest.raises(ComfyError, match="security_level"):
        module.reboot({"op": "reboot"}, Comfy(comfy.url), "zh")


def test_图上写了要哪一版_装的时候交给_Manager_git_commit_或没写就说会装最新(plugin, comfy) -> None:
    """`ver` 是 semver 时安装把版本交给 Manager;是 git commit 时没有版本可选(`unknown`,按 git 最新装);
    没写就 `latest`。此前一律 `latest` —— 图上要 1.4.7 也装最新,装完还是对不上。"""
    module, Comfy, _convert = plugin
    events: list[dict[str, Any]] = []
    out = module.install_nodes({"packs": ["comfyui-wanvideowrapper"], "versions": {"comfyui-wanvideowrapper": "1.4.7"}},
                               Comfy(comfy.url), "zh", events.append)
    tasks = [one[2] for one in comfy.state.calls if one[1] == "/v2/manager/queue/task"]
    assert tasks[-1]["params"] == {"id": "comfyui-wanvideowrapper", "version": "1.4.7", "selected_version": "1.4.7",
                                   "mode": "cache", "channel": "default"}
    assert out["installed"] == ["comfyui-wanvideowrapper"]

    commit = "3f1a2b4c5d6e7f8091a2b3c4d5e6f708192a3b4c"
    module.install_nodes({"packs": ["comfyui-wanvideowrapper"], "versions": {"comfyui-wanvideowrapper": commit}},
                         Comfy(comfy.url), "zh", events.append)
    tasks = [one[2] for one in comfy.state.calls if one[1] == "/v2/manager/queue/task"]
    assert tasks[-1]["params"]["selected_version"] == "unknown", "git commit 不是版本号:按 git 装"
    assert any("git" in (one.get("message") or "") for one in events), "说清这一版钉不住"

    module.install_nodes({"packs": ["ComfyUI_Comfyroll_CustomNodes"]}, Comfy(comfy.url), "zh", events.append)
    tasks = [one[2] for one in comfy.state.calls if one[1] == "/v2/manager/queue/task"]
    assert tasks[-1]["params"]["version"] == "latest", "图上没写要哪一版:装 latest"
    assert any("latest" in (one.get("message") or "") for one in events), "不能选版本时明说会装 latest"


def test_随插件的官方工作流范例_列出全部和缺项(plugin, comfy) -> None:
    _module, Comfy, _convert = plugin
    import bundled

    status = bundled.status(Comfy(comfy.url), "zh")

    assert status["id"] == "official_comfyui_examples"
    assert status["folder"] == "mosael/examples"
    #: H3 长片 / 数字人四张、H3 对白(角色参考嗓音,漫剧)一张、H3 Image 文生图一张;关键帧四张:Krea2 两段式(1.29.0,
    #: 推荐)、白模机位 + 人物 + 场景(1.26.1),人物三视图 + 场景图两张(1.26.0)。
    assert [one["file"] for one in status["workflows"]] == [
        "minimax_h3_open.json", "minimax_h3_continue.json", "minimax_h3_talk_open.json", "minimax_h3_talk_continue.json",
        "minimax_h3_dialogue_voice.json", "minimax_h3_image_t2i.json",
        "krea2_keyframe_two_stage.json", "flux3_keyframe_blockout.json", "flux3_keyframe_scene_character.json", "moss_keyframe_scene_character.json",
    ]
    assert all(one["path"].startswith("mosael/examples/") and not one["installed"] for one in status["workflows"])
    assert all(one["file"] and one["description"] for one in status["workflows"])
    #: 假 ComfyUI 的 object_info 里没有 H3/VRGDG/FLUX.3/MOSS 节点,所以每张都应报缺——这正是运行前要说的东西。
    assert all(one["missing_nodes"] for one in status["workflows"])
    assert all("problem" in one for one in status["workflows"])


def test_H3_Image_文生图范例只走图像模型_单帧采样_模型和参数都钉住() -> None:
    """新的 MiniMax H3 Image 权重不是 H3 视频模型:加载器、VAE、条件节点和 6 步采样都照官方 graph。"""
    path = Path(__file__).resolve().parents[2] / "plugins/bundled/comfyui/workflows/examples/minimax_h3_image_t2i.json"
    graph = json.loads(path.read_text(encoding="utf-8"))
    nodes = {node["type"]: node for node in graph["nodes"]}

    assert set(nodes) == {
        "UNETLoader", "CLIPLoader", "VAELoader", "MiniMaxH3ImageConditioning",
        "ConditioningZeroOut", "KSampler", "VAEDecode", "SaveImage", "MarkdownNote",
        "TextGenerateV2", "PrimitiveBoolean", "PrimitiveStringMultiline", "ComfySwitchNode", "ResolutionSelector",
    }
    assert nodes["UNETLoader"]["widgets_values"][0] == "minimax_h3_image_pruned_int8_convrot.safetensors"
    clip_loaders = [node for node in graph["nodes"] if node["type"] == "CLIPLoader"]
    assert {node["widgets_values"][0] for node in clip_loaders} == {
        "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "qwen3.5_9b_int8_convrot.safetensors",
    }
    assert all(node["widgets_values"][1] == "minimax" for node in clip_loaders)
    assert nodes["VAELoader"]["widgets_values"] == ["minimax_h3_image_vae_fp16.safetensors"]
    conditioning = nodes["MiniMaxH3ImageConditioning"]
    assert [item["name"] for item in conditioning["inputs"]] == ["clip", "vae", "prompt", "width", "height"], \
        "文生图不带参考图口"
    assert all(not item["name"].startswith("images.") for item in conditioning["inputs"])
    assert conditioning["widgets_values"][1:] == [4096, 4096]
    assert nodes["KSampler"]["widgets_values"] == [42, "fixed", 6, 1, "euler", "simple", 1]
    assert nodes["ResolutionSelector"]["widgets_values"] == ["1:1 (Square)", 16, 32]
    assert nodes["TextGenerateV2"]["widgets_values"][1] == 768, "提示词扩写上限"
    assert nodes["PrimitiveBoolean"]["widgets_values"] == [True], "默认开启提示词扩写"

    node_ids = {node["id"] for node in graph["nodes"]}
    for link_id, source, source_slot, target, target_slot, kind in graph["links"]:
        assert source in node_ids and target in node_ids, "连线两端都得是图里的节点"
        assert source_slot >= 0 and target_slot >= 0 and kind
        assert link_id


def test_已装范例和插件版本不同会标出_确认覆盖后写回新版(plugin, comfy) -> None:
    """插件升级了范例,已装的那份不能一直静默停在旧版。状态按内容摘要判「有更新」,覆盖只写选中的那张。"""
    _module, Comfy, _convert = plugin
    import bundled

    client = Comfy(comfy.url)
    path = "mosael/examples/minimax_h3_image_t2i.json"
    first = bundled.install({"files": ["minimax_h3_image_t2i.json"]}, client, "zh")
    assert first["installed"] == [path]
    assert next(one for one in first["workflows"] if one["path"] == path)["outdated"] is False

    comfy.state.userdata_put(f"workflows/{path}", {"nodes": [], "links": []})
    status = bundled.status(client, "zh")
    row = next(one for one in status["workflows"] if one["path"] == path)
    assert row["installed"] is True and row["outdated"] is True

    skipped = bundled.install({"files": ["minimax_h3_image_t2i.json"]}, client, "zh")
    assert skipped["installed"] == [] and skipped["updated"] == [] and skipped["skipped"] == [path], \
        "默认仍不覆盖"

    updated = bundled.install({"files": ["minimax_h3_image_t2i.json"], "overwrite": True}, client, "zh")
    assert updated["updated"] == [path] and updated["installed"] == []
    assert comfy.state.userdata_get(f"workflows/{path}")["nodes"], "写回的是插件里的图,不是空壳"
    row = next(one for one in updated["workflows"] if one["path"] == path)
    assert row["outdated"] is False


def test_白模关键帧范例_白模必填且排第一_其余两位可选_都接进参考节点() -> None:
    """整片按「白模 → 主角 → 地点」交参考图(ADR 0097 修订二)。插件按读图节点的 id 先后排参考位,所以钉住:
    白模那一位 id 最小、必填;后两位可选(没有主角的镜头只交白模 + 地点);三个都接进 `ReferenceMultiLatent`。"""
    path = Path(__file__).resolve().parents[2] / "plugins/bundled/comfyui/workflows/examples/flux3_keyframe_blockout.json"
    graph = json.loads(path.read_text(encoding="utf-8"))
    loaders = sorted((n for n in graph["nodes"] if n["type"] in ("LoadImage", "Optional Load Image")), key=lambda n: n["id"])

    assert [n["type"] for n in loaders] == ["LoadImage", "Optional Load Image", "Optional Load Image"]
    assert loaders[0]["title"].startswith("白模机位")
    reference = next(n for n in graph["nodes"] if n["type"] == "ReferenceMultiLatent")
    wired = {link[1] for link in graph["links"] if link[3] == reference["id"] and link[5] == "IMAGE"}
    assert wired == {n["id"] for n in loaders}


def test_Krea2_两段式关键帧范例_白模排第一_三位都有图才精绘_宿主提示词只写进构图那一格() -> None:
    """FLUX.3 一次吃三张图,全景镜头偶尔拼成四宫格;两段式先由 Qwen-Image 2.1 照白模出草图,再由 Krea2 照三视图精绘。
    宿主按「白模 → 主角 → 地点」交图、缺的不占位:第三位有图才说明第二张是人,否则直接交草图(空镜交给 Krea2 会被添上人)。
    精绘那一句固定,经 StringConcatenate 接进去 —— 插件只把构图那一格认成提示词。"""
    path = Path(__file__).resolve().parents[2] / "plugins/bundled/comfyui/workflows/examples/krea2_keyframe_two_stage.json"
    ui = json.loads(path.read_text(encoding="utf-8"))
    nodes = {node["id"]: node for node in ui["nodes"]}
    #: link = [id, 上游节点, 上游槽, 下游节点, 下游槽, 类型]
    into = {(link[3], link[4]): (link[1], link[2]) for link in ui["links"]}

    def upstream(node: dict, name: str) -> tuple[dict, int]:
        slot = next(i for i, one in enumerate(node["inputs"]) if one["name"] == name)
        source, out = into[(node["id"], slot)]
        return nodes[source], out

    loaders = sorted((n for n in ui["nodes"] if n["type"] in ("LoadImage", "Optional Load Image")), key=lambda n: n["id"])
    assert [n["type"] for n in loaders] == ["LoadImage", "Optional Load Image", "Optional Load Image"]
    assert loaders[0]["title"].startswith("白模机位")

    switch = next(n for n in ui["nodes"] if n["type"] == "ComfySwitchNode")
    assert upstream(switch, "switch") == (loaders[2], 2), "第三位有没有图(has_image)决定精不精绘"
    finished, _ = upstream(switch, "on_true")
    draft, _ = upstream(switch, "on_false")
    assert finished["type"] == draft["type"] == "VAEDecode" and finished is not draft
    save = next(n for n in ui["nodes"] if n["type"] == "SaveImage")
    assert upstream(save, "images")[0] is switch

    #: 宿主的提示词只写进构图那一格(字面量);精绘那一句从 StringConcatenate 接进去,插件追不到它
    qwen = next(n for n in ui["nodes"] if n["type"] == "TextEncodeQwenImage21")
    assert not any(one["name"] == "prompt" and one.get("link") is not None for one in qwen["inputs"])
    finish = next(n for n in ui["nodes"] if n["type"] == "Krea2EditGroundedEncode" and n.get("title"))
    assert upstream(finish, "prompt")[0]["type"] == "StringConcatenate"
    #: 每个加载器都带官方文件名的下载地址(ComfyUI 缺模型时按它提示下载)
    for node in ui["nodes"]:
        if node["type"] in ("UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly"):
            [model] = node["properties"]["models"]
            assert model["name"] == node["widgets_values"][0] and model["url"].startswith("https://huggingface.co/")


def test_按选择安装只写选中的_再装不会覆盖(plugin, comfy) -> None:
    _module, Comfy, _convert = plugin
    import bundled

    picked = ["minimax_h3_open.json", "minimax_h3_talk_open.json"]
    first = bundled.install({"files": picked}, Comfy(comfy.url), "zh")
    assert len(first["installed"]) == 2
    assert first["skipped"] == []
    assert all(comfy.state.userdata_get(f"workflows/mosael/examples/{Path(path).name}") for path in first["installed"])

    second = bundled.install({"files": picked}, Comfy(comfy.url), "zh")
    assert second["installed"] == []
    assert len(second["skipped"]) == 2

    #: 没勾的不会因为“整组安装”顺手写进去。
    assert not comfy.state.userdata_get("workflows/mosael/examples/minimax_h3_continue.json")


def test_一张人像加一段驱动音频的视频图_声明说话照片_读上一段状态的不算(plugin) -> None:
    """资产页「让它说话」只列声明了 speech-to-video 的模型(ADR 0028)。ComfyUI 上的 H3 数字人工作流一张人像 + 一段音频
    就能说话,此前却只声明了文生视频 / 参考生视频,对话框说「还没有会说话照片的视频模型」(维护者截图)。"""
    import graph

    plain = {"1": {"class_type": "LoadImage", "inputs": {}}, "2": {"class_type": "LoadAudio", "inputs": {}}}
    assert graph.speaks_a_photo(plain, {"reference_image": 1, "driving_audio": 1})
    assert graph.speaks_a_photo(plain, {"first_frame": 1, "driving_audio": 1})
    #: 接着上一段说的(读潜空间):单独一张图 + 一段音频跑不起来
    continuing = {**plain, "3": {"class_type": "VRGDG_MiniMaxH3LoadLatent", "inputs": {}}}
    assert not graph.speaks_a_photo(continuing, {"reference_image": 1, "driving_audio": 1})
    #: 没有驱动音频、两张图、还要一段原片的,都不是说话照片
    assert not graph.speaks_a_photo(plain, {"reference_image": 1})
    assert not graph.speaks_a_photo(plain, {"reference_image": 2, "driving_audio": 1})
    assert not graph.speaks_a_photo(plain, {"reference_image": 1, "driving_audio": 1, "source_video": 1})
