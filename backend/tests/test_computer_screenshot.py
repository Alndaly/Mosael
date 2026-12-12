"""Computer Use P0(ADR 0075):**只读地截 Mosael 自己的窗口**。

这一层要证明的是回路——工具 → 图 → 模型 → 下一步——而不是输入注入。所以这里钉四件事:

  · 它出现在工具清单里,是**只读**的,不在确认类里(截图不改任何东西,不该弹卡);
  · 它经**宿主桥**(Electron 主进程里的 `computer:screenshot`)拿回 PNG,并以图片内容块交给模型,
    而不是把几十万字符的 base64 塞进 JSON;
  · `scale` 真的把大图缩小(测试里不碰真屏幕:桥是替身,PNG 是当场画的);
  · 参数不对时回来的是**一句人话**,不是 traceback。

真屏幕不测(ADR 0075:P0 不引入系统依赖)。
"""

from __future__ import annotations

import base64
import io
import json
import socket
import threading
from pathlib import Path

import pytest
from app.agent_tools.registry import ImageContent, TextContent

from app import agent_tools
from app.agent_tools import computer
from app.domain.agent import computer_use
from tests.util import fresh_client


def _png(width: int, height: int) -> bytes:
    """当场画一张 PNG —— 不读磁盘、不碰屏幕。"""
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (24, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def _shot(width: int, height: int) -> dict:
    return {
        "width": width,
        "height": height,
        "image": base64.b64encode(_png(width, height)).decode("ascii"),
    }


def _tool(client) -> dict:
    tools = {tool["name"]: tool for tool in client.get("/api/agent/tools").json()}
    assert "computer_screenshot" in tools, "computer_screenshot 不在工具清单里"
    return tools["computer_screenshot"]


def test_it_is_a_read_only_tool_with_scale_only() -> None:
    client = fresh_client()
    spec = _tool(client)

    # 只读:子智能体拿得到,而且调用不会立确认卡(截图不改任何东西)。
    assert spec["read_only"] is True
    assert spec["confirmation"] is False
    assert "computer_screenshot" in agent_tools.READ_ONLY_TOOLS
    assert "computer_screenshot" not in agent_tools.CONFIRMATION_TOOLS

    parameters = spec["parameters"]
    assert parameters["type"] == "object"
    #: 只有一个窗口可截 —— 没有"选哪个窗口"这一维(曾经有个 publish 分支,窗口早就不存在了)。
    assert set(parameters["properties"]) == {"scale"}
    assert parameters["properties"]["scale"]["default"] == 1


def test_the_description_says_it_captures_mosael_and_not_the_desktop() -> None:
    """这段说明是模型的路由表:它得知道截的是 **Mosael 自己**,不是桌面 / 别的 App,
    也不需要屏幕录制权限;而且它不会点、不会打字。"""
    client = fresh_client()
    text = _tool(client)["description"].lower()
    assert "mosael" in text
    assert "desktop" in text  # "does NOT capture your desktop"
    assert "screen-recording" in text or "screen recording" in text
    assert "read-only" in text
    assert "click" in text and "type" in text  # 明确说不动输入
    assert "browser_screenshot" in text  # 和「截内嵌网页」那个工具分开


def test_it_goes_through_the_host_bridge_and_returns_an_image_block(monkeypatch) -> None:
    client = fresh_client()
    calls: list[tuple[str, dict]] = []

    def fake_host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        return _shot(640, 480)

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)

    response = client.post("/api/agent/tools/computer_screenshot", json={"arguments": {}})
    assert response.status_code == 200, response.text
    body = response.json()

    assert calls == [("computer:screenshot", {})]
    assert "window" not in body["result"]
    assert (body["result"]["width"], body["result"]["height"]) == (640, 480)
    assert body["result"]["scale"] == 1

    images = body["images"]
    assert len(images) == 1
    assert images[0]["mime_type"] == "image/png"
    assert base64.b64decode(images[0]["data"]) == _png(640, 480)


def test_zoom_crops_the_full_screenshot_and_reports_the_source(monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(100, 80))

    shot = computer_use.zoom([10, 20, 60, 50])

    assert (shot["width"], shot["height"]) == (50, 30)
    assert (shot["source_width"], shot["source_height"]) == (100, 80)
    assert shot["region"] == [10, 20, 60, 50]
    assert base64.b64decode(shot["image"])


