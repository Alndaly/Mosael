"""Computer Use 的领域层(ADR 0123):三个动词的形状、经宿主桥的调用、帧里元素的名字。

真屏幕与真输入不测 —— 桥是替身,执行在 Electron 的 computerSession(见 electron/computerUse/computerSession.test.ts)。
这里钉的是**给模型的契约**:说不通的目标与步骤在开卡之前就被拒,拒的时候是一句人话。
"""

from __future__ import annotations

import json
import socket
import threading
from pathlib import Path

import pytest

from app.domain.agent import computer_use
from app.domain.agent.computer_use import ComputerUseError


# ── 目标 ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("given", "parsed"),
    [
        ("mosael", "mosael"),
        ({"app": "  Notes "}, {"app": "Notes"}),
        ({"window_id": 7}, {"window_id": 7}),
    ],
)
def test_a_target_is_mosael_an_app_or_a_window(given, parsed) -> None:
    assert computer_use.parse_target(given) == parsed


@pytest.mark.parametrize("given", ["desktop", {"app": ""}, {"window_id": 0}, {"app": "Notes", "window_id": 7}, None])
def test_any_other_target_is_one_sentence(given) -> None:
    with pytest.raises(ComputerUseError, match=r'target must be "mosael"'):
        computer_use.parse_target(given)


# ── 步骤 ────────────────────────────────────────────────────


def test_steps_come_back_normalized_with_defaults_and_the_original_names() -> None:
    steps = computer_use.parse_steps([
        {"do": "click", "ref": "e3"},
        {"do": "drag", "from": {"x": 1, "y": 2}, "to": {"text": "Trash"}},
        {"do": "type", "text": "hi"},
    ])

    assert steps[0] == {"do": "click", "ref": "e3", "button": "left", "count": 1, "modifiers": []}
    #: `from` 是 Python 关键字,模型里叫 start;交出去的仍是 from —— Electron 认的就是它。
    assert steps[1] == {"do": "drag", "from": {"x": 1, "y": 2}, "to": {"text": "Trash"}, "duration_ms": 300}
    assert steps[2] == {"do": "type", "text": "hi", "via": "auto"}, "输入方式默认交给 Electron 按接收者挑"


def test_set_value_and_menu_are_steps_of_their_own() -> None:
    steps = computer_use.parse_steps([
        {"do": "set_value", "ref": "e120345", "value": "42"},
        {"do": "menu", "path": ["文件", "导出…"]},
        {"do": "type", "text": "粘一段", "via": "paste"},
    ])

    assert steps == [
        {"do": "set_value", "ref": "e120345", "value": "42"},
        {"do": "menu", "path": ["文件", "导出…"]},
        {"do": "type", "text": "粘一段", "via": "paste"},
    ]


@pytest.mark.parametrize(
    ("steps", "says"),
    [
        ([], "at least 1"),
        ([{"do": "wait", "ms": 1}] * 13, "at most 12"),
        ([{"do": "click"}], "exactly one of x/y, ref or text"),
        ([{"do": "click", "x": 1}], "exactly one of x/y, ref or text"),
        ([{"do": "click", "ref": "e1", "text": "Save"}], "exactly one of x/y, ref or text"),
        ([{"do": "type", "text": "a", "ref": "e1", "at_text": "Search"}], "exactly one of x/y, ref or at_text"),
        ([{"do": "scroll"}], "non-zero dx or dy"),
        ([{"do": "wait"}], "either ms or text"),
        ([{"do": "wait", "ms": 1, "timeout_ms": 500}], "steps 0: timeout_ms only goes with text"),
        ([{"do": "click", "ref": "button-3"}], "steps 0.ref"),
        ([{"do": "teleport"}], "steps 0"),
        ([{"do": "click", "ref": "e1", "bogus": True}], "steps 0.bogus"),
        ([{"do": "click", "ref": "e1234567"}], "steps 0.ref"),
        ([{"do": "set_value", "x": 1, "y": 2, "value": "a"}], "steps 0.ref"),
        ([{"do": "menu", "path": []}], "steps 0.path"),
        ([{"do": "type", "text": "a", "via": "teleport"}], "steps 0.via"),
    ],
)
def test_a_step_that_makes_no_sense_is_refused_with_where_and_why(steps, says) -> None:
    with pytest.raises(ComputerUseError, match=says):
        computer_use.parse_steps(steps)


