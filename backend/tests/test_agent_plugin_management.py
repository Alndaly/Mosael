"""插件管理走所有者确认。密钥、授权和代码来源仍只在本机页面处理。"""
import json

import pytest

from tests.test_plugins import KEYED, install, packages
from tests.util import second_client


def _call(client, tool, **args):
    reply = client.post(f"/api/agent/tools/{tool}", json={"arguments": args})
    assert reply.status_code == 200 and "result" in reply.json(), reply.text
    return reply.json()["result"]


def _confirmed(client, **args):
    opened = _call(client, "manage_plugin_connection", **args)
    assert opened["status"] == "pending", opened
    settled = client.post(f"/api/confirmations/{opened['confirmation_id']}/approve").json()
    assert settled["status"] == "executed", settled
    return settled["result"]


def _setup():
    client = install(KEYED)
    ws = client.post("/api/workspaces", json={"name": "甲"}).json()["id"]
    return client, {"workspace_id": ws, "package_id": KEYED["id"]}


def test_manage_own_connection_does_not_grant_permissions_or_send_credentials():
    client, request = _setup()
    added = _confirmed(client, **request, operation="create", name="演示", config={"platform": "bilibili"})
    instance_id = added["instance_id"]
    client.patch(f"/api/plugins/instances/{instance_id}/credentials", json={"values": {"api_key": "private-value-123"}}).raise_for_status()
    listed = _call(client, "list_plugin_packages", package_id=KEYED["id"])
    assert "private-value" not in json.dumps(listed)
    package, = listed
    connection, = package["connections"]
    assert connection["id"] == instance_id
    assert connection["pending_permissions"] == ["network:demo"]
    assert connection["enabled"] is False
    request.update(instance_id=instance_id)
    _confirmed(client, **request, operation="update", enabled=True, config={"platform": "douyin"}, name="二号")
    changed, = packages(client)["dev.keyed"]["instances"]
    assert changed["name"] == "二号" and changed["enabled"]
    assert changed["config"]["platform"] == "douyin"
    _confirmed(client, **request, operation="update", enabled=False)
    _confirmed(client, **request, operation="delete")
    assert packages(client)["dev.keyed"]["instances"] == []


@pytest.mark.parametrize("args", [
    {"config": {"api_key": "not-allowed"}}, {"config": {"platform": "other"}},
    {"config": {"server_url": "https://other.example"}}, {"config": {"platform": "https://private"}},
])
def test_non_declarative_configuration_rejected(args):
    client, request = _setup()
    result = client.post("/api/agent/tools/manage_plugin_connection", json={
        "arguments": {**request, "operation": "create", **args},
    })
    assert "error" in result.json() or result.status_code == 422
    assert not packages(client)["dev.keyed"]["instances"]


def test_no_cross_user_connection_access():
    client, request = _setup()
    item = _confirmed(client, **request, operation="create")
    other = second_client("other")
    request["workspace_id"] = other.post("/api/workspaces", json={"name": "其他"}).json()["id"]
    result = _call(other, "list_plugin_packages", package_id=KEYED["id"])
    assert not result[0]["connections"]
    reply = other.post("/api/agent/tools/manage_plugin_connection", json={
        "arguments": {**request, "operation": "delete", "instance_id": item["instance_id"]},
    })
    assert "error" in reply.json()
    assert len(packages(client)["dev.keyed"]["instances"]) == 1


def test_open_page_only_accepts_package_ids():
    client, _ = _setup()
    assert _call(client, "open_plugin_settings", package_id="dev.mosael.manim") == {
        "plugin_settings": "dev.mosael.manim", "requires_user_action": True,
    }
    reply = client.post("/api/agent/tools/open_plugin_settings", json={
        "arguments": {"package_id": "https://example.com/untrusted.zip"},
    })
    assert "error" in reply.json()


def test_stale_delete_requires_fresh_review():
    client, request = _setup()
    request["instance_id"] = _confirmed(client, **request, operation="create", name="演示")["instance_id"]
    deletion = _call(client, "manage_plugin_connection", **request, operation="delete")
    _confirmed(client, **request, operation="update", name="保留")
    result = client.post(f"/api/confirmations/{deletion['confirmation_id']}/approve")
    assert result.json().get("status") != "executed"
    assert packages(client)["dev.keyed"]["instances"][0]["name"] == "保留"


def test_marketplace_list_omits_install_sources(monkeypatch):
    client, _ = _setup()
    entry = {
        "id": "dev.market", "version": "1.0", "name": "Demo", "provides": [], "permissions": [],
        "source": "https://private.example/install.zip",
    }
    monkeypatch.setattr("app.domain.plugin_page.market_page", lambda db: {"index_error": "", "plugins": [entry]})
    result, = _call(client, "list_plugin_packages", package_id=entry["id"], include_market=True)
    assert not result["installed"] and "source" not in result
