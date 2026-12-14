"""`computer_act` 这张卡(ADR 0123 P1+P2)。

  · 开卡之前就拒:帧没给、目标受保护、用窗口号去「打开」、别的应用而不是部署管理员;
  · 卡上那一句让人读得懂:写元素的名字(「Save」),不写 e1;
  · 档位按这一次落在哪儿:Mosael 自己 = edit,别的应用 / 带 ⌘ 的组合键 = external;
  · `consequential` 与剪贴板每一张都问 —— bypass 也不替人点头;
  · P2:同一轮里他亲手批过一张开着「做完之前允许继续」的卡,同一个应用的下一张直接放行(decision_mode=grant)。
"""

from __future__ import annotations

import base64
import json
import io
import uuid

import pytest

from app.core.db import SessionLocal
from app.core.i18n import render_message
from app.db.models import Asset, ToolConfirmation, User
from app.domain import host_files
from app.domain.agent import autopilot, computer_use
from app.domain.agent.confirmable.registry import tool_spec
from app.domain.agent.confirmations import prepare_confirmation
from app.domain.agent.errors import ConfirmationError
from tests.util import fresh_client

APPS = [
    {"app": "Mosael", "target": "mosael", "windows": [], "protected": False},
    {"app": "Notes", "windows": [{"window_id": 7}], "protected": False},
    {"app": "1Password", "windows": [{"window_id": 9}], "protected": True},
]


def _png() -> str:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (1, 2, 3)).save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@pytest.fixture
def bridge(monkeypatch):
    """桥是替身:apps 报上面那三家,act 回一帧新的(带图,好验证结果里把图摘掉了),记下每次调用。"""
    calls: list[tuple[str, dict]] = []

    def host_call(channel: str, payload: dict) -> dict:
        calls.append((channel, payload))
        if channel == "computer:apps":
            return {"apps": APPS}
        if channel == "computer:act":
            return {
                "steps": [{"index": 0, "do": step["do"], "ok": True} for step in payload["steps"]],
                "completed": len(payload["steps"]),
                "frame": {"frame_id": "f-after", "target": {"app": "Mosael"}, "image": _png(), "tree": [], "ocr": []},
                "replay": {"at": "2026-12-12T00:00:00Z", "before": {"image": _png(), "width": 8, "height": 8},
                           "after": {"image": _png(), "width": 8, "height": 8}},
            }
        return {}

    monkeypatch.setattr(computer_use, "_host_call", host_call)
    monkeypatch.setattr(host_files, "ensure_whole_machine", lambda *_a, **_k: None)
    return calls


def _validated(payload: dict, actor: str | None = None) -> dict:
    spec = tool_spec("computer_act")
    assert spec is not None and spec.validate is not None
    spec.validate(None, "w", payload, actor)  # type: ignore[arg-type]
    return payload


def _sentence(payload: dict, locale: str = "zh") -> str:
    spec = tool_spec("computer_act")
    assert spec is not None
    key, params = spec.summarize(None, payload)  # type: ignore[arg-type]
    return render_message(key, locale, params)


# ── 开卡之前 ────────────────────────────────────────────────


