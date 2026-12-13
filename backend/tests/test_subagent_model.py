"""子智能体用人在设置里定的模型与思考档,账记在它实际用的那个模型上(ADR 0126 决定 1)。

- 设置页的「子智能体」一格:挑的是**对话模型**(生图模型进不来),思考档和模型分开存(可以只设思考档、模型跟随对话);
- 每一轮把这份选择交给运行时:设了模型就是那条连接的供应商描述,没设就是「跟随这一轮」;
- 子智能体花掉的另记一条 `agent_subagent`,记在它实际用的那个模型上;主轮失败了也照记(那几次调用是真的)。
"""

from __future__ import annotations

from app.ai.sidecar.pi_client import SidecarError, TurnResult
from app.core.db import SessionLocal
from app.db.models import ProviderModel, ProviderUsageEvent
from tests.test_agent_queue import _session, _wait_idle
from tests.turn_runtime_fake import use_fake_turn_runtime
from tests.util import add_provider, fresh_client

SPENT = {"requests": 2, "input_tokens": 300, "output_tokens": 40, "total_tokens": 340}


def _cheap_connection(capability_ids: list[str] | None = None) -> str:
    with SessionLocal() as db:
        profile = add_provider(
            db, name="便宜的", vendor="openai-compatible", base_url="http://127.0.0.2:1/v1",
            api_key="k2", model="cheap", capability_ids=capability_ids or ["chat"], make_default=False,
        )
        db.commit()
        return profile.id


def _record_turns(monkeypatch, result: TurnResult | Exception) -> list[dict]:
    seen: list[dict] = []

    def run(_adapter, **kwargs):
        seen.append(kwargs)
        if isinstance(result, Exception):
            raise result
        return result

    use_fake_turn_runtime(monkeypatch, run=run)
    return seen


def _subagent_events() -> list[ProviderUsageEvent]:
    with SessionLocal() as db:
        return db.query(ProviderUsageEvent).filter(ProviderUsageEvent.operation == "agent_subagent").all()


def test_设了便宜模型和思考档_这一轮交给运行时_账记在便宜模型上(monkeypatch) -> None:
    client = fresh_client()
    sid = _session(client)
    cheap = _cheap_connection()
    saved = client.put(
        "/api/settings/provider-defaults/subagent",
        json={"provider_profile_id": cheap, "model": "cheap", "thinking_level": "high"},
    )
    assert saved.status_code == 200, saved.text
    row = next(one for one in client.get("/api/settings/provider-defaults").json() if one["capability"] == "subagent")
    assert (row["provider_profile_id"], row["model"], row["thinking_level"]) == (cheap, "cheap", "high")

    seen = _record_turns(monkeypatch, TurnResult(text="好", subagent_usage=SPENT))
    client.post(f"/api/agent/sessions/{sid}/messages", json={"content": "看一遍素材"})
    assert _wait_idle(sid) == "idle"

    choice = seen[0]["subagent"]
    assert choice["model"] == "cheap" and choice["thinking_level"] == "high"
    assert choice["provider"]["base_url"] == "http://127.0.0.2:1/v1", "子智能体要拿到它自己那条连接的描述"
    [event] = _subagent_events()
    assert (event.provider_profile_id, event.model) == (cheap, "cheap"), "账要记在子智能体实际用的那个模型上"
    assert event.units["input_tokens"] == 300 and event.units["output_tokens"] == 40


def test_没设模型_跟随这一轮_思考档照设_账记在对话模型上(monkeypatch) -> None:
    client = fresh_client()
    sid = _session(client)
    assert client.put("/api/settings/provider-defaults/subagent", json={"thinking_level": "medium"}).status_code == 200

    seen = _record_turns(monkeypatch, TurnResult(text="好", subagent_usage=SPENT))
    client.post(f"/api/agent/sessions/{sid}/messages", json={"content": "看一遍素材"})
    assert _wait_idle(sid) == "idle"

    assert seen[0]["subagent"] == {"provider": None, "model": "", "thinking_level": "medium"}
    [event] = _subagent_events()
    assert event.model == "m", "跟随对话时,账记在对话那个模型上 —— 但另起一条,分得开对话和派出去的调查"


def test_什么都没设就是今天的行为_没派子智能体就不记账(monkeypatch) -> None:
    client = fresh_client()
    sid = _session(client)
    seen = _record_turns(monkeypatch, TurnResult(text="好"))
    client.post(f"/api/agent/sessions/{sid}/messages", json={"content": "你好"})
    assert _wait_idle(sid) == "idle"
    assert seen[0]["subagent"] == {"provider": None, "model": "", "thinking_level": "off"}
    assert _subagent_events() == []


def test_主轮失败了_子智能体花掉的照样记账(monkeypatch) -> None:
    client = fresh_client()
    sid = _session(client)
    _record_turns(monkeypatch, SidecarError("上游断了", subagent_usage=SPENT))
    client.post(f"/api/agent/sessions/{sid}/messages", json={"content": "看一遍素材"})
    assert _wait_idle(sid) == "idle"
    [event] = _subagent_events()
    assert event.units["input_tokens"] == 300
    assert event.status != "failed", "子智能体那几次调用是成功的,主轮失败不该把它们记成失败"


def test_那条连接停用了_跟随这一轮(monkeypatch) -> None:
    client = fresh_client()
    sid = _session(client)
    cheap = _cheap_connection()
    client.put("/api/settings/provider-defaults/subagent", json={"provider_profile_id": cheap, "model": "cheap", "thinking_level": "low"})
    with SessionLocal() as db:
        db.query(ProviderModel).filter(ProviderModel.provider_profile_id == cheap).update({"enabled": False})
        db.commit()

    seen = _record_turns(monkeypatch, TurnResult(text="好"))
    client.post(f"/api/agent/sessions/{sid}/messages", json={"content": "看一遍素材"})
    assert _wait_idle(sid) == "idle"
    assert seen[0]["subagent"]["provider"] is None and seen[0]["subagent"]["thinking_level"] == "low"


def test_子智能体那格只收对话模型_档位只收四个词() -> None:
    client = fresh_client()
    _session(client)
    painter = _cheap_connection(capability_ids=["image"])
    refused = client.put("/api/settings/provider-defaults/subagent", json={"provider_profile_id": painter, "model": "cheap"})
    assert refused.status_code == 422, refused.text
    assert client.put("/api/settings/provider-defaults/subagent", json={"thinking_level": "max"}).status_code == 422


def test_子智能体不是一种模型能力_模型清单的能力词汇里没有它() -> None:
    from app.domain.providers.defaults import DEFAULT_SLOTS, DEFAULTABLE_CAPABILITIES

    assert "subagent" in DEFAULT_SLOTS
    assert "subagent" not in DEFAULTABLE_CAPABILITIES, "那份同时是 list_provider_models 的能力词汇,没有哪个模型「会当子智能体」"
    client = fresh_client()
    assert client.get("/api/settings/capability-models/subagent").status_code == 404, "候选清单按模型能力查:子智能体那格在界面上用 chat 的清单"
