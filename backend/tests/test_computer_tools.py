"""Computer Use 的三个工具(ADR 0123):`computer_apps` / `computer_observe` 纯读,`computer_act` 开卡。

钉四件事:

  · 工具表里只剩这三个,读的两个不开卡、子智能体拿得到,动手的那个进确认类;
  · observe 的截图以**图片内容块**交给模型(不是塞进 JSON 的 base64),同一张图另存一份素材 ——
    只进工具行明细,不进答案区;
  · 入库失败不影响模型看见那张图;
  · 不在桌面版里时,回来的是一句说清「在哪儿能用」的人话。
"""

from __future__ import annotations

import base64
import io
import json

import pytest

from app import agent_tools
from app.agent_tools import computer
from app.agent_tools.registry import ImageContent, TextContent
from app.domain.agent import computer_use, result_images
from tests.util import fresh_client


def _png(width: int = 32, height: int = 20) -> bytes:
    """当场画一张 PNG —— 不读磁盘、不碰屏幕。"""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (24, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def _frame(**extra) -> dict:
    return {
        "frame_id": "f1",
        "target": {"kind": "desktop", "app": "Notes", "window_id": 7},
        "width": 32,
        "height": 20,
        "image": base64.b64encode(_png()).decode("ascii"),
        "tree": [{"ref": "e1", "role": "Button", "name": "Save", "box": [1, 2, 3, 4]}],
        "ocr": [{"text": "Save", "box": [1, 2, 3, 4]}],
        "notes": [],
        **extra,
    }


def test_the_toolset_is_three_verbs_two_reads_and_one_card() -> None:
    tools = {tool["name"]: tool for tool in fresh_client().get("/api/agent/tools").json()}

    assert sorted(name for name in tools if name.startswith("computer_")) == ["computer_act", "computer_apps", "computer_observe"]
    for name in ("computer_apps", "computer_observe"):
        assert tools[name]["read_only"] is True, name
        assert tools[name]["confirmation"] is False, name
        assert name in agent_tools.READ_ONLY_TOOLS
    assert tools["computer_act"]["confirmation"] is True
    assert "computer_act" in agent_tools.CONFIRMATION_TOOLS
    assert "computer_act" not in agent_tools.READ_ONLY_TOOLS

    assert set(tools["computer_observe"]["parameters"]["properties"]) == {"target", "include"}
    assert set(tools["computer_act"]["parameters"]["properties"]) == {"target", "frame_id", "steps", "consequential"}


def test_observe_hands_the_model_text_plus_one_image_block(monkeypatch) -> None:
    """进程内 MCP 客户端(Claude CLI 那一路)拿到的是标准内容块:帧的文字一块,图单独一块。"""
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _frame())
    monkeypatch.setattr(computer, "default_workspace_id", lambda: (_ for _ in ()).throw(RuntimeError("no caller")))

    blocks = computer.computer_observe("mosael")

    assert isinstance(blocks[0], TextContent) and isinstance(blocks[1], ImageContent) and len(blocks) == 2
    text = json.loads(blocks[0].text)
    assert text["frame_id"] == "f1" and text["tree"][0]["ref"] == "e1"
    assert "image" not in text, "base64 不该塞进文字里"
    assert "screenshot_asset_id" not in text, "没有调用方上下文:跳过入库,图照常给模型"
    assert base64.b64decode(blocks[1].data) == _png()


def test_observe_without_a_screenshot_is_text_only(monkeypatch) -> None:
    """看不见图的模型只取 tree / ocr:没有图就没有图片块,也不入库。"""
    frame = _frame()
    frame.pop("image")
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: frame)

    blocks = computer.computer_observe("mosael", ["tree", "ocr"])

    assert len(blocks) == 1
    assert json.loads(blocks[0].text)["ocr"][0]["text"] == "Save"


def test_the_same_png_is_kept_as_an_asset_but_not_as_an_answer(monkeypatch) -> None:
    """「模型看得到」和「用户看得到」是两回事:images 只给模型,所以同一份 PNG 落一份素材、把 id 交回。
    键名是单数的 `screenshot_asset_id`,前端结果区不认它 —— 过程里的一眼不是这一轮的产出。"""
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _frame())
    monkeypatch.setattr(computer, "default_workspace_id", lambda: workspace)

    body = client.post("/api/agent/tools/computer_observe", json={"arguments": {"target": {"app": "Notes"}}}).json()

    assert len(body["images"]) == 1
    assert "produced_asset_ids" not in body["result"]
    asset = client.get(f"/api/assets/{body['result']['screenshot_asset_id']}").json()
    assert (asset["workspace_id"], asset["source"], asset["name"]) == (workspace, "captured", "Notes 截图")
    assert client.get(f"/api/assets/{asset['id']}/file").content == _png()


def test_a_failing_asset_import_does_not_hide_the_frame(monkeypatch) -> None:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _frame())
    monkeypatch.setattr(computer, "default_workspace_id", lambda: workspace)
    monkeypatch.setattr(result_images, "import_binary_asset", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("素材库拒收")))

    body = client.post("/api/agent/tools/computer_observe", json={"arguments": {"target": "mosael"}}).json()

    assert body["result"]["frame_id"] == "f1"
    assert "screenshot_asset_id" not in body["result"]
    assert len(body["images"]) == 1


def test_apps_lists_what_the_bridge_reports(monkeypatch) -> None:
    rows = [{"app": "Mosael", "target": "mosael", "windows": [], "protected": False}]
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: {"apps": rows})

    body = fresh_client().post("/api/agent/tools/computer_apps", json={"arguments": {}}).json()

    assert body["result"] == {"apps": rows}


@pytest.mark.parametrize(("tool", "arguments"), [("computer_apps", {}), ("computer_observe", {"target": "mosael"})])
def test_without_the_desktop_bridge_the_error_says_where_it_works(monkeypatch, tool: str, arguments: dict) -> None:
    monkeypatch.delenv("MOSAEL_HOST_BRIDGE_PORT", raising=False)
    monkeypatch.delenv("MOSAEL_HOST_BRIDGE_TOKEN", raising=False)

    response = fresh_client().post(f"/api/agent/tools/{tool}", json={"arguments": arguments})

    assert response.status_code == 200, response.text
    error = response.json()["error"]
    assert "Traceback" not in error
    assert "desktop app" in error


def test_a_bad_target_is_a_sentence_not_a_traceback() -> None:
    response = fresh_client().post("/api/agent/tools/computer_observe", json={"arguments": {"target": {"app": ""}}})

    assert response.status_code == 200, response.text
    assert 'target must be "mosael"' in response.json()["error"]
