"""外部应用(ADR 0125 决定 1 + 决定 3 的批准闸):建、作用域、工作区限定、吊销、代为确认。

外部应用拿到的是**一件事的钥匙**,不是这个人的全部:
- 只有坐在电脑前的人能建、能吊销;应用、手机、服务令牌都不能再发令牌;
- 能走哪些路由看作用域(core/app_scopes),表里没有的一律 403;
- 只碰建它时选的那个工作区 —— 别的工作区对它来说不存在(404);
- 替人确认卡只认勾过的那几档,「每次都问」的工具永远留在 Mosael 里点;
- 吊销之后下一次请求就是 401。
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from app.core.app_scopes import APP_SCOPES, app_request_allowed
from app.domain.agent_apps import APPROVABLE
from app.core.db import SessionLocal
from app.core.security import APP_TOKEN_PREFIX, find_session, mint_service_session, renew_if_stale
from app.db.models import AgentApp, AgentSession, AuthSession, ToolConfirmation, now
from tests.test_agent_queue import _session
from tests.util import fresh_client, second_client, user_id


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _workspace_of(session_id: str) -> str:
    with SessionLocal() as db:
        return db.get(AgentSession, session_id).workspace_id


def _create(client, workspace_id: str, *, scopes=("agent:run",), approves=(), name="Claude Code"):
    return client.post(
        "/api/agent-apps",
        json={"name": name, "workspace_id": workspace_id, "scopes": list(scopes), "approves": list(approves)},
    )


def _card(session_id: str, *, tool: str = "create_workflow", permission: str = "edit", payload=None) -> str:
    with SessionLocal() as db:
        session = db.get(AgentSession, session_id)
        card = ToolConfirmation(workspace_id=session.workspace_id, tool=tool, permission=permission, summary="卡",
                                payload=payload or {"name": "x"}, session_id=session_id, requested_by="pi-agent")
        db.add(card)
        db.commit()
        return card.id


def _status(card_id: str) -> ToolConfirmation:
    with SessionLocal() as db:
        card = db.get(ToolConfirmation, card_id)
        db.expunge(card)
        return card


# ---------- 建与列 ----------


def test_建好拿到一次令牌_列表里不再给原文() -> None:
    client = fresh_client()
    ws = _workspace_of(_session(client))
    res = _create(client, ws, scopes=("agent:run", "cards:approve"), approves=("edit", "ai-cost"))
    assert res.status_code == 201, res.text
    created = res.json()
    assert created["token"].startswith(APP_TOKEN_PREFIX)
    assert created["scopes"] == ["agent:run", "cards:approve"]
    assert created["expires_at"] is not None

    listed = client.get("/api/agent-apps", params={"workspace_id": ws}).json()
    assert [one["id"] for one in listed] == [created["id"]]
    assert "token" not in listed[0]
    with SessionLocal() as db:
        credential = find_session(db, created["token"])
        assert credential.kind == "app" and credential.app_id == created["id"]
        assert credential.token != created["token"], "库里只存摘要"


@pytest.mark.parametrize(
    ("scopes", "approves"),
    [
        (("agent:run",), ("edit",)),  # 没勾「替我确认」却带了档位
        (("cards:approve",), ()),  # 勾了却一档都没选
    ],
)
def test_作用域与档位对不上就不建(scopes, approves) -> None:
    client = fresh_client()
    ws = _workspace_of(_session(client))
    assert _create(client, ws, scopes=scopes, approves=approves).status_code == 422


def test_只有坐在电脑前的人能建能吊销() -> None:
    client = fresh_client()
    sid = _session(client)
    ws = _workspace_of(sid)
    created = _create(client, ws, scopes=APP_SCOPES, approves=("edit",)).json()
    app_token = _bearer(created["token"])

    # 应用令牌给自己再配一把:路由不在它的作用域里。
    assert _create(client, ws).status_code == 201
    assert client.post("/api/agent-apps", headers=app_token,
                       json={"name": "x", "workspace_id": ws, "scopes": ["agent:run"]}).status_code == 403
    assert client.delete(f"/api/agent-apps/{created['id']}", headers=app_token).status_code == 403
    assert client.put(f"/api/agent-apps/{created['id']}", headers=app_token,
                      json={"name": "x", "scopes": list(APP_SCOPES), "approves": list(APPROVABLE)}).status_code == 403
    # 服务令牌同样不行。
    with SessionLocal() as db:
        service = _bearer(mint_service_session(db, user_id(), agent_session_id=sid))
    assert client.get("/api/agent-apps", params={"workspace_id": ws}, headers=service).status_code == 403


def _edit(client, app_id: str, *, name="Claude Code", scopes=("agent:run",), approves=()):
    return client.put(f"/api/agent-apps/{app_id}", json={"name": name, "scopes": list(scopes), "approves": list(approves)})


def test_改了作用域_同一把令牌下一次请求就按新的放行() -> None:
    client = fresh_client()
    sid = _session(client)
    ws = _workspace_of(sid)
    created = _create(client, ws, scopes=("agent:run",)).json()
    token = _bearer(created["token"])
    assert client.get("/api/agent/tools", headers=token).status_code == 403

    edited = _edit(client, created["id"], name="  改过的  ", scopes=("tools:call", "cards:approve"), approves=("ai-cost", "edit"))
    assert edited.status_code == 200, edited.text
    assert (edited.json()["name"], edited.json()["scopes"], edited.json()["approves"]) == (
        "改过的", ["tools:call", "cards:approve"], ["edit", "ai-cost"],
    ), "名字去空白、作用域与档位按声明排"
    assert edited.json()["workspace_id"] == ws
    assert client.get("/api/agent/tools", headers=token).status_code == 200
    assert client.get(f"/api/agent/sessions/{sid}", headers=token).status_code == 403, "去掉的作用域当场收回"
    card = _card(sid)
    assert client.post(f"/api/confirmations/{card}/approve", headers=token).status_code == 200


@pytest.mark.parametrize(
    ("scopes", "approves"),
    [((), ()), (("agent:run",), ("edit",)), (("cards:approve",), ())],
)
def test_改成说不通的就不改(scopes, approves) -> None:
    client = fresh_client()
    ws = _workspace_of(_session(client))
    created = _create(client, ws).json()
    assert _edit(client, created["id"], scopes=scopes, approves=approves).status_code == 422
    assert client.get("/api/agent-apps", params={"workspace_id": ws}).json()[0]["scopes"] == ["agent:run"]


def test_别人的和吊销了的改不了() -> None:
    client = fresh_client()
    ws = _workspace_of(_session(client))
    created = _create(client, ws).json()
    assert _edit(second_client(), created["id"]).status_code == 404, "别人建的应用对他不存在"
    assert client.delete(f"/api/agent-apps/{created['id']}").status_code == 204
    assert _edit(client, created["id"]).status_code == 404


def test_应用问我是谁_拿到自己的工作区与档位_别的凭据没有() -> None:
    client = fresh_client()
    ws = _workspace_of(_session(client))
    created = _create(client, ws, name="脚本", scopes=("cards:approve", "agent:run"), approves=("ai-cost", "edit")).json()
    me = client.get("/api/agent-apps/current", headers=_bearer(created["token"]))
    assert me.status_code == 200, me.text
    assert me.json() == {"id": created["id"], "name": "脚本", "workspace_id": ws,
                         "scopes": ["agent:run", "cards:approve"], "approves": ["edit", "ai-cost"]}
    assert client.get("/api/agent-apps/current").status_code == 404, "登录令牌没有「当前应用」"


# ---------- 作用域与工作区 ----------


def test_作用域外的路由一律不给() -> None:
    client = fresh_client()
    sid = _session(client)
    ws = _workspace_of(sid)
    token = _bearer(_create(client, ws, scopes=("agent:run",)).json()["token"])

    assert client.get(f"/api/agent/sessions/{sid}", headers=token).status_code == 200
    assert client.get("/api/agent/sessions", params={"workspace_id": ws}, headers=token).status_code == 200
    # 工作区清单、设置、素材:不是这把钥匙的事。
    assert client.get("/api/workspaces", headers=token).status_code == 403
    assert client.get("/api/auth/me", headers=token).status_code == 403
    # 没有 cards:approve,批不了卡。
    card = _card(sid)
    assert client.post(f"/api/confirmations/{card}/approve", headers=token).status_code == 403
    assert _status(card).status == "pending"


def test_别的工作区对它来说不存在() -> None:
    client = fresh_client()
    home = _session(client)
    other_ws = client.post("/api/workspaces", json={"name": "另一个"}).json()["id"]
    elsewhere = client.post("/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": other_ws}).json()["id"]
    token = _bearer(_create(client, _workspace_of(home), scopes=("agent:run", "cards:approve"), approves=("edit",)).json()["token"])

    assert client.get(f"/api/agent/sessions/{home}", headers=token).status_code == 200
    assert client.get(f"/api/agent/sessions/{elsewhere}", headers=token).status_code == 404
    assert client.post("/api/agent/sessions", headers=token,
                       json={"home": {"kind": "studio"}, "workspace_id": other_ws}).status_code == 404
    card = _card(elsewhere)
    assert client.post(f"/api/confirmations/{card}/approve", headers=token).status_code == 404
    # 同一个人用登录态照旧都看得见。
    assert client.get(f"/api/agent/sessions/{elsewhere}").status_code == 200


def test_吊销之后下一次请求就是401() -> None:
    client = fresh_client()
    sid = _session(client)
    ws = _workspace_of(sid)
    created = _create(client, ws).json()
    token = _bearer(created["token"])
    assert client.get(f"/api/agent/sessions/{sid}", headers=token).status_code == 200

    assert client.delete(f"/api/agent-apps/{created['id']}").status_code == 204
    assert client.get(f"/api/agent/sessions/{sid}", headers=token).status_code == 401
    assert client.get("/api/agent-apps", params={"workspace_id": ws}).json() == []
    with SessionLocal() as db:
        assert db.get(AgentApp, created["id"]).revoked_at is not None, "行留着,批过的卡还指着它"
    assert client.delete(f"/api/agent-apps/{created['id']}").status_code == 404


def test_被用着就往后续() -> None:
    client = fresh_client()
    ws = _workspace_of(_session(client))
    created = _create(client, ws).json()
    with SessionLocal() as db:
        credential = find_session(db, created["token"])
        credential.expires_at = now() + timedelta(days=1)
        db.commit()
        renew_if_stale(db, credential)
        assert credential.expires_at - now() > timedelta(days=80)


# ---------- 代为确认(决定 3 的三道闸)----------


def test_勾过的档位替人确认_留痕记下是哪个应用() -> None:
    client = fresh_client()
    sid = _session(client)
    app = _create(client, _workspace_of(sid), scopes=("cards:approve",), approves=("edit",)).json()
    card = _card(sid)

    res = client.post(f"/api/confirmations/{card}/approve", headers=_bearer(app["token"]))
    assert res.status_code == 200, res.text
    settled = _status(card)
    assert settled.status != "pending"
    assert (settled.decision_mode, settled.decided_by, settled.decided_via) == ("host", user_id(), app["id"])


def test_档位没勾的卡留在Mosael里等人点() -> None:
    client = fresh_client()
    sid = _session(client)
    token = _bearer(_create(client, _workspace_of(sid), scopes=("cards:approve",), approves=("edit",)).json()["token"])
    card = _card(sid, permission="ai-cost")

    assert client.post(f"/api/confirmations/{card}/approve", headers=token).status_code == 403
    assert _status(card).status == "pending"
    # 人在 Mosael 里照旧批得了。
    assert client.post(f"/api/confirmations/{card}/approve").status_code != 403


def test_每次都问的工具外部应用代批不了() -> None:
    client = fresh_client()
    sid = _session(client)
    token = _bearer(_create(client, _workspace_of(sid), scopes=("cards:approve",), approves=("edit",)).json()["token"])
    card = _card(sid, tool="create_skill", payload={"name": "x", "description": "d", "body": "b", "enable": True})

    assert client.post(f"/api/confirmations/{card}/approve", headers=token).status_code == 403
    assert _status(card).status == "pending"


def test_拒绝也记下是哪个应用() -> None:
    client = fresh_client()
    sid = _session(client)
    app = _create(client, _workspace_of(sid), scopes=("cards:approve",), approves=("edit",)).json()
    card = _card(sid, permission="external")  # 拒绝不产生后果,不看档位

    assert client.post(f"/api/confirmations/{card}/reject", headers=_bearer(app["token"])).status_code == 200
    settled = _status(card)
    assert (settled.status, settled.decision_mode, settled.decided_via) == ("rejected", "host", app["id"])


# ---------- 路由表 ----------


def test_路由表() -> None:
    run, call, approve = ["agent:run"], ["tools:call"], ["cards:approve"]
    assert app_request_allowed(run, "POST", "/api/agent/sessions")
    assert app_request_allowed(run, "POST", "/api/agent/sessions/s1/messages")
    assert app_request_allowed(run, "GET", "/api/agent/sessions/s1/stream")
    assert app_request_allowed(run, "POST", "/api/agent/sessions/s1/stop")
    assert not app_request_allowed(run, "PATCH", "/api/agent/sessions/s1"), "改会话设置(权限模式)不是跑一件事"
    assert not app_request_allowed(run, "POST", "/api/confirmations/c1/approve")
    assert app_request_allowed(call, "POST", "/api/agent/tools/create_workflow")
    assert not app_request_allowed(call, "GET", "/api/agent/capabilities"), "能力目录里有插件工具和只给内部的,不对外"
    assert not app_request_allowed(call, "POST", "/api/agent/sessions")
    assert app_request_allowed(approve, "POST", "/api/confirmations/c1/approve")
    assert not app_request_allowed(approve, "POST", "/api/confirmations/c1/answer")
    assert not app_request_allowed(["admin"], "GET", "/api/agent/sessions"), "认不出的作用域不给任何路由"
    assert not app_request_allowed(APP_SCOPES, "POST", "/api/agent-apps")
    assert not app_request_allowed(APP_SCOPES, "GET", "/api/agent/sessions/s1/messages/../../../workspaces")


def test_用户删了应用随之消失() -> None:
    """凭据外键随应用级联:建应用不该留下删不掉的凭据行。"""
    client = fresh_client()
    ws = _workspace_of(_session(client))
    created = _create(client, ws).json()
    with SessionLocal() as db:
        db.delete(db.get(AgentApp, created["id"]))
        db.commit()
        assert db.query(AuthSession).filter(AuthSession.app_id == created["id"]).count() == 0
