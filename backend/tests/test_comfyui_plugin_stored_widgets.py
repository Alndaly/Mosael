"""工作流文件里控件值存了两份时(`widgets_values` 按位置、`widgets_values_named` 按名字),认哪一份、怎么改。

页面的规则是真机量出来的(ComfyUI 前端 1.59.6,见 stored_widgets 的模块说明):有按名字那份就只认它。我们读的要和页面上
看到的一样,写的要两份都改到 —— 内置的关键帧范例只改过按位置那份,在新版页面里打开还是模板原来的提示词;从模板库打开的
官方模板换成了这台机器上有的模型文件,页面上看到的却还是旧文件名。
"""

from __future__ import annotations

import copy
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "plugins" / "bundled" / "comfyui"
TOOLS = PLUGIN / "tools"
EXAMPLES = sorted((PLUGIN / "workflows" / "examples").glob("*.json"))

OBJECT_INFO: dict[str, Any] = {
    "KSampler": {"input": {"required": {
        "seed": ["INT", {"default": 0, "control_after_generate": True}], "steps": ["INT", {"default": 20}],
        "cfg": ["FLOAT", {"default": 8.0}]}}, "output": ["LATENT"], "output_node": True},
    "UNETLoader": {"input": {"required": {
        "unet_name": [["models/klein_bf16.safetensors"]], "weight_dtype": [["default", "fp8"]]}},
        "output": ["MODEL"], "output_node": True},
}


@pytest.fixture
def tools(monkeypatch) -> Iterator[SimpleNamespace]:
    """插件的模块是裸名字的:用完还原,不留给别的测试。"""
    monkeypatch.syspath_prepend(str(TOOLS))
    before = dict(sys.modules)
    own = {one.stem for one in TOOLS.glob("*.py")}
    for name in own:
        sys.modules.pop(name, None)
    import canvas
    import canvas_edit
    import convert
    import stored_widgets
    import templates

    yield SimpleNamespace(canvas=canvas, canvas_edit=canvas_edit, convert=convert, stored=stored_widgets, templates=templates)
    for name in own:
        sys.modules.pop(name, None)
        if name in before:
            sys.modules[name] = before[name]


def _node(kind: str, positional: Any, named: dict[str, Any] | None = None, **more: Any) -> dict[str, Any]:
    return {"id": 1, "type": kind, "mode": 0, "inputs": [], "outputs": [], "widgets_values": positional,
            **({} if named is None else {"widgets_values_named": named}), **more}


def _inputs(tools: SimpleNamespace, node: dict[str, Any]) -> dict[str, Any]:
    return tools.convert.to_api({"nodes": [node], "links": []}, OBJECT_INFO)["1"]["inputs"]


def test_两份对不上时_跑的是页面上看到的那一份(tools) -> None:
    node = _node("KSampler", [7, "fixed", 33, 4.0], {"seed": 9, "control_after_generate": "increment", "steps": 12, "cfg": 2.0})
    assert _inputs(tools, node) == {"seed": 9, "steps": 12, "cfg": 2.0}


def test_按名字那份缺了一格_用缺省值_不回头按位置找(tools) -> None:
    node = _node("KSampler", [7, "fixed", 33, 4.0], {"seed": 9, "control_after_generate": "increment", "cfg": 2.0})
    assert _inputs(tools, node) == {"seed": 9, "steps": 20, "cfg": 2.0}


def test_节点包在中间加了一格_按名字存的值不错位(tools) -> None:
    """只按位置的话,`steps` 会拿到本属于 `cfg` 的值;新加的那一格是缺省值。"""
    info = copy.deepcopy(OBJECT_INFO)
    info["KSampler"]["input"]["required"] = {"seed": ["INT", {"control_after_generate": True}], "eta": ["FLOAT", {"default": 0.5}],
                                             "steps": ["INT", {"default": 20}], "cfg": ["FLOAT", {"default": 8.0}]}
    node = _node("KSampler", [9, "fixed", 12, 2.0], {"seed": 9, "control_after_generate": "fixed", "steps": 12, "cfg": 2.0})
    assert tools.convert.to_api({"nodes": [node], "links": []}, info)["1"]["inputs"] == {"seed": 9, "eta": 0.5, "steps": 12, "cfg": 2.0}


def test_没有按名字那份的老文件_照旧按位置读(tools) -> None:
    assert _inputs(tools, _node("KSampler", [7, "fixed", 33, 4.0])) == {"seed": 7, "steps": 33, "cfg": 4.0}


def test_扩展自己存成对象的_以它自己那份为准(tools) -> None:
    """VHS 的节点:载入时扩展用自己的对象盖过前端按名字存的那份(真机)。"""
    node = _node("KSampler", {"seed": 1, "steps": 11, "cfg": 3.0}, {"seed": 2, "steps": 22, "cfg": 6.0})
    assert _inputs(tools, node) == {"seed": 1, "steps": 11, "cfg": 3.0}


def test_改一格_在场的每一份都改到(tools) -> None:
    both = _node("KSampler", [7, "fixed", 33, 4.0], {"seed": 7, "control_after_generate": "fixed", "steps": 33, "cfg": 4.0})
    tools.stored.write(both, "steps", 2, 12)
    assert (both["widgets_values"], both["widgets_values_named"]["steps"]) == ([7, "fixed", 12, 4.0], 12)

    old = _node("KSampler", [7])
    tools.stored.write(old, "steps", 2, 12)
    assert old["widgets_values"] == [7, None, 12]
    assert "widgets_values_named" not in old, "老文件不给它补第二份"

    extension = _node("KSampler", {"steps": 1}, {"steps": 1})
    tools.stored.write(extension, "steps", 0, 2)
    assert (extension["widgets_values"], extension["widgets_values_named"]) == ({"steps": 2}, {"steps": 2})