def test_open_must_be_alone_because_the_app_may_have_no_window_yet() -> None:
    assert computer_use.parse_steps([{"do": "open"}]) == [{"do": "open", "path_or_url": ""}]
    with pytest.raises(ComputerUseError, match="open must be the only step"):
        computer_use.parse_steps([{"do": "open"}, {"do": "wait", "ms": 100}])


def test_include_defaults_to_all_three_parts_and_rejects_others() -> None:
    assert computer_use.parse_include(None) == ["screenshot", "tree", "ocr"]
    assert computer_use.parse_include(["tree", "tree", "ocr"]) == ["tree", "ocr"]
    with pytest.raises(ComputerUseError, match="include must list"):
        computer_use.parse_include(["pixels"])


# ── 三个动词经桥 ─────────────────────────────────────────────


def _frame(frame_id: str = "f1", **extra) -> dict:
    return {
        "frame_id": frame_id,
        "target": {"app": "Notes"},
        "width": 100,
        "height": 80,
        "tree": [{"ref": "e1", "role": "Button", "name": "Save"}, {"ref": "e2", "role": "TextField", "value": "draft"}],
        "ocr": [],
        **extra,
    }


def test_observe_asks_the_bridge_for_the_normalized_target_and_parts(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: calls.append((channel, payload)) or _frame())

    frame = computer_use.observe({"app": " Notes"}, ["tree", "ocr"])

    assert calls == [("computer:observe", {"target": {"app": "Notes"}, "include": ["tree", "ocr"]})]
    assert frame["frame_id"] == "f1"


def test_observe_without_the_screenshot_it_asked_for_is_an_error(monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _frame())
    with pytest.raises(ComputerUseError, match="without a screenshot"):
        computer_use.observe("mosael")


def test_frames_remember_what_each_ref_is_called_for_the_card(monkeypatch) -> None:
    """卡上要写「点『Save』」而不是「点 e1」:observe / act 的回包里的控件树记下最近几帧的名字。"""
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _frame("f-names"))
    computer_use.observe("mosael", ["tree"])

    assert computer_use.element_label("f-names", "e1") == "Save (Button)"
    assert computer_use.element_label("f-names", "e2") == "draft (TextField)"
    assert computer_use.element_label("f-names", "e9") == ""
    assert computer_use.element_label("never-seen", "e1") == ""


def test_only_the_most_recent_frames_are_remembered(monkeypatch) -> None:
    frames = iter(range(computer_use.MAX_REMEMBERED_FRAMES + 1))
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: _frame(f"old-{next(frames)}"))
    for _ in range(computer_use.MAX_REMEMBERED_FRAMES + 1):
        computer_use.observe("mosael", ["tree"])

    assert computer_use.element_label("old-0", "e1") == ""
    assert computer_use.element_label(f"old-{computer_use.MAX_REMEMBERED_FRAMES}", "e1") == "Save (Button)"


