"""ADR 0081 P1:智能体经宿主桥只读观察其他桌面应用。"""

from __future__ import annotations

import base64
import io

import pytest

from app import agent_tools
from app.domain.agent import computer_use
from tests.util import fresh_client


def _png(width: int, height: int) -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (24, 30, 40)).save(buffer, format="PNG")
    return buffer.getvalue()


def _shot(width: int, height: int) -> dict:
    return {
        "width": width,
        "height": height,
        "image": base64.b64encode(_png(width, height)).decode("ascii"),
        "elements": [],
        "meta": {"windowNumber": 7, "capture_id": "11111111-1111-1111-1111-111111111111"},
    }


def _specs(client) -> dict[str, dict]:
    return {tool["name"]: tool for tool in client.get("/api/agent/tools").json()}


def test_desktop_observation_is_exposed_as_read_only_and_routes_the_old_tool() -> None:
    specs = _specs(fresh_client())
    names = {"computer_desktop_windows", "computer_desktop_screenshot", "computer_desktop_accessibility"}
    assert names <= specs.keys()
    for name in names:
        assert specs[name]["read_only"] is True
        assert specs[name]["confirmation"] is False
        assert name in agent_tools.READ_ONLY_TOOLS
        assert name not in agent_tools.CONFIRMATION_TOOLS
    assert "separate confirmation tools" in specs["computer_desktop_windows"]["description"].lower()
    assert "computer_desktop_click" in specs["computer_desktop_accessibility"]["description"]
    assert "computer_desktop_windows" in specs["computer_screenshot"]["description"]


def test_window_list_returns_ids_for_screenshots_and_pids_for_ax(monkeypatch) -> None:
    client = fresh_client()
    calls: list[tuple[str, dict]] = []

    def fake_host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        return {"windows": [{"id": 7, "pid": 42, "owner": "Finder", "title": "Documents"}]}

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)
    response = client.post("/api/agent/tools/computer_desktop_windows", json={"arguments": {}})
    assert response.status_code == 200, response.text
    assert calls == [("computer:desktop-windows", {})]
    assert response.json()["result"] == {"windows": [{"id": 7, "pid": 42, "owner": "Finder", "title": "Documents"}]}


def test_desktop_screenshot_uses_window_id_and_returns_a_scaled_image_block(monkeypatch) -> None:
    client = fresh_client()
    calls: list[tuple[str, dict]] = []

    def fake_host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        return _shot(1600, 1200)

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)
    response = client.post(
        "/api/agent/tools/computer_desktop_screenshot",
        json={"arguments": {"window_id": 7, "scale": 0.25}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert calls == [("computer:desktop-screenshot", {"windowNumber": 7})]
    assert body["result"]["window_id"] == 7
    assert (body["result"]["width"], body["result"]["height"], body["result"]["scale"]) == (400, 300, 0.25)
    assert len(body["images"]) == 1
    from PIL import Image

    image = Image.open(io.BytesIO(base64.b64decode(body["images"][0]["data"])))
    assert image.size == (400, 300)


def test_accessibility_returns_the_snapshot_without_promising_input(monkeypatch) -> None:
    client = fresh_client()
    calls: list[tuple[str, dict]] = []

    def fake_host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        return {"elements": [{"id": "snap:0", "role": "AXButton", "title": "Save"}], "meta": {"snapshot_id": "snap"}}

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)
    response = client.post("/api/agent/tools/computer_desktop_accessibility", json={"arguments": {"pid": 42}})
    assert response.status_code == 200, response.text
    assert calls == [("computer:desktop-accessibility", {"pid": 42})]
    assert response.json()["result"] == {
        "pid": 42,
        "snapshot_id": "snap",
        "elements": [{"id": "snap:0", "role": "AXButton", "title": "Save"}],
    }


def test_protected_apps_are_masked_before_the_model_sees_them(monkeypatch) -> None:
    client = fresh_client()
    shot = _shot(320, 200)
    shot["meta"] = {**shot["meta"], "owner": "Terminal"}
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: shot)

    response = client.post("/api/agent/tools/computer_desktop_screenshot", json={"arguments": {"window_id": 7}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["result"].get("protected") is True, body
    assert body["result"]["owner"] == "Terminal"
    image = base64.b64decode(body["images"][0]["data"])
    assert image != _png(320, 200)
    assert image.startswith(b"\x89PNG")


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("computer_desktop_screenshot", {"window_id": 0}),
        ("computer_desktop_accessibility", {"pid": -1}),
    ],
)
def test_invalid_desktop_ids_fail_before_the_bridge(monkeypatch, tool: str, arguments: dict) -> None:
    client = fresh_client()
    monkeypatch.setattr(
        computer_use,
        "_host_call",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("不该走桥")),
    )
    response = client.post(f"/api/agent/tools/{tool}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    assert "positive integer" in response.json()["error"]


def test_desktop_ocr_hands_back_boxes_bound_to_its_capture(monkeypatch) -> None:
    """OCR 的每行带像素框，并交回那次截图的 capture_id —— 看不见图的模型也能按文字的位置点(ADR 0123)。
    没有绑定就不交:框没法交给按截图坐标的点击，交出去只会让模型拿它去点。"""
    lines = [{"text": "搜索", "confidence": 0.9, "x": 343, "y": 279, "width": 87, "height": 30}]

    def fake_host_call(channel: str, payload: dict) -> dict:
        assert channel == computer_use.DESKTOP_OCR_CHANNEL
        assert payload == {"windowNumber": 1922}
        return {"text": "搜索", "lines": lines, "width": 766, "height": 1576, "meta": {"capture_id": "cap-1"}}

    monkeypatch.setattr(computer_use, "_host_call", fake_host_call)
    assert computer_use.desktop_ocr(1922) == {
        "window_id": 1922,
        "capture_id": "cap-1",
        "width": 766,
        "height": 1576,
        "text": "搜索",
        "lines": lines,
    }

    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: {"text": "x", "lines": []})
    with pytest.raises(computer_use.ComputerUseError):
        computer_use.desktop_ocr(1922)