def test_validate_normalizes_and_writes_what_the_card_needs(bridge, monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_frame_labels", {"f1": {"e1": "Save (Button)"}})

    payload = _validated({"target": "mosael", "frame_id": "f1", "steps": [{"do": "click", "ref": "e1"}]})

    assert payload["steps"] == [{"do": "click", "ref": "e1", "button": "left", "count": 1, "modifiers": []}]
    assert payload["_app"] == "Mosael"
    assert payload["_labels"] == {"0": "Save (Button)"}
    assert payload["consequential"] is False
    assert payload["keep_app"] is True, "「做完之前允许继续」默认开"
    assert not any(channel == "computer:apps" for channel, _ in bridge), "Mosael 自己不用问桥它叫什么"


@pytest.mark.parametrize(
    ("payload", "key"),
    [
        ({"target": "mosael", "steps": [{"do": "click", "ref": "e1"}]}, "confirmErr_computerActFrame"),
        ({"target": {"window_id": 9}, "frame_id": "f1", "steps": [{"do": "click", "x": 1, "y": 1}]}, "confirmErr_computerProtectedApp"),
        ({"target": {"window_id": 7}, "steps": [{"do": "open"}]}, "confirmErr_computerActOpenTarget"),
        ({"target": "mosael", "frame_id": "f1", "steps": [{"do": "menu", "path": ["File"]}]}, "confirmErr_computerActMosaelStep"),
        ({"target": "mosael", "frame_id": "f1", "steps": [{"do": "set_value", "ref": "e1", "value": "a"}]}, "confirmErr_computerActMosaelStep"),
    ],
)
def test_cards_that_cannot_run_are_refused_before_they_open(bridge, payload, key) -> None:
    with pytest.raises(ConfirmationError) as caught:
        _validated(payload)
    assert caught.value.key == key


def test_a_shape_error_is_the_domain_sentence(bridge) -> None:
    with pytest.raises(ConfirmationError, match="open must be the only step"):
        _validated({"target": {"app": "Notes"}, "steps": [{"do": "open"}, {"do": "wait", "ms": 1}]})


def test_another_app_needs_the_whole_machine_gate(bridge, monkeypatch) -> None:
    def refuse(*_a, **_k):
        raise host_files.HostFileNotAllowed("hostErr_wholeMachineAdminOnly")

    monkeypatch.setattr(host_files, "ensure_whole_machine", refuse)
    with pytest.raises(ConfirmationError) as caught:
        _validated({"target": {"app": "Notes"}, "frame_id": "f1", "steps": [{"do": "click", "x": 1, "y": 1}]})
    assert caught.value.key == "hostErr_wholeMachineAdminOnly"
    #: Mosael 自己的窗口不过这道闸。
    _validated({"target": "mosael", "frame_id": "f1", "steps": [{"do": "click", "x": 1, "y": 1}]})


def test_open_needs_no_frame_and_names_the_app(bridge) -> None:
    payload = _validated({"target": {"app": "Calculator"}, "steps": [{"do": "open"}]})

    assert payload["frame_id"] == "" and payload["_app"] == "Calculator"
    assert _sentence(payload) == "打开「Calculator」"


# ── 卡上那一句 ──────────────────────────────────────────────


def test_the_sentence_names_elements_and_lists_every_step(bridge, monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_frame_labels", {"f1": {"e1": "Save (Button)", "e2": "Title (TextField)"}})
    payload = _validated({"target": "mosael", "frame_id": "f1", "consequential": True, "steps": [
        {"do": "click", "ref": "e2", "count": 2},
        {"do": "type", "text": "周报"},
        {"do": "press", "key": "s", "modifiers": ["cmd"]},
        {"do": "click", "text": "Share", "button": "right"},
        {"do": "verify", "text": "Saved"},
    ]})

    sentence = _sentence(payload)

    assert sentence.startswith("在「Mosael」里按顺序做 5 步:")
    for part in ("双击 「Title (TextField)」", "输入「周报」", "按 cmd+s", "右键点 文字「Share」处", "确认看得到「Saved」"):
        assert part in sentence, (part, sentence)
    assert "撤不回" in sentence, "智能体标了 consequential,卡上要说"
    assert "e2" not in sentence


def test_the_sentence_says_what_set_value_menu_and_paste_do(bridge, monkeypatch) -> None:
    monkeypatch.setattr(computer_use, "_frame_labels", {"f1": {"e7": "Search (SearchField)"}})
    payload = _validated({"target": {"app": "Notes"}, "frame_id": "f1", "steps": [
        {"do": "set_value", "ref": "e7", "value": "牛奶"},
        {"do": "menu", "path": ["文件", "导出为 PDF…"]},
        {"do": "type", "text": "清单", "via": "paste"},
    ]})

    sentence = _sentence(payload)

    for part in ("把 「Search (SearchField)」 的内容换成「牛奶」", "选菜单 文件 › 导出为 PDF…", "经剪贴板粘贴「清单」"):
        assert part in sentence, (part, sentence)
    assert "paste “清单” through the clipboard" in _sentence(payload, "en")


# ── 档位与「每次都问」 ───────────────────────────────────────


def test_tier_follows_where_the_steps_land(bridge) -> None:
    spec = tool_spec("computer_act")
    assert spec is not None and spec.escalate is not None and spec.permission == "edit"

    def tier(payload: dict) -> str:
        return spec.escalate(None, "w", _validated(payload)) or spec.permission  # type: ignore[arg-type,misc]

    assert tier({"target": "mosael", "frame_id": "f", "steps": [{"do": "type", "text": "hi"}]}) == "edit"
    assert tier({"target": "mosael", "frame_id": "f", "steps": [{"do": "press", "key": "q", "modifiers": ["cmd"]}]}) == "external"
    assert tier({"target": "mosael", "frame_id": "f", "steps": [{"do": "press", "key": "A", "modifiers": ["shift"]}]}) == "edit"
    assert tier({"target": {"app": "Notes"}, "frame_id": "f", "steps": [{"do": "type", "text": "hi"}]}) == "external"


@pytest.mark.parametrize(
    ("extra", "asks"),
    [
        ({}, False),
        ({"consequential": True}, True),
        ({"steps": [{"do": "clipboard_read"}]}, True),
        ({"steps": [{"do": "clipboard_write", "text": "x"}]}, True),
    ],
)
def test_consequential_and_clipboard_ask_every_time(bridge, extra, asks) -> None:
    spec = tool_spec("computer_act")
    assert spec is not None
    payload = _validated({"target": "mosael", "frame_id": "f", "steps": [{"do": "click", "x": 1, "y": 1}], **extra})
    assert spec.asks_every_time(payload) is asks


# ── 经真的对话:模式、每次都问、执行 ─────────────────────────


def _session_client(client, mode: str | None = None):
    """一次真的对话:工作区 + 会话 + 带会话归属的令牌(卡挂在哪次对话由令牌说了算)。"""
    from app.core.security import mint_service_session

    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace, "title": "T"}
    ).json()["id"]
    if mode is not None:
        assert client.patch(f"/api/agent/sessions/{session}", json={"permission_mode": mode}).status_code == 200
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        client.headers["Authorization"] = f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"
    return workspace, session


