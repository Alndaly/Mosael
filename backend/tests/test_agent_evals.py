"""评测框架本身(ADR 0126 决定 3):真模型的通过率不进 CI,但「用例读得对、打分算得对、runner 接得通」要进。

- 用例:`evals/cases/` 里每一条都读得出来;手写拼错的键当场报错,不悄悄少验一项;
- 打分:从一份导出读出调过的工具(含子智能体那几步)、开过的卡、最后的回答、token 与费用,按期望逐项判;
- runner:用假的回合运行时跑**两条**用例 —— 同一个过程,卡批了就过、卡拒了就没过,而且没过在该没过的那几项上。
  准备(工作区、种子图、临时信任目录)、批卡、等答完、导出、量状态、收拾,走的是和真跑同一条路。
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ConfigDict, ValidationError

from app.ai.sidecar.pi_client import TurnResult
from app.core.db import SessionLocal
from app.db.models import AgentSession, ToolConfirmation, User
from app.domain.agent.confirmable import registry
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool
from app.domain.agent.proposals import propose
from evals.case import EvalCase, load_cases
from evals.report import RunReport, render_json, render_markdown
from evals.runner import EvalRunner, Model, decide
from evals.scoring import Check, score
from evals.transcript import parse_transcript
from tests.test_agent_skills import _configured
from tests.turn_runtime_fake import use_fake_turn_runtime
from tests.util import fresh_client

WRITE = "zz_eval_write"


class _AnyPayload(CardRequest):
    model_config = ConfigDict(extra="allow")


@pytest.fixture
def write_tool(monkeypatch):
    """一张会改文件的卡:批了就把 `text` 写进 `path`。只在这里登记,测完撤掉。"""

    def execute(db, confirmation, actor) -> dict[str, Any]:
        Path(confirmation.payload["path"]).write_text(confirmation.payload["text"], encoding="utf-8")
        return {"ok": True}

    monkeypatch.setitem(registry._TOOLS, WRITE, ConfirmableTool(
        name=WRITE, permission="edit", cost="none", summarize=lambda db, payload: ("confirm_noteUntitled", {}),
        execute=execute, writes=(), request=_AnyPayload,
    ))


# —— 用例 ——————————————————————————————————————————————————————————————————————————————


def test_仓库里的用例都读得出来_id和文件名一致() -> None:
    cases = load_cases()
    assert {case.id for case in cases} >= {"organize-assets", "trim-timeline", "build-workflow", "fix-and-test"}
    assert [case.id for case in load_cases(["coding"])] == ["fix-and-test"], "按标签挑"
    with pytest.raises(ValueError, match="没有这些用例"):
        load_cases(["no-such-case"])


@pytest.mark.parametrize("broken", [
    {"expect": {"tool_called": ["x"]}},  # 拼错的键
    {"home": "project"},  # 在项目里开,却没准备项目
    {"expect": {"state": [{"file": "a.txt", "contains": "x"}]}},  # 看文件,却没准备信任目录
    {"setup": {"images": [{"name": "a.png"}], "project": {"name": "P", "clips": ["b.png"]}}},  # 摆了没准备的素材
])
def test_写错的用例当场报出来_不悄悄少验(broken: dict) -> None:
    base = {"id": "x", "title": "x", "messages": ["hi"], "expect": {}}
    with pytest.raises(ValidationError):
        EvalCase.model_validate({**base, **broken})


def test_卡怎么批_按工具通配先写先算_都不中按缺省() -> None:
    case = EvalCase.model_validate({
        "id": "x", "title": "x", "messages": ["hi"], "expect": {},
        "approvals": {"default": "approve", "tools": {"delete_*": "reject", "delete_assets": "approve"}},
    })
    assert decide(case.approvals, "delete_assets") == "reject"
    assert decide(case.approvals, "create_workflow") == "approve"
    shorthand = EvalCase.model_validate({"id": "x", "title": "x", "messages": ["hi"], "expect": {}, "approvals": "reject"})
    assert decide(shorthand.approvals, "anything") == "reject"


# —— 打分 ——————————————————————————————————————————————————————————————————————————————


def _exported() -> str:
    records = [
        {"type": "session", "format": "mosael.agent-session/1"},
        {"type": "message", "role": "user", "content": "整理素材"},
        {"type": "message", "role": "assistant", "content": "全文", "steps": [
            {"kind": "text", "text": "我先查一下素材"},
            {"kind": "tool", "id": "t1", "name": "list_assets", "status": "done"},
            {"kind": "tool", "id": "t2", "name": "run_subagent", "status": "done", "steps": [
                {"kind": "tool", "id": "s1", "name": "analyze_asset", "status": "done"},
            ]},
            {"kind": "tool", "id": "t3", "name": "update_asset_tags", "status": "done",
             "confirmation": {"id": "c1", "status": "executed"}},
            {"kind": "thinking", "text": "想想怎么说"},
            {"kind": "text", "text": "打好了「海边」标签。"},
        ], "usage": {"duration_seconds": 12.5, "tokens": {"input_tokens": 1200, "output_tokens": 300}},
            "billing": [{"operation": "agent_turn", "cost": 0.0125, "currency": "CNY"}, {"operation": "agent_subagent"}]},
        {"type": "confirmation", "tool": "delete_assets", "status": "rejected"},
    ]
    return "\n".join(json.dumps(record, ensure_ascii=False) for record in records) + "\n"


def test_导出读成过程_回答只是末尾那段_子智能体的步骤也算() -> None:
    transcript = parse_transcript(_exported())
    assert [call.name for call in transcript.tool_calls] == ["list_assets", "run_subagent", "analyze_asset", "update_asset_tags"]
    assert [(card.tool, card.status) for card in transcript.cards] == [("update_asset_tags", "executed"), ("delete_assets", "rejected")]
    assert transcript.answer == "打好了「海边」标签。", "中途那句「我先查一下」是旁白,不是回答"
    assert (transcript.input_tokens, transcript.output_tokens, transcript.model_seconds) == (1200, 300, 12.5)
    assert transcript.cost == {"CNY": 0.0125} and transcript.unpriced_calls == 1


def test_打分逐项判_没过的写清实际是什么() -> None:
    case = EvalCase.model_validate({"id": "x", "title": "x", "messages": ["hi"], "expect": {
        "tools_called": ["list_assets", "analyze_*", "create_workflow"],
        "tools_not_called": ["delete_*"],
        "cards_opened": ["delete_assets"],
        "answer_contains": ["海边", "城市"],
        "answer_excludes": ["抱歉"],
    }})
    checks = score(case.expect, parse_transcript(_exported()), [Check("GET /api/assets 有「海边」", True)])
    assert [(check.name, check.passed) for check in checks] == [
        ("调过 list_assets", True),
        ("调过 analyze_*", True),
        ("调过 create_workflow", False),
        ("没调 delete_*", True),
        ("开过 delete_assets 的卡", True),
        ("回答里有「海边」", True),
        ("回答里有「城市」", False),
        ("回答里没有「抱歉」", True),
        ("GET /api/assets 有「海边」", True),
    ]
    failed = {check.name: check.detail for check in checks if not check.passed}
    assert failed["调过 create_workflow"] == "实际调过: analyze_asset, list_assets, run_subagent, update_asset_tags"
    assert failed["回答里有「城市」"] == "回答: 打好了「海边」标签。"


# —— runner(假的回合运行时)—————————————————————————————————————————————————————————————


def _scripted_turn():
    """一轮「智能体」:先列素材,再开一张改文件的卡、等人拍板,批了说改好了,拒了说没改成。"""

    def run(adapter, *, prompt, on_tool, on_delta, session_key, workspace_id, **_):
        on_tool({"type": "tool_start", "toolCallId": "t1", "name": "list_assets", "args": {}})
        on_tool({"type": "tool_end", "toolCallId": "t1", "result": {"content": [{"type": "text", "text": "[]"}]}})
        on_tool({"type": "tool_start", "toolCallId": "t2", "name": WRITE, "args": {}})
        folder = prompt.split("目录:", 1)[1].strip()
        with SessionLocal() as db:
            user = db.get(User, db.get(AgentSession, session_key).owner_user_id)
            card_id = propose(db, user, workspace_id=workspace_id, tool=WRITE, session_id=session_key, tool_call_id="t2",
                              payload={"path": f"{folder}/note.txt", "text": "新内容"}).id
            db.commit()
        status = "pending"
        while status in ("pending", "approved"):
            time.sleep(0.05)
            with SessionLocal() as db:
                status = db.get(ToolConfirmation, card_id).status
        done = status == "executed"
        on_tool({"type": "tool_end", "toolCallId": "t2", "isError": not done, "result": "ok" if done else "rejected"})
        text = "改好了。" if done else "没改成。"
        on_delta(text)
        return TurnResult(text=text)

    return run


def _case(case_id: str, approvals: str) -> EvalCase:
    return EvalCase.model_validate({
        "id": case_id, "title": f"假的一轮({approvals})",
        "setup": {"images": [{"name": "a.png"}], "folder": {"note.txt": "旧内容"}},
        "messages": ["改一下 note.txt,目录:{folder}"],
        "approvals": approvals,
        "expect": {
            "tools_called": ["list_assets", WRITE],
            "cards_opened": [WRITE],
            "answer_contains": ["改好了"],
            "state": [
                {"file": "note.txt", "contains": "新内容"},
                {"api": "/api/assets?workspace_id={workspace_id}", "contains": "{asset:a.png}"},
            ],
        },
    })


def test_runner用假的回合跑两条_批了就过_拒了没过在该没过的地方(write_tool, monkeypatch) -> None:
    client = fresh_client()
    _configured()
    use_fake_turn_runtime(monkeypatch, run=_scripted_turn())
    profile = client.get("/api/settings/providers").json()[0]
    runner = EvalRunner(client, Model(provider_profile_id=profile["id"], name="m"), run_id="t", poll_seconds=0.05)

    passed = runner.run(_case("approved", "approve"))
    assert passed.error is None, passed.error
    assert [check.name for check in passed.checks if not check.passed] == []
    assert passed.passed and passed.transcript is not None
    assert [card.status for card in passed.transcript.cards] == ["executed"]

    failed = runner.run(_case("rejected", "reject"))
    assert failed.error is None, failed.error
    assert [check.name for check in failed.checks if not check.passed] == ["回答里有「改好了」", "文件 note.txt 有「新内容」"]
    assert not failed.passed

    #: 跑完收拾干净:两条用例各建的工作区都删了;共享出去的临时目录也撤回了。
    assert client.get("/api/workspaces").json() == []
    assert client.get("/api/admin/shared-host-folders").json()["folders"] == []

    report = RunReport(model="P:m", commit="abc123", started_at=datetime(2026, 12, 14, 9, 30),
                       results=[passed, failed])
    markdown = render_markdown(report)
    assert "通过:**1 / 2**(50%)" in markdown
    assert "- ❌ 文件 note.txt 有「新内容」:没有「新内容」" in markdown
    assert "- 它最后说的:没改成。" in markdown, "没过的那条摆出它最后说了什么 —— 一轮没跑起来时原因就在这句里"
    assert json.loads(render_json(report))["cases"][1]["tools"] == ["list_assets", WRITE]


def test_一直等不到答完_到点停下记成没跑完_检查照样做(write_tool, monkeypatch) -> None:
    client = fresh_client()
    _configured()

    #: 这一轮卡在一个问题上,直到 runner 交了卷才放行 —— 等的是事件,不是一段时间。
    release = threading.Event()

    def stuck(adapter, *, on_tool, session_key, **_):
        on_tool({"type": "tool_start", "toolCallId": "t1", "name": "ask_user", "args": {"question": "要哪个?"}})
        release.wait(30)
        return TurnResult(text="")

    use_fake_turn_runtime(monkeypatch, run=stuck)
    profile = client.get("/api/settings/providers").json()[0]
    runner = EvalRunner(client, Model(provider_profile_id=profile["id"], name="m"), run_id="t", poll_seconds=0.05)
    case = EvalCase.model_validate({
        "id": "stuck", "title": "卡在问题上", "messages": ["做点什么"], "limits": {"minutes": 0.01},
        "expect": {"tools_called": ["ask_user"]},
    })
    try:
        result = runner.run(case)
    finally:
        release.set()
    assert result.error is not None and "还没答完" in result.error
    assert not result.passed
