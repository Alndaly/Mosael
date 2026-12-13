"""外部应用能直接调哪些工具(ADR 0125 决定 2):登记处 ∩ `audience == "everyone"` ∩ 令牌作用域。

- 带 `tools:call` 的应用拿到的工具清单是**对外清单**,不是 Mosael 智能体那一份;
- 只给 Mosael 自己的智能体的(问人、操作这台电脑、宿主文件、记忆、技能……)和插件工具,直接调是 403,话里说清楚改走 `agent:run`;
- 能力目录(Mosael 智能体按需搜工具的那条)不对外;
- 工具里列工作区,只列它被限定的那一个。

对外清单本身钉在快照里,见 test_external_tools_are_pinned。
"""

from __future__ import annotations

import pytest

import app.agent_tools  # noqa: F401 — 登记工具
from app.core.app_scopes import AppGrant
from app.domain.agent.tools.catalog import derived_audience
from app.domain.agent.tools.exposure import ensure_exposed, external_definitions
from app.domain.permissions import PermissionDenied
from tests.test_agent_apps import _bearer, _create, _workspace_of
from tests.test_agent_queue import _session
from tests.util import fresh_client


def _app_token(client, *, scopes=("tools:call",)) -> tuple[dict[str, str], str]:
    ws = _workspace_of(_session(client))
    return _bearer(_create(client, ws, scopes=scopes).json()["token"]), ws


def test_应用拿到的是对外清单() -> None:
    client = fresh_client()
    token, _ = _app_token(client)
    names = {one["name"] for one in client.get("/api/agent/tools", headers=token).json()}
    assert names == {one.name for one in external_definitions() if not one.needs}, "没接参考库的人,参考库的工具对谁都不发"
    assert {"list_assets", "generate_image", "delete_assets"} <= names
    assert not names & {"ask_user", "host_read_file", "computer_act", "comfy_canvas_read", "remember", "use_skill"}
    # 登录态(界面、Mosael 自己的智能体)照旧拿全部。
    everything = {one["name"] for one in client.get("/api/agent/tools").json()}
    assert names < everything and "host_read_file" in everything


@pytest.mark.parametrize("name", ["host_trusted_dirs", "list_memories", "plugin__abc__run"])
def test_只给内部的工具直接调是403(name) -> None:
    client = fresh_client()
    token, _ = _app_token(client)
    res = client.post(f"/api/agent/tools/{name}", json={"arguments": {}}, headers=token)
    assert res.status_code == 403, res.text
    assert name in res.json()["detail"]


def test_对外的工具照常能调_列工作区只列被限定的那一个() -> None:
    client = fresh_client()
    other = client.post("/api/workspaces", json={"name": "另一个"}).json()["id"]
    token, ws = _app_token(client)
    res = client.post("/api/agent/tools/list_workspaces", json={"arguments": {}}, headers=token)
    assert res.status_code == 200, res.text
    assert [one["id"] for one in res.json()["result"]] == [ws]
    assert other in {one["id"] for one in client.get("/api/workspaces").json()}, "登录态照旧看得到全部"


def test_能力目录不对外() -> None:
    client = fresh_client()
    token, _ = _app_token(client)
    assert client.get("/api/agent/capabilities", headers=token).status_code == 403
    assert client.get("/api/agent/capabilities/list_assets", headers=token).status_code == 403


def test_没有直接调工具的作用域就什么都不给() -> None:
    grant = AppGrant(id="a", name="脚本", workspace_id="w", scopes=frozenset({"agent:run"}), approves=frozenset())
    with pytest.raises(PermissionDenied):
        ensure_exposed(grant, "list_assets")


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ({"kit": None, "awaits_answer": False, "authorized_by": ()}, "everyone"),
        ({"kit": "canvas", "awaits_answer": False, "authorized_by": ("gate:caller-scope",)}, "everyone"),
        ({"kit": None, "awaits_answer": True, "authorized_by": ()}, "in_app"),
        ({"kit": "comfyui", "awaits_answer": False, "authorized_by": ()}, "in_app"),
        ({"kit": None, "awaits_answer": False, "authorized_by": ("gate:opened-session",)}, "in_app"),
        ({"kit": None, "awaits_answer": False, "authorized_by": ("tool:browser_open",)}, "in_app"),
    ],
)
def test_没写audience时按已有声明推(declared, expected) -> None:
    assert derived_audience(**declared) == expected
