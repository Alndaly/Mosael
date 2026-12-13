"""「命令」就是技能的两个字段(ADR 0126 决定 4,修订 ADR 0040)。

- **参数**:正文里的 `$ARGUMENTS` 在用的那一刻换成「/技能 后面那段话」。人「/」点名时那段话由输入框算好、随消息带来
  (`skill_arguments`,落库,排队那条路同样用它);模型自己 use_skill 时由它在 `arguments` 里写。`argument-hint`
  是给人看的一行提示,也进模型看到的目录(「参数:…」)。
- **只能由人点名**(`disable-model-invocation: true`):不进模型看到的技能目录、模型 use_skill 不了;人「/」点名照常挂上全文。

智能体自己建 / 改 / 复制技能时也能写这两项,没给就照旧 —— 和标题、说明、正文同一个规矩。
"""

from __future__ import annotations

from app.ai.sidecar.pi_client import TurnResult
from app.core.db import SessionLocal
from app.domain.agent import host
from app.domain.agent import prompt as agent_prompt
from app.domain.agent.skills import catalog, runtime, store
from mosael_formats.agent_skill import SkillDoc
from tests.test_agent_manages_skills import Chat
from tests.test_agent_skills import _configured, _tool, _workspace
from tests.turn_runtime_fake import use_fake_turn_runtime
from tests.util import fresh_client

ADS_BODY = "给「$ARGUMENTS」写三条卖点,再按卖点拆分镜。\n"


def _create(workspace_id: str, name: str, *, body: str = ADS_BODY, hint: str = "", user_only: bool = False) -> None:
    with SessionLocal() as db:
        doc = SkillDoc(name=name, description="做带货短视频", body=body, argument_hint=hint,
                       disable_model_invocation=user_only).with_title("做带货短视频")
        store.create(db, workspace_id, doc, origin="created", user_id=None)
        db.commit()


def test_斜杠点名带参数_ARGUMENTS换成那段话_落库带着(monkeypatch) -> None:
    seen: dict = {}

    def fake_run_turn(adapter, *, prompt, system_prompt, api_base, token, on_delta=None, **_):
        seen["prompt"] = prompt
        return TurnResult(text="好")

    use_fake_turn_runtime(monkeypatch, run=fake_run_turn)
    client = fresh_client()
    _configured()
    ws = _workspace(client)
    _create(ws, "ads")
    session = client.post("/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": ws}).json()
    sent = client.post(f"/api/agent/sessions/{session['id']}/messages", json={
        "content": "/做带货短视频 夏季防晒霜", "skills": ["ads"], "skill_arguments": " 夏季防晒霜 ",
    })
    assert sent.status_code == 200, sent.text
    assert sent.json()["payload"]["skill_arguments"] == "夏季防晒霜"
    assert host.wait_for_idle_turns()
    assert "给「夏季防晒霜」写三条卖点" in seen["prompt"] and "$ARGUMENTS" not in seen["prompt"]

    plain = client.post(f"/api/agent/sessions/{session['id']}/messages", json={"content": "随便聊", "skill_arguments": "x"})
    assert "skill_arguments" not in plain.json()["payload"], "没点名技能就没有参数可填"


def test_排队那条路同样填参数() -> None:
    """排队的消息晚一点跑,它和直发走的是同一个 user_prompt,读的是落库的 payload。"""
    client = fresh_client()
    ws = _workspace(client)
    _create(ws, "ads")
    with SessionLocal() as db:
        prompt = agent_prompt.user_prompt("/做带货短视频 遮阳伞", {"skills": ["ads"], "skill_arguments": "遮阳伞"},
                                          db=db, workspace_id=ws)
    assert "给「遮阳伞」写三条卖点" in prompt


def test_use_skill_带参数_目录里写着要什么参数() -> None:
    client = fresh_client()
    ws = _workspace(client)
    _create(ws, "ads", hint="<商品名>")
    with SessionLocal() as db:
        listing = runtime.skills_prompt(db, ws)
    assert "- ads(做带货短视频):做带货短视频(参数:<商品名>)" in listing
    result = _tool(client, "use_skill", name="ads", arguments="蓝牙耳机", workspace_id=ws)["result"]
    assert result["instructions"] == "给「蓝牙耳机」写三条卖点,再按卖点拆分镜。\n"


def test_只能由人点名的技能_不进目录_模型用不了_人点名照常挂上() -> None:
    client = fresh_client()
    ws = _workspace(client)
    _create(ws, "release-notes", body="把 $ARGUMENTS 写成发布说明\n", hint="<版本号>", user_only=True)
    with SessionLocal() as db:
        assert "release-notes" not in runtime.skills_prompt(db, ws), "模型不知道它"
        forced = runtime.forced_context(db, ws, ["release-notes"], "2.18.0")
        skill = catalog.find(db, ws, "release-notes")
    assert skill is not None and skill.active and not skill.model_invocable
    assert "把 2.18.0 写成发布说明" in forced
    assert "只能由用户" in _tool(client, "use_skill", name="release-notes", workspace_id=ws)["error"]
    [listed] = [one for one in client.get(f"/api/workspaces/{ws}/skills").json() if one["ref"] == "release-notes"]
    assert listed["invocation"] == "user" and listed["argument_hint"] == "<版本号>", "「/」菜单照它提示"


def test_智能体建技能能写这两项_改的时候没给就照旧() -> None:
    chat = Chat()
    card = chat.card("create_skill", name="weekly", description="写周报", body="整理 $ARGUMENTS 这一周\n",
                     argument_hint="<项目名>", invocation="user", workspace_id=chat.workspace_id)
    assert "disable-model-invocation: true" in card["payload"]["_skill_md"], "卡上的全文看得到「只能点名」"
    chat.approve(card)
    weekly = chat.skills()["weekly"]
    assert weekly.invocation == "user" and weekly.doc is not None and weekly.doc.argument_hint == "<项目名>"

    chat.approve(chat.card("update_skill", name="weekly", description="写周报,三段", workspace_id=chat.workspace_id))
    kept = chat.skills()["weekly"]
    assert kept.invocation == "user" and kept.doc is not None and kept.doc.argument_hint == "<项目名>", "没给就照旧"

    chat.approve(chat.card("update_skill", name="weekly", invocation="auto", workspace_id=chat.workspace_id))
    assert chat.skills()["weekly"].invocation == "auto"
    assert "invocation" in chat.error("update_skill", name="weekly", invocation="sometimes", workspace_id=chat.workspace_id)