def test_zoom_rejects_a_region_outside_the_screenshot(monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(100, 80))
    with pytest.raises(computer_use.ComputerUseError, match="outside"):
        computer_use.zoom([10, 20, 200, 50])


def test_the_element_list_uses_the_same_scale_as_the_picture(monkeypatch) -> None:
    client = fresh_client()
    shot = _shot(1600, 1200)
    shot["elements"] = [
        {"role": "button", "name": "保存", "x": 100, "y": 200, "width": 80, "height": 40, "disabled": False, "token": "snap-1:0"},
    ]
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: shot)

    response = client.post(
        "/api/agent/tools/computer_screenshot",
        json={"arguments": {"scale": 0.25}},
    )
    assert response.status_code == 200, response.text
    assert response.json()["result"]["elements"] == [
        {"role": "button", "name": "保存", "x": 25, "y": 50, "width": 20, "height": 10, "disabled": False, "token": "snap-1:0"},
    ]


def test_wait_reports_whether_the_text_appeared(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        return {"found": True, "waitedMs": 42}

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)
    result = computer_use.wait("保存", timeout_ms=1000)
    assert result == {"found": True, "waitedMs": 42, "text": "保存", "timeoutMs": 1000}
    assert calls == [("computer:wait", {"text": "保存", "timeoutMs": 1000})]


def test_verify_reports_ok_for_present_and_absent_text(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        return {"ok": True, "reason": "found", "evidence": {"text": "保存", "found": True}}

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)
    result = computer_use.verify("保存")
    assert result["ok"] is True
    assert calls == [("computer:verify", {"text": "保存", "absent": False})]

    computer_use.verify("保存", absent=True)
    assert calls[-1] == ("computer:verify", {"text": "保存", "absent": True})


def test_wait_rejects_an_empty_text_or_bad_timeout(monkeypatch) -> None:
    monkeypatch.setattr(
        computer_use, "_host_call", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不该走桥"))
    )
    for text, timeout in ((" ", 1000), ("保存", 50), ("保存", 20_000)):
        with pytest.raises(computer_use.ComputerUseError):
            computer_use.wait(text, timeout_ms=timeout)


def test_ocr_reads_text_through_the_host_bridge(monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: {"text": "保存", "lines": ["保存"]})
    assert computer_use.ocr() == {"text": "保存", "lines": ["保存"]}


def test_full_desktop_screenshot_is_scaled(monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(1600, 1000))
    shot = computer_use.desktop_full_screenshot(scale=0.5)
    assert (shot["width"], shot["height"]) == (800, 500)
    assert shot["scale"] == 0.5


