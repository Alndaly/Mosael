"""「先计划」权限档(ADR 0125 决定 6,修订 ADR 0007):只许读,改东西之前先 `propose_plan`,人批了回到原来那一档。

闸在权限层(domain/agent/plan_mode):工具调用入口按 `effect` 拒(插件工具一并拒)、开卡入口只开得出计划卡。
这里从真的工具通道(`POST /api/agent/tools/...`,带这次对话的回合令牌)走一遍,不直接调闸函数。
"""

from __future__ import annotations

import pytest

from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import AgentSession, Notification, ToolConfirmation, User
from app.domain.agent import autopilot
from app.domain.agent.plan_mode import PlanModeRefusal
from app.domain.agent.prompt import PLAN_MODE_NOTE, build_system_prompt
from app.domain.agent.proposals import propose
from tests.util import fresh_client


class Conversation:
    """一次真的对话:`client` 默认带回合令牌(工具通道),`as_person()` 换成人自己的登录(改档位、批卡)。"""

    def __init__(self, mode: str = "plan") -> None:
        self.client = fresh_client()
        self.login = self.client.headers["Authorization"]
        self.workspace = self.client.post("/api/workspaces", json={"name": "W"}).json()["id"]
        self.session = self.client.post(
            "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": self.workspace, "title": "T"}
        ).json()["id"]
        with SessionLocal() as db:
            self.user_id = db.query(User).filter(User.username == "tester").one().id
            self.turn = f"Bearer {mint_service_session(db, self.user_id, agent_session_id=self.session)}"
        if mode != "manual":
            self.set_mode(mode)
        self.client.headers["Authorization"] = self.turn

    def set_mode(self, mode: str) -> None:
        response = self.as_person("patch", f"/api/agent/sessions/{self.session}", json={"permission_mode": mode})
        assert response.status_code == 200, response.text

    def as_person(self, method: str, url: str, **kwargs):
        self.client.headers["Authorization"] = self.login
        try:
            return getattr(self.client, method)(url, **kwargs)
        finally:
            self.client.headers["Authorization"] = self.turn

    def tool(self, name: str, **arguments) -> dict:
        response = self.client.post(f"/api/agent/tools/{name}", json={"arguments": arguments})
        assert response.status_code == 200, response.text
        return response.json()

    def row(self) -> AgentSession:
        with SessionLocal() as db:
            row = db.get(AgentSession, self.session)
            assert row is not None
            db.expunge(row)
            return row

    def cards(self) -> list[ToolConfirmation]:
        with SessionLocal() as db:
            rows = db.query(ToolConfirmation).filter(ToolConfirmation.session_id == self.session).all()
            for one in rows:
                db.expunge(one)
            return rows


def test_entering_plan_remembers_the_mode_before_it_and_leaving_by_hand_clears_it() -> None:
    chat = Conversation(mode="auto")
    chat.set_mode("plan")
    assert (chat.row().permission_mode, chat.row().plan_return_mode) == ("plan", "auto")
    chat.set_mode("plan")
    assert chat.row().plan_return_mode == "auto", "再选一次 plan 不覆盖原来那一档"
    chat.set_mode("manual")
    assert (chat.row().permission_mode, chat.row().plan_return_mode) == ("manual", None)


def test_in_plan_mode_reads_and_the_todo_list_run_but_writes_and_cards_are_refused() -> None:
    chat = Conversation()
    assert "result" in chat.tool("list_agent_sessions"), "只读工具照用"
    assert "error" not in chat.tool("update_plan", steps=["查一下", "提计划"]), "对话自己的待办照用"

    refused = chat.tool("notify_workspace", title="hi")
    assert "propose_plan" in refused["error"]
    with SessionLocal() as db:
        assert db.query(Notification).filter(Notification.workspace_id == chat.workspace).count() == 0, "拒了就什么都没做"

    assert "propose_plan" in chat.tool("host_run_command", command="git", args=["status"])["error"]
    assert "propose_plan" in chat.tool("plugin__0123456789abcdef0123456789abcdef__anything")["error"]
    assert chat.cards() == [], "被拒的卡一张都没开"


def test_cards_from_any_entry_are_refused_in_plan_mode() -> None:
    chat = Conversation()
    with SessionLocal() as db:
        user = db.get(User, chat.user_id)
        with pytest.raises(PlanModeRefusal):
            propose(db, user, workspace_id=chat.workspace, tool="http_request",
                    payload={"url": "https://example.com", "method": "POST"}, session_id=chat.session)
        db.rollback()


def test_a_plan_cannot_be_proposed_outside_plan_mode() -> None:
    chat = Conversation(mode="manual")
    assert "error" in chat.tool("propose_plan", plan="# 计划\n- 改 a")
    assert chat.cards() == []


def test_approving_the_plan_returns_to_the_previous_mode() -> None:
    chat = Conversation(mode="auto")
    chat.set_mode("plan")
    opened = chat.tool("propose_plan", plan="# 修掉登录 bug\n1. 读 auth.py\n2. 改判空\n3. 跑测试")["result"]
    autopilot.wait_for_idle_autopilot()
    [card] = chat.cards()
    assert card.id == opened["confirmation_id"] and card.status == "pending", "计划卡每次都问,auto 也不替人批"
    assert "修掉登录 bug" in card.summary

    approved = chat.as_person("post", f"/api/confirmations/{card.id}/approve", json={})
    assert approved.status_code == 200, approved.text
    autopilot.wait_for_idle_autopilot()
    [card] = chat.cards()
    assert card.status == "executed" and card.result["permission_mode"] == "auto" and card.result["approved"] is True
    assert "agent_sessions" in approved.json()["writes"], "界面据此重新拉会话,档位自己换回去"
    assert (chat.row().permission_mode, chat.row().plan_return_mode) == ("auto", None)
    assert "error" not in chat.tool("update_plan", steps=["改判空"])
    assert chat.tool("notify_workspace", title="done").get("error") is None, "回到原档之后照常做"


def test_the_plan_card_never_joins_the_always_allow_list() -> None:
    """计划卡批的是「从现在起可以改东西了」:进了「本会话始终允许」就等于没有这一档。"""
    chat = Conversation()
    refused = chat.as_person("post", f"/api/agent/sessions/{chat.session}/allowances",
                             json={"tool": "propose_plan", "permission": "edit"})
    assert refused.status_code in (400, 409, 422), refused.text
    assert chat.row().auto_allow_tools in (None, [])


def test_rejecting_the_plan_stays_in_plan_mode() -> None:
    chat = Conversation()
    card_id = chat.tool("propose_plan", plan="# 计划\n- 全删了重写")["result"]["confirmation_id"]
    assert chat.as_person("post", f"/api/confirmations/{card_id}/reject").status_code == 200
    assert chat.row().permission_mode == "plan"


def test_an_empty_plan_is_refused_at_the_card() -> None:
    chat = Conversation()
    assert "error" in chat.tool("propose_plan", plan="   ")


def test_the_prompt_says_so_only_in_plan_mode() -> None:
    chat = Conversation()
    with SessionLocal() as db:
        session = db.get(AgentSession, chat.session)
        assert PLAN_MODE_NOTE in build_system_prompt(db, session)
        session.permission_mode = "manual"
        assert PLAN_MODE_NOTE not in build_system_prompt(db, session)
        db.rollback()
