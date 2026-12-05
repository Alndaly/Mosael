"""通用插件工具跟着地方走、只发用得上的;没发的经能力目录够得着(ADR 0044 修订 2026-10-08 之二;入口见 ADR 0119)。

维护者开着的 3D 软件 MCP(27 个工具)、讲解视频、代码动画三样每一处每轮全发,工作台以外六处约 4.99 万 token、预算 3.84 万;
去掉它们只剩约 0.5K token 的余量,按页面细分哪一处也装不下其中任何一个。所以钉住:

- 一段新对话里,通用插件工具哪一处都不发完整定义;工作台里连够都够不着(那里是 ComfyUI 的世界);
- 这段对话调过的(直接调过、经 `run_capability` 执行过 —— 时间线上已是实际工具名,或用 `capability_search` 按名字查过说明)
  下一轮起发;用户提到它的名字不算
  (只有工作流认名字);
- 能力目录按字找、看完整说明(发出去的那份说明有上限)、看全部入参和某个下拉的可选值;按名字直接调:不花钱不出门的直接跑,
  花钱的问人、按它的档,认不得的入参名当场拒。
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import AgentMessage
from app.domain.agent.plugin_schema import DESCRIPTION_CAP
from app.domain.agent.tools.manifest import _CONFIRMATION_PROTOCOL, agent_tool_name
from tests import general_plugins
from tests.util import fresh_client, user_id


@pytest.fixture
def setup() -> dict[str, Any]:
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    connections = general_plugins.install(client)
    names = {tool["name"]: agent_tool_name(connections[plugin["id"]], tool["name"])
             for plugin in general_plugins.ALL for tool in plugin["tools"]["declare"]}
    return {"client": client, "workspace": workspace, "names": names}


def _session(setup: dict[str, Any], home: dict[str, str]) -> str:
    created = setup["client"].post("/api/agent/sessions", json={"workspace_id": setup["workspace"], "home": home})
    assert created.status_code == 200, created.text
    return created.json()["id"]


def _token(session_id: str, username: str = "tester") -> dict[str, str]:
    with SessionLocal() as db:
        token = mint_service_session(db, user_id(username), agent_session_id=session_id)
        db.commit()
    return {"Authorization": f"Bearer {token}"}


def _turn(client, session_id: str, username: str = "tester") -> dict[str, dict[str, Any]]:
    listed = client.get("/api/agent/tools", headers=_token(session_id, username))
    assert listed.status_code == 200, listed.text
    return {one["name"]: one for one in listed.json()}


def _post(setup: dict[str, Any], session_id: str, agent_tool: str, **arguments: Any):
    """以这段对话这一轮的身份调一个工具(卡的归属由令牌认)。"""
    return setup["client"].post(f"/api/agent/tools/{agent_tool}?workspace_id={setup['workspace']}",
                                json={"arguments": arguments}, headers=_token(session_id))


def _call(setup: dict[str, Any], session_id: str, agent_tool: str, **arguments: Any) -> dict[str, Any]:
    answer = _post(setup, session_id, agent_tool, **arguments)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _search(setup: dict[str, Any], session_id: str, query: str) -> list[str]:
    """能力目录按字搜(sidecar 的 `capability_search` 不带 name 时走这条),回搜到的名字。"""
    found = setup["client"].get("/api/agent/capabilities", params={"query": query, "limit": 20}, headers=_token(session_id))
    assert found.status_code == 200, found.text
    return [card["name"] for card in found.json()]


def _inputs(setup: dict[str, Any], session_id: str, name: str, **params: str) -> dict[str, Any]:
    """能力目录深一层:一个插件工具的完整说明 / 全部入参 / 某一格的可选值。"""
    answer = setup["client"].get(f"/api/agent/capabilities/{name}/inputs", params=params, headers=_token(session_id))
    assert answer.status_code == 200, answer.text
    return answer.json()


def _said(session_id: str, role: str, content: str = "", payload: dict[str, Any] | None = None) -> None:
    with SessionLocal() as db:
        db.add(AgentMessage(session_id=session_id, role=role, content=content, payload=payload or {}))
        db.commit()


def test_一段新对话里不发_调过的下一轮起发_提名字不算(setup) -> None:
    client, names = setup["client"], setup["names"]
    session = _session(setup, {"kind": "studio", "id": ""})
    tools = _turn(client, session)
    assert not set(tools) & set(names.values()), "一个都不发完整定义"
    assert set(names.values()) <= set(_search(setup, session, "")) | set(names.values()), "目录里都在"

    _said(session, "user", "用讲解视频(测试)和 explainer_voice 做一段")
    assert not set(_turn(client, session)) & set(names.values()), "提到名字不算 —— 只有工作流认名字"

    _said(session, "assistant", "好", {"timeline": [{"type": "tool", "tool": {"name": names["scene_step_03"], "args": {}}}]})
    # 经 run_capability 执行的,sidecar 报的是模型点的那个名字 —— 可能只是插件里的工具名
    _said(session, "assistant", "好", {"timeline": [{"type": "tool", "tool": {"name": "explainer_voice", "args": {"text": "x"}}}]})
    _said(session, "assistant", "好", {"tools": [{"name": "capability_search", "args": {"name": "motion_animation"}}]})
    sent = set(_turn(client, session)) & set(names.values())
    assert sent == {names["scene_step_03"], names["explainer_voice"], names["motion_animation"]}, (
        "调过的(完整名字、插件里的名字都认)、按名字查过说明的(老消息的 tools 也认)")


def test_工作台里通用插件工具不发_也够不着(setup) -> None:
    session = _session(setup, {"kind": "studio", "id": ""})
    _said(session, "user", "在工作台里说的", {"place": {"kind": "comfyui", "id": "a-connection/x.json"}})
    tools = _turn(setup["client"], session)
    assert not set(tools) & set(setup["names"].values())
    assert not set(_search(setup, session, "配音")) & set(setup["names"].values()), "目录也只列这一处够得着的"
    missing = setup["client"].get(f"/api/agent/capabilities/{setup['names']['explainer_voice']}", headers=_token(session))
    assert missing.status_code == 404, missing.text


def test_找_看全文和入参_查可选值(setup) -> None:
    session = _session(setup, {"kind": "studio", "id": ""})
    names = setup["names"]
    assert _search(setup, session, "配音")[0] == names["explainer_voice"], "按插件里写的名字(label)搜得到"
    detail = setup["client"].get("/api/agent/capabilities/explainer_voice", headers=_token(session))
    assert detail.status_code == 200 and detail.json()["name"] == names["explainer_voice"], (
        "按插件里的工具名(list_workflows 回的那种)也取得到,回的是完整名字")

    full = _inputs(setup, session, names["explainer_scene_code"])
    assert full["tool"] == names["explainer_scene_code"] and len(full["description"]) > DESCRIPTION_CAP, "全文"
    voice = _inputs(setup, session, names["explainer_voice"])
    assert "enum" not in voice["inputs"]["voice"] and "200 options" in voice["inputs"]["voice"]["description"]
    options = _inputs(setup, session, names["explainer_voice"], input="voice", query="19")
    assert options["total"] == 200 and options["options"] and all("19" in one for one in options["options"])

    _said(session, "assistant", "好", {"timeline": [
        {"type": "tool", "tool": {"name": names["explainer_scene_code"], "args": {}}},
        {"type": "tool", "tool": {"name": names["explainer_voice"], "args": {}}}]})
    turn = _turn(setup["client"], session)
    sent = turn[names["explainer_scene_code"]]["description"]
    assert len(sent.split(f"\n\n{_CONFIRMATION_PROTOCOL}")[0]) <= DESCRIPTION_CAP and "capability_search with name shows the full description" in sent, \
        "发出去的那份说明有上限,说清全文在哪"
    sent_voice = turn[names["explainer_voice"]]["parameters"]["properties"]["voice"]
    assert "enum" not in sent_voice and "200 options — capability_search(name, input) lists them" in sent_voice["description"], \
        "通用插件工具和工作流工具同一套收紧"


def test_按名字调_不花钱的直接跑_花钱的问人按它的档_认不得的入参当场拒(setup) -> None:
    session = _session(setup, {"kind": "studio", "id": ""})
    names = setup["names"]
    free = _call(setup, session, names["scene_step_02"], object_name="Cube")
    assert free["result"]["echo"] == {"object_name": "Cube"}, "只读的不问人"

    paid = _call(setup, session, names["explainer_voice"], text="你好")
    card = setup["client"].get(f"/api/confirmations/{paid['result']['confirmation_id']}").json()
    assert card["status"] == "pending" and card["permission"] == "ai-cost" and card["tool"] == names["explainer_voice"]

    wrong = _post(setup, session, names["explainer_voice"], txt="你好")
    assert wrong.status_code == 422 and "txt" in wrong.text and "text" in wrong.text, "认不得的入参名不悄悄丢掉,说清它收哪些"