def test_插一格和去一格_两份一起动(tools) -> None:
    node = _node("subgraph", ["a", "c"], {"one": "a", "three": "c"})
    tools.stored.insert(node, "two", 1, "b")
    assert (node["widgets_values"], node["widgets_values_named"]) == (["a", "b", "c"], {"one": "a", "three": "c", "two": "b"})
    tools.stored.remove(node, "one", 0)
    assert (node["widgets_values"], node["widgets_values_named"]) == (["b", "c"], {"three": "c", "two": "b"})


def test_模板换成这台机器上有的模型文件_页面认的那份也换了(tools) -> None:
    content = {"nodes": [_node("UNETLoader", ["klein_bf16.safetensors", "default"],
                               {"unet_name": "klein_bf16.safetensors", "weight_dtype": "default"})], "links": []}
    _models, changes = tools.templates.adapt(content, OBJECT_INFO, "zh")
    node = content["nodes"][0]
    assert len(changes) == 1
    assert node["widgets_values"][0] == node["widgets_values_named"]["unet_name"] == "models/klein_bf16.safetensors"


def test_智能体改一格以后_计划里读到的是新值(tools) -> None:
    """改图的计划先改在副本上、再诊断那份副本:只改按位置那份的话,诊断看到的还是旧值。"""
    node = _node("KSampler", [7, "fixed", 33, 4.0], {"seed": 7, "control_after_generate": "fixed", "steps": 33, "cfg": 4.0})
    planner = tools.canvas_edit._Planner({"nodes": [node], "links": []}, OBJECT_INFO)
    planner.run([{"op": "set_widget", "node": "1", "widget": "steps", "value": 12}], "zh")
    assert planner.changes[0]["before"] == 33
    assert tools.convert.to_api(planner.graph, OBJECT_INFO)["1"]["inputs"]["steps"] == 12


def _nodes(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        if "widgets_values" in value:
            yield value
        for one in value.values():
            yield from _nodes(one)
    elif isinstance(value, list):
        for one in value:
            yield from _nodes(one)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda path: path.stem)
def test_内置范例里存了两份的值_两份一样(path: Path) -> None:
    """改范例时手改的多半是 `widgets_values`;`widgets_values_named` 落下了,新版 ComfyUI 里打开看到的就是旧的提示词和参数。"""
    stale = [f"#{node.get('id')} {node.get('type')}" for node in _nodes(json.loads(path.read_text(encoding="utf-8")))
             if isinstance(node.get("widgets_values_named"), dict) and isinstance(node["widgets_values"], list)
             and list(node["widgets_values_named"].values()) != node["widgets_values"]]
    assert not stale, f"{path.name} 里这几个节点两份值对不上:{stale}"


def test_存着的值只经_stored_widgets_读(tools) -> None:
    """别处直接取 `widgets_values`,就又漏掉按名字那一份。新建节点时写一份全新的不算读。"""
    reads = re.compile(r"""(\.get\(\s*["']widgets_values|=\s*\w+\[["']widgets_values["']\]|in \w+\[["']widgets_values["']\])""")
    found = [one.name for one in sorted(TOOLS.glob("*.py")) if one.name != "stored_widgets.py" and reads.search(one.read_text(encoding="utf-8"))]
    assert not found, f"这些文件绕过了 stored_widgets:{found}"


def test_新建节点的值只有一套排法(tools) -> None:
    """智能体加节点和导入 API 格式的图,排的是同一份:只差「生成后怎样」缺省写什么。"""
    layout = [("seed", OBJECT_INFO["KSampler"]["input"]["required"]["seed"], 1), ("audioUI", None, 0), ("upload", None, 0),
              ("steps", ["INT", {"default": 20}], 0)]
    assert tools.convert.fresh_widget_values(layout, control="randomize") == [0, "randomize", "", "image", 20]
    assert tools.convert.fresh_widget_values(layout, control="fixed", given={"seed": 9}, controls={"seed": "increment"}) \
        == [9, "increment", "", "image", 20]


def test_提升出来的控件_转换_摘要_改图认的是同一批(tools) -> None:
    """标着 widget 的和节点上没列的都算,插口不算;三处都问 subgraphs.promoted_names。"""
    definition = {"id": "sg-1", "name": "组", "inputs": [{"name": "image", "type": "IMAGE"}, {"name": "steps", "type": "INT"},
                                                        {"name": "cfg", "type": "FLOAT"}], "outputs": [], "nodes": [], "links": []}
    node = _node("sg-1", [12, 2.0], inputs=[{"name": "image", "type": "IMAGE", "link": None},
                                            {"name": "cfg", "type": "FLOAT", "widget": {"name": "cfg"}, "link": None}])
    graph = {"nodes": [node], "links": [], "definitions": {"subgraphs": [definition]}}
    assert tools.canvas._promoted(node, definition) == {"steps": 12, "cfg": 2.0}
    planner = tools.canvas_edit._Planner(graph, OBJECT_INFO)
    assert planner.promoted_names(node) == ["steps", "cfg"]
    assert {name for name, (_kind, widget) in planner.inputs_of(node).items() if widget} == {"steps", "cfg"}