def _card(card_id: str) -> ToolConfirmation:
    autopilot.wait_for_idle_autopilot()
    with SessionLocal() as db:
        card = db.get(ToolConfirmation, card_id)
        assert card is not None
        db.expunge(card)
        return card


def _act(client, **arguments) -> str:
    response = client.post("/api/agent/tools/computer_act", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["result"]["confirmation_id"]


def test_bypass_runs_it_and_the_result_keeps_the_picture_as_an_asset(bridge) -> None:
    client = fresh_client()
    _workspace, session = _session_client(client, mode="bypass")

    card = _card(_act(client, target="mosael", frame_id="f1", steps=[{"do": "click", "x": 3, "y": 4}]))

    assert card.status == "executed", card.error
    assert card.decision_mode == "bypass"
    assert card.result["completed"] == 1
    #: 大图不进卡的结果(不进数据库):新帧只留文字，画面存成素材、结果里记 id。
    assert "image" not in card.result["frame"] and card.result["frame"]["frame_id"] == "f-after"
    #: 交回模型时读出来当视觉输入 —— sidecar 取 /images,和动作之后那一帧是同一张图。
    images = client.get(f"/api/confirmations/{card.id}/images").json()["images"]
    assert images == [{"view": "computer", "mime_type": "image/png", "data": _png()}]
    with SessionLocal() as db:
        asset = db.get(Asset, card.result["screenshot_asset_id"])
        assert asset is not None and (asset.workspace_id, asset.source, asset.name) == (card.workspace_id, "captured", "Mosael 截图")
    replay = card.result["replay"]
    assert replay["session_id"] == session and replay["replay_id"] == card.id
    acted = [payload for channel, payload in bridge if channel == "computer:act"]
    assert acted == [{"target": "mosael", "frame_id": "f1", "steps": [
        {"do": "click", "x": 3, "y": 4, "button": "left", "count": 1, "modifiers": []}], "replay": True}]


def test_a_consequential_card_waits_even_in_bypass(bridge) -> None:
    client = fresh_client()
    _session_client(client, mode="bypass")

    card = _card(_act(client, target="mosael", frame_id="f1", consequential=True, steps=[{"do": "press", "key": "Return"}]))

    assert card.status == "pending"
    assert card.decision_detail == {"reason": "always-asks"}
    assert not any(channel == "computer:act" for channel, _ in bridge)


def test_the_card_offers_the_keep_app_switch(bridge) -> None:
    client = fresh_client()
    workspace, session = _session_client(client)
    card_id = _act(client, target={"app": "Notes"}, frame_id="f1", steps=[{"do": "click", "x": 1, "y": 1}])

    listed = client.get(f"/api/confirmations?workspace_id={workspace}&session_id={session}").json()
    card = next(one for one in listed if one["id"] == card_id)

    assert card["choices"] == {"keep_app": True}
    assert card["permission"] == "external"
    assert card["always_asks"] is False


# ── P2:同一轮、同一个应用、他亲手批过 ──────────────────────


def _card_row(db, *, session: str, turn: str, user: str, app: str, frame: str = "f1", **payload_extra) -> ToolConfirmation:
    target = "mosael" if app == "Mosael" else {"app": app}
    card = prepare_confirmation(
        db, workspace_id=_workspace_of(db, session), tool="computer_act",
        payload={"target": target, "frame_id": frame, "steps": [{"do": "click", "x": 1, "y": 1}], **payload_extra},
        actor_id=user, session_id=session, turn_id=turn,
    )
    db.add(card)
    db.flush()
    return card


def _workspace_of(db, session_id: str) -> str:
    from app.db.models import AgentSession

    session = db.get(AgentSession, session_id)
    assert session is not None
    return session.workspace_id


def _approved_by_hand(card: ToolConfirmation, user: str) -> None:
    card.status, card.decision_mode, card.decided_by = "executed", "manual", user


def test_an_approved_keep_app_card_covers_the_next_one_in_the_same_turn_and_app(bridge) -> None:
    client = fresh_client()
    _workspace, session = _session_client(client, mode="manual")
    turn = str(uuid.uuid4())
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        first = _card_row(db, session=session, turn=turn, user=user.id, app="Notes")
        _approved_by_hand(first, user.id)
        same_app = _card_row(db, session=session, turn=turn, user=user.id, app="notes")
        other_app = _card_row(db, session=session, turn=turn, user=user.id, app="Mosael")
        next_turn = _card_row(db, session=session, turn=str(uuid.uuid4()), user=user.id, app="Notes")
        consequential = _card_row(db, session=session, turn=turn, user=user.id, app="Notes", consequential=True)

        granted = autopilot.decide(db, user, same_app)
        assert granted.approve and granted.mode == "grant"
        assert granted.detail == {"permission": "external", "granted_by": first.id, "app": "Notes"}
        assert not autopilot.decide(db, user, other_app).approve, "授权只覆盖那一个应用"
        assert not autopilot.decide(db, user, next_turn).approve, "这一轮结束,授权就失效"
        assert autopilot.decide(db, user, consequential).detail == {"reason": "always-asks"}, "撤不回的一步不被授权覆盖"
        db.rollback()


def test_no_grant_when_the_switch_was_off_or_it_was_not_approved_by_hand(bridge) -> None:
    client = fresh_client()
    _workspace, session = _session_client(client, mode="manual")
    turn = str(uuid.uuid4())
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        switched_off = _card_row(db, session=session, turn=turn, user=user.id, app="Notes", keep_app=False)
        _approved_by_hand(switched_off, user.id)
        auto_approved = _card_row(db, session=session, turn=turn, user=user.id, app="Notes")
        auto_approved.status, auto_approved.decision_mode, auto_approved.decided_by = "executed", "bypass", user.id
        rejected = _card_row(db, session=session, turn=turn, user=user.id, app="Notes")
        rejected.status, rejected.decided_by = "rejected", user.id
        db.flush()

        later = _card_row(db, session=session, turn=turn, user=user.id, app="Notes")
        assert not autopilot.decide(db, user, later).approve
        db.rollback()


def test_approving_with_the_switch_off_is_remembered_on_the_card(bridge) -> None:
    """人在卡上把开关拨掉再批:payload 里记下的是他拨过的那一份,后面的卡就不会被它放行。"""
    client = fresh_client()
    own_login = client.headers["Authorization"]
    _session_client(client, mode="manual")
    card_id = _act(client, target={"app": "Notes"}, frame_id="f1", steps=[{"do": "click", "x": 1, "y": 1}])

    #: 智能体的令牌开卡,人自己的登录批卡(批准接口不收服务令牌)。
    client.headers["Authorization"] = own_login
    response = client.post(f"/api/confirmations/{card_id}/approve", json={"choices": {"keep_app": False}})

    assert response.status_code == 200, response.text
    card = _card(card_id)
    assert card.status == "executed" and card.payload["keep_app"] is False
    assert card.decision_mode == "manual"


def test_mcp_polling_gets_the_after_picture_as_an_image_block(bridge, monkeypatch) -> None:
    """MCP 客户端那一路(轮询 get_confirmation)和 sidecar 读的是同一份约定:结果里记着截图就带一个图片块。"""
    from app.agent_tools import conversation
    from app.agent_tools.registry import ImageContent, TextContent

    client = fresh_client()
    _session_client(client, mode="bypass")
    card = _card(_act(client, target="mosael", frame_id="f1", steps=[{"do": "click", "x": 3, "y": 4}]))
    monkeypatch.setattr(conversation, "use_case", lambda *_a, **_k: {
        "id": card.id, "status": card.status, "result": card.result, "error": card.error,
    })

    blocks = conversation.get_confirmation(card.id)

    assert isinstance(blocks, list) and isinstance(blocks[0], TextContent) and isinstance(blocks[1], ImageContent)
    assert json.loads(blocks[0].text)["image_views"] == ["computer"]
    assert blocks[1].data == _png()
