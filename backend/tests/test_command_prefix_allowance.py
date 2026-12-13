"""命令前缀授权(ADR 0125 决定 6,修订 ADR 0106):卡上「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」。

  · 开卡时算好前缀和信任目录写进 payload;开关缺省关,模型不能替人打开(卡的请求模型不收它);
  · 人亲手批一张开着它的卡 → 记一条;外部应用代批、自动放行都不记;
  · `decide()` 只认三条都满足的调用:前缀覆盖、工作目录在那个信任目录下、同一对话 —— 外加是批它的那个人;
  · 撤掉一条,之后的卡又要问。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import AgentSession, CommandAllowance, ToolConfirmation, User
from app.domain import host_files
from app.domain.agent import autopilot
from app.domain.agent.confirmations import prepare_confirmation
from app.domain.agent.errors import ConfirmationError
from tests.util import fresh_client, second_client


@pytest.fixture
def home(tmp_path: Path, monkeypatch) -> dict[str, Path]:
    """家目录换成临时目录:部署管理员的两个默认信任目录都落在这里。"""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(settings, "local_desktop", True)
    documents = (tmp_path / "Documents" / "Mosael").resolve()
    downloads = (tmp_path / "Downloads" / "Mosael").resolve()
    (documents / "proj" / "sub").mkdir(parents=True)
    downloads.mkdir(parents=True)
    return {"documents": documents, "downloads": downloads}


def _conversation(client) -> tuple[str, str, str]:
    """一次真的对话;返回 (工作区, 会话, 人自己的登录头)。之后 client 用的是这次对话的回合令牌。"""
    own_login = client.headers["Authorization"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace, "title": "T"}
    ).json()["id"]
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        client.headers["Authorization"] = f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"
    return workspace, session, own_login


def _run(client, command: str, args: list[str], cwd: Path) -> str:
    response = client.post(
        "/api/agent/tools/host_run_command", json={"arguments": {"command": command, "args": args, "cwd": str(cwd)}},
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]["confirmation_id"]


def _card(card_id: str) -> ToolConfirmation:
    autopilot.wait_for_idle_autopilot()
    with SessionLocal() as db:
        card = db.get(ToolConfirmation, card_id)
        assert card is not None
        db.expunge(card)
        return card


def _approve(client, own_login: str, card_id: str, **choices: bool) -> None:
    turn_token = client.headers["Authorization"]
    client.headers["Authorization"] = own_login
    response = client.post(f"/api/confirmations/{card_id}/approve", json={"choices": choices})
    client.headers["Authorization"] = turn_token
    assert response.status_code == 200, response.text


def test_the_card_carries_the_prefix_and_root_and_the_switch_starts_off(home) -> None:
    client = fresh_client()
    workspace, session, _ = _conversation(client)
    card_id = _run(client, "ls", ["sub"], home["documents"] / "proj")

    card = _card(card_id)
    assert card.payload["_prefix"] == ["ls", "sub"]
    assert card.payload["_root"] == str(home["documents"])
    assert card.payload["_cwd"] == str(home["documents"] / "proj")
    listed = client.get(f"/api/confirmations?workspace_id={workspace}&session_id={session}").json()
    assert next(one for one in listed if one["id"] == card_id)["choices"] == {"allow_prefix": False}


def test_a_command_without_a_safe_prefix_offers_no_switch(home) -> None:
    client = fresh_client()
    _conversation(client)
    assert "_prefix" not in _card(_run(client, "ls", ["-la"], home["documents"])).payload


def test_the_model_cannot_tick_the_switch_itself(home) -> None:
    client = fresh_client()
    workspace, session, _ = _conversation(client)
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        with pytest.raises(ConfirmationError) as caught:
            prepare_confirmation(
                db, workspace_id=workspace, tool="host_run_command", actor_id=user.id, session_id=session,
                payload={"command": "ls", "args": ["sub"], "cwd": str(home["documents"]), "allow_prefix": True},
            )
    assert caught.value.key == "confirmErr_badRequest"


def test_approving_with_the_switch_on_records_one_allowance_and_covers_later_cards(home) -> None:
    client = fresh_client()
    _workspace, session, own_login = _conversation(client)
    project = home["documents"] / "proj"
    first = _run(client, "ls", ["sub"], project)
    _approve(client, own_login, first, allow_prefix=True)
    assert _card(first).status == "executed"

    with SessionLocal() as db:
        [entry] = db.query(CommandAllowance).all()
        assert (entry.session_id, entry.tool, entry.prefix, entry.root) == (
            session, "host_run_command", ["ls", "sub"], str(home["documents"]),
        )
        assert entry.confirmation_id == first

    covered = _card(_run(client, "ls", ["sub", "deeper"], project / "sub"))
    assert covered.status == "executed" and covered.decision_mode == "grant"
    assert covered.decision_detail["prefix"] == ["ls", "sub"] and covered.decision_detail["allowance"] == entry.id

    #: 另一个前缀、另一个信任目录:照样问
    assert _card(_run(client, "ls", ["other"], project)).status == "pending"
    assert _card(_run(client, "ls", ["sub"], home["downloads"])).status == "pending"


def test_approving_with_the_switch_off_records_nothing(home) -> None:
    client = fresh_client()
    _workspace, _session, own_login = _conversation(client)
    first = _run(client, "ls", ["sub"], home["documents"])
    _approve(client, own_login, first)
    assert _card(_run(client, "ls", ["sub"], home["documents"])).status == "pending"
    with SessionLocal() as db:
        assert db.query(CommandAllowance).count() == 0


def _login_of(client) -> str:
    """fresh_client 的登录在 _conversation 里换成了回合令牌;重新登录一次拿回人自己的那一份。"""
    from tests.util import login_as

    turn = client.headers["Authorization"]
    login_as(client, "tester")
    own = client.headers["Authorization"]
    client.headers["Authorization"] = turn
    return own


def _row(db, session: str, user: str, cwd: Path, args: list[str], **fields) -> ToolConfirmation:
    session_row = db.get(AgentSession, session)
    assert session_row is not None
    card = prepare_confirmation(
        db, workspace_id=session_row.workspace_id, tool="host_run_command", actor_id=user, session_id=session,
        payload={"command": "ls", "args": args, "cwd": str(cwd)},
    )
    for key, value in fields.items():
        setattr(card, key, value)
    db.add(card)
    db.flush()
    return card


def test_only_a_hand_approval_with_the_switch_on_records(home) -> None:
    from app.domain.agent import command_allowances

    client = fresh_client()
    _workspace, session, _ = _conversation(client)
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        for mode in ("host", "bypass", "auto", "grant"):
            card = _row(db, session, user.id, home["documents"], ["sub"], decision_mode=mode, decided_by=user.id)
            card.payload = {**card.payload, "allow_prefix": True}
            assert command_allowances.record_from_card(db, card) is None, mode
        by_hand = _row(db, session, user.id, home["documents"], ["sub"], decision_mode="manual", decided_by=user.id)
        by_hand.payload = {**by_hand.payload, "allow_prefix": True}
        assert command_allowances.record_from_card(db, by_hand) is not None
        assert command_allowances.record_from_card(db, by_hand) is None, "同一条不记两遍"
        db.rollback()


def test_decide_needs_all_three_conditions_and_the_same_person(home, monkeypatch) -> None:
    client = fresh_client()
    _workspace, session, _ = _conversation(client)
    other_session = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": _workspace, "title": "T2"},
        headers={"Authorization": _login_of(client)},
    ).json()["id"]
    project = home["documents"] / "proj"
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        db.add(CommandAllowance(session_id=session, tool="host_run_command", prefix=["ls", "sub"],
                                root=str(home["documents"]), granted_by=user.id))
        db.flush()

        assert autopilot.decide(db, user, _row(db, session, user.id, project, ["sub"])).mode == "grant"
        assert not autopilot.decide(db, user, _row(db, session, user.id, project, ["other"])).approve, "前缀"
        assert not autopilot.decide(db, user, _row(db, session, user.id, home["downloads"], ["sub"])).approve, "信任目录"
        assert not autopilot.decide(db, user, _row(db, other_session, user.id, project, ["sub"])).approve, "对话"

        stranger = User(username="stranger", display_name="S", password_hash="x")
        db.add(stranger)
        db.flush()
        # 让他也信任同一个目录:拦住他的只剩「授权是谁给的」这一条(否则信任目录那一条先把他挡了,测不到这条)。
        monkeypatch.setattr(host_files, "trusted_folders", lambda _db, *, actor: [str(home["documents"])])
        assert autopilot.decide(db, stranger, _row(db, session, user.id, project, ["sub"])).mode != "grant", "批它的人"
        db.rollback()


def test_a_root_that_is_no_longer_trusted_grants_nothing(home, monkeypatch) -> None:
    client = fresh_client()
    _workspace, session, _ = _conversation(client)
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        db.add(CommandAllowance(session_id=session, tool="host_run_command", prefix=["ls", "sub"],
                                root=str(home["documents"]), granted_by=user.id))
        db.flush()
        card = _row(db, session, user.id, home["documents"], ["sub"])
        monkeypatch.setattr(host_files, "trusted_folders", lambda _db, *, actor: [str(home["downloads"])])
        assert not autopilot.decide(db, user, card).approve
        db.rollback()


def test_the_session_lists_allowances_and_revoking_one_asks_again(home) -> None:
    client = fresh_client()
    _workspace, session, own_login = _conversation(client)
    first = _run(client, "ls", ["sub"], home["documents"])
    _approve(client, own_login, first, allow_prefix=True)

    client.headers["Authorization"] = own_login
    [listed] = client.get(f"/api/agent/sessions/{session}").json()["command_allowances"]
    assert listed["prefix"] == ["ls", "sub"] and listed["root"] == str(home["documents"])

    revoked = client.delete(f"/api/agent/sessions/{session}/command-allowances/{listed['id']}")
    assert revoked.status_code == 200 and revoked.json()["command_allowances"] == []
    assert client.delete(f"/api/agent/sessions/{session}/command-allowances/{listed['id']}").status_code == 404

    _conversation_token(client, session)
    assert _card(_run(client, "ls", ["sub"], home["documents"])).status == "pending"


def test_someone_elses_conversation_cannot_revoke(home) -> None:
    client = fresh_client()
    _workspace, session, own_login = _conversation(client)
    first = _run(client, "ls", ["sub"], home["documents"])
    _approve(client, own_login, first, allow_prefix=True)
    with SessionLocal() as db:
        entry_id = db.query(CommandAllowance).one().id
    other = second_client()
    assert other.delete(f"/api/agent/sessions/{session}/command-allowances/{entry_id}").status_code == 404
    with SessionLocal() as db:
        assert db.query(CommandAllowance).count() == 1


def _conversation_token(client, session: str) -> None:
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        client.headers["Authorization"] = f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"