def test_act_passes_the_parsed_steps_and_lights_the_turn_end(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    def bridge(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        if channel == "computer:act":
            return {"steps": [{"index": 0, "do": "click", "ok": True}], "completed": 1, "frame": _frame("f2")}
        return {}

    monkeypatch.setattr(computer_use, "_host_call", bridge)
    monkeypatch.setattr(computer_use, "_touched_this_turn", False)

    result = computer_use.act("mosael", "f1", [{"do": "click", "ref": "e1"}], replay=False)
    computer_use.end_turn()
    computer_use.end_turn()

    assert calls[0] == ("computer:act", {
        "target": "mosael",
        "frame_id": "f1",
        "steps": [{"do": "click", "ref": "e1", "button": "left", "count": 1, "modifiers": []}],
        "replay": False,
    })
    assert result["completed"] == 1
    #: 动过手的回合收尾时告诉桌面壳一次;第二次没动过,不再问对面。
    assert [channel for channel, _ in calls[1:]] == ["computer:end"]
    assert computer_use.element_label("f2", "e1") == "Save (Button)", "act 回包里的新帧也要记"


def test_apps_and_app_of(monkeypatch) -> None:
    rows = [
        {"app": "Mosael", "windows": [{"window_id": 1}], "protected": False},
        {"app": "1Password", "windows": [{"window_id": 5}], "protected": True},
        {"app": "Notes", "windows": [{"window_id": 7}], "protected": False},
    ]
    monkeypatch.setattr(computer_use, "_host_call", lambda channel, payload: {"apps": rows})

    assert computer_use.apps() == {"apps": rows}
    assert computer_use.app_of("mosael") == {"app": "Mosael", "protected": False}
    assert computer_use.app_of({"app": "notes"}) == {"app": "Notes", "protected": False}
    assert computer_use.app_of({"window_id": 5}) == {"app": "1Password", "protected": True}
    #: 还没开的应用:只有 open 会走到这里,名字就是模型给的那个。
    assert computer_use.app_of({"app": "Calculator"}) == {"app": "Calculator", "protected": False}
    with pytest.raises(ComputerUseError, match="Window 99 is not visible"):
        computer_use.app_of({"window_id": 99})


# ── 桥客户端 ────────────────────────────────────────────────


def _serve_once(reply: dict, seen: dict) -> socket.socket:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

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
            connection.sendall(json.dumps(reply).encode("utf-8") + b"\n")

    threading.Thread(target=serve, daemon=True).start()
    return server


def test_the_bridge_client_speaks_one_signed_line_of_json(monkeypatch) -> None:
    """后端 → 主进程那条线上能在这里测的一半(另一半见 electron/computerHostBridge.test.ts)。"""
    seen: dict = {}
    rows = [{"app": "Mosael", "windows": [], "protected": False}]
    server = _serve_once({"ok": True, "result": {"apps": rows}}, seen)
    key = "00" * 32
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_PORT", str(server.getsockname()[1]))
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_TOKEN", "app-token")
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_SIGNING_KEY", key)
    try:
        answer = computer_use.apps()
    finally:
        server.close()

    assert answer == {"apps": rows}
    assert seen["token"] == "app-token"
    assert seen["channel"] == "computer:apps"
    assert json.loads(seen["payload_raw"]) == {}
    ticket = seen["ticket"]
    assert ticket["sig"] == computer_use._bridge_ticket(
        "computer:apps", seen["payload_raw"], key, exp=ticket["exp"], nonce=ticket["nonce"]
    )


def test_a_bridge_refusal_is_a_sentence(monkeypatch) -> None:
    server = _serve_once({"ok": False, "error": "The main window is minimized; restore it and try again."}, {})
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_PORT", str(server.getsockname()[1]))
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_TOKEN", "app-token")
    monkeypatch.setenv("MOSAEL_HOST_BRIDGE_SIGNING_KEY", "00" * 32)
    try:
        with pytest.raises(ComputerUseError, match="minimized"):
            computer_use.observe("mosael")
    finally:
        server.close()


def test_host_bridge_channels_match_the_shared_contract() -> None:
    """Electron 与 Python 各有一份常量;契约是唯一清单,改名必须两侧一起红。"""
    contract = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "host-bridge.json").read_text(encoding="utf-8"))
    assert {name: entry["wire"] for name, entry in contract["channels"].items()} == {
        "apps": computer_use.APPS_CHANNEL,
        "observe": computer_use.OBSERVE_CHANNEL,
        "act": computer_use.ACT_CHANNEL,
        "end": computer_use.END_CHANNEL,
    }
    assert computer_use.BRIDGE_FILE == contract["file"]