def test_a_large_capture_is_shrunk_by_scale(monkeypatch) -> None:
    """scale 是给「窗口很大、我只想看布局」用的:图真的变小,回来的是缩小后的尺寸。"""
    client = fresh_client()
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(1600, 1200))

    response = client.post(
        "/api/agent/tools/computer_screenshot",
        json={"arguments": {"scale": 0.25}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["result"]["width"] == 400
    assert body["result"]["height"] == 300
    assert body["result"]["scale"] == 0.25

    from PIL import Image

    small = Image.open(io.BytesIO(base64.b64decode(body["images"][0]["data"])))
    assert small.size == (400, 300)


@pytest.mark.parametrize("scale", [0.1, 1.5, 0])
def test_a_scale_outside_the_range_gets_a_human_sentence(monkeypatch, scale) -> None:
    client = fresh_client()
    monkeypatch.setattr(
        computer_use, "_host_call", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不该走桥"))
    )
    response = client.post(
        "/api/agent/tools/computer_screenshot", json={"arguments": {"scale": scale}}
    )
    assert response.status_code == 200, response.text
    error = response.json()["error"]
    assert "Traceback" not in error
    assert "0.25" in error and "1" in error


def test_without_the_desktop_bridge_the_error_says_where_it_works(monkeypatch) -> None:
    client = fresh_client()
    monkeypatch.delenv("MOSAEL_HOST_BRIDGE_PORT", raising=False)
    monkeypatch.delenv("MOSAEL_HOST_BRIDGE_TOKEN", raising=False)

    response = client.post("/api/agent/tools/computer_screenshot", json={"arguments": {}})
    assert response.status_code == 200, response.text
    error = response.json()["error"]
    assert "Traceback" not in error
    assert "desktop app" in error


def test_the_tool_function_returns_text_and_image_blocks() -> None:
    """进程内 MCP 客户端(Claude CLI 那一路)拿到的是标准内容块:文字里是尺寸,图单独一块。"""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(320, 200))
        blocks = computer.computer_screenshot(scale=1)

    assert isinstance(blocks, list) and len(blocks) == 2
    assert isinstance(blocks[0], TextContent)
    text = json.loads(blocks[0].text)
    #: 没有 window 这一项了:只有 width / height / scale(和一个可选的截图素材 id)。
    assert (text["width"], text["height"], text["scale"]) == (320, 200, 1)
    assert "window" not in text
    assert "screenshot_asset_id" not in text, "没有调用方上下文(直接函数调用):跳过入库,截图照常返回"
    assert isinstance(blocks[1], ImageContent)
    assert blocks[1].mime_type == "image/png"
    assert base64.b64decode(blocks[1].data) == _png(320, 200)


def test_the_same_png_is_saved_as_an_asset_but_not_into_the_answer_area(monkeypatch) -> None:
    """「模型看得到」和「用户看得到」是两回事:images 只给模型,轮末还会被裁掉;所以同一份 PNG
    要落一份进素材库、把 id 交回来。

    **但只进工具行明细,不进答案区**:截图是过程里的一眼,不是这一轮的产出 —— 以前交给
    `produced_asset_ids`,结果每一步下面都挂着一张图(维护者:「这种不是答案的中间过程的图片为何
    也显示在答案那一侧了」)。现在用单数键 `screenshot_asset_id`,前端结果区不认它。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(320, 200))
    monkeypatch.setattr(computer, "default_workspace_id", lambda: ws["id"])

    response = client.post("/api/agent/tools/computer_screenshot", json={"arguments": {}})
    assert response.status_code == 200, response.text
    body = response.json()

    # 给模型看的原样还在……
    assert len(body["images"]) == 1
    # ……给用户看的素材也在库里(展开工具行才看得见),但键名不会被当成「这一轮的产出」。
    assert "produced_asset_ids" not in body["result"], "截图不进答案区"
    asset_id = body["result"]["screenshot_asset_id"]
    assert isinstance(asset_id, str) and asset_id
    asset = client.get(f"/api/assets/{asset_id}").json()
    assert asset["workspace_id"] == ws["id"]
    assert asset["source"] == "captured"
    #: 只有一个窗口了,素材名就是「窗口截图」,不再带窗口名后缀。
    assert asset["name"] == "窗口截图"
    file = client.get(f"/api/assets/{asset_id}/file")
    assert file.status_code == 200
    assert file.content == _png(320, 200)


def test_a_failing_asset_import_does_not_fail_the_screenshot(monkeypatch) -> None:
    """入库只是「让用户也看得见」的副本:它失败了,截图本身(模型看 images)照常返回,
     只是结果里没有截图 id。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _shot(320, 200))
    monkeypatch.setattr(computer, "default_workspace_id", lambda: ws["id"])
    monkeypatch.setattr(
        computer,
        "import_binary_asset",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("素材库拒收")),
    )

    response = client.post("/api/agent/tools/computer_screenshot", json={"arguments": {}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["result"]["width"], body["result"]["height"]) == (320, 200)
    assert "screenshot_asset_id" not in body["result"]
    assert len(body["images"]) == 1


def test_the_bridge_client_speaks_one_line_of_json(monkeypatch) -> None:
    """不靠 Electron 也把桥这一侧跑通:一行 JSON 进、一行 JSON 出,令牌和通道都在里面。
    这是「后端 → 主进程」那条线上唯一能在这里测的一半(另一半见 electron/computerScreenshot.test.ts)。"""
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    seen: dict = {}

    def serve() -> None:
        connection, _ = server.accept()
        with connection:
            buffered = b""
            while not buffered.endswith(b"\n"):
                chunk = connection.recv(65536)
                if not chunk:
                    break
                buffered += chunk
            seen.update(json.loads(buffered.decode("utf-8")))
            connection.sendall(json.dumps({"ok": True, "result": _shot(320, 200)}).encode("utf-8") + b"\n")

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_PORT", str(server.getsockname()[1]))
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_TOKEN", "app-token")
    key = "00" * 32
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_SIGNING_KEY", key)
    try:
        shot = computer_use.screenshot(scale=1)
    finally:
        thread.join(5)
        server.close()

    assert seen["token"] == "app-token"
    assert seen["channel"] == "computer:screenshot"
    assert json.loads(seen["payload_raw"]) == {}
    ticket = seen["ticket"]
    assert ticket["sig"] == computer_use._bridge_ticket(
        "computer:screenshot", seen["payload_raw"], key, exp=ticket["exp"], nonce=ticket["nonce"]
    )
    assert (shot["width"], shot["height"]) == (320, 200)
    assert base64.b64decode(shot["image"]) == _png(320, 200)


def test_a_bridge_refusal_is_a_sentence(monkeypatch) -> None:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def serve() -> None:
        connection, _ = server.accept()
        with connection:
            connection.recv(65536)
            connection.sendall(
                json.dumps({"ok": False, "error": "The main window is minimized; restore it and try again."}).encode("utf-8")
                + b"\n"
            )

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_PORT", str(server.getsockname()[1]))
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_TOKEN", "app-token")
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_SIGNING_KEY", "00" * 32)
    try:
        with pytest.raises(computer_use.ComputerUseError, match="minimized"):
            computer_use.screenshot()
    finally:
        thread.join(5)
        server.close()


def test_host_bridge_channels_match_the_shared_contract() -> None:
    """Electron 与 Python 各有一份常量;契约是唯一清单,改名必须两侧一起红。"""
    contract = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "host-bridge.json").read_text(encoding="utf-8"))
    channels = contract["channels"]
    expected = {
        "screenshot": computer_use.SCREENSHOT_CHANNEL,
        "desktopWindows": computer_use.DESKTOP_WINDOWS_CHANNEL,
        "desktopScreenshot": computer_use.DESKTOP_SCREENSHOT_CHANNEL,
        "desktopFullScreenshot": computer_use.DESKTOP_FULL_SCREENSHOT_CHANNEL,
        "desktopAccessibility": computer_use.DESKTOP_ACCESSIBILITY_CHANNEL,
        "desktopClick": computer_use.DESKTOP_CLICK_CHANNEL,
        "desktopPointer": computer_use.DESKTOP_POINTER_CHANNEL,
        "desktopType": computer_use.DESKTOP_TYPE_CHANNEL,
        "desktopScroll": computer_use.DESKTOP_SCROLL_CHANNEL,
        "desktopKey": computer_use.DESKTOP_KEY_CHANNEL,
        "desktopDrag": computer_use.DESKTOP_DRAG_CHANNEL,
        "desktopWait": computer_use.DESKTOP_WAIT_CHANNEL,
        "desktopVerify": computer_use.DESKTOP_VERIFY_CHANNEL,
        "desktopOcr": computer_use.DESKTOP_OCR_CHANNEL,
        "click": computer_use.CLICK_CHANNEL,
        "pointer": computer_use.POINTER_CHANNEL,
        "drag": computer_use.DRAG_CHANNEL,
        "type": computer_use.TYPE_CHANNEL,
        "key": computer_use.KEY_CHANNEL,
        "scroll": computer_use.SCROLL_CHANNEL,
        "wait": computer_use.WAIT_CHANNEL,
        "verify": computer_use.VERIFY_CHANNEL,
        "ocr": computer_use.OCR_CHANNEL,
        "clipboardRead": computer_use.CLIPBOARD_READ_CHANNEL,
        "clipboardWrite": computer_use.CLIPBOARD_WRITE_CHANNEL,
        "end": computer_use.END_CHANNEL,
    }
    assert {name: entry["wire"] for name, entry in channels.items()} == expected
    assert computer_use.BRIDGE_FILE == contract["file"]
