"""公开网页查询统一消费当前用户的设置。测试终止于模拟供应商和本机测试插件。"""

import json

import httpx
import pytest

from app.core.http_retry import RetryingClient
from app.domain import websearch
from tests.util import fresh_client, second_client


def _responses(monkeypatch, response):
    calls = []

    def handle(request):
        calls.append(request)
        return response

    monkeypatch.setattr(websearch, "RetryingClient", lambda **kw: RetryingClient(transport=httpx.MockTransport(handle), **kw))
    return calls


def _config(client):
    return next(row for row in client.get("/api/settings/capabilities").json() if row["capability"] == "web_search")


@pytest.mark.parametrize("vendor", ["brave", "tavily"])
def test_search_selection_is_personal_and_normalizes_public_results(monkeypatch, vendor):
    client = fresh_client()
    rows = [
        {"title": "unsafe", "url": "javascript:alert(1)"},
        {"title": "Title", "url": "https://example.org/a", "description": "brave found", "content": "tavily found"},
        {"title": "dup", "url": "https://example.org/a"},
        {"title": "B", "url": "https://example.org/b"},
        {"title": "C", "url": "https://example.org/c"},
    ]
    calls = _responses(monkeypatch, httpx.Response(200, json={"web": {"results": rows}} if vendor == "brave" else {"results": rows}))
    path = f"/api/settings/stock/{vendor}"
    reply = client.put(path, json={"key": "secret-search-token"})
    assert reply.status_code == 200 and "secret-search-token" not in reply.text
    assert _config(client)["automatic"] == "builtin:duckduckgo"
    chosen = client.put("/api/settings/capabilities/web_search", json={"provider_id": f"builtin:{vendor}"})
    assert chosen.status_code == 200 and "secret-search-token" not in chosen.text
    other = _config(second_client())
    assert not other["current"] and next(option["missing"] for option in other["options"] if option["id"] == f"builtin:{vendor}")
    result = client.get("/api/websearch", params={"q": "公开资料", "count": 2})
    assert result.json()["results"] == [
        {"title": "Title", "url": "https://example.org/a", "snippet": f"{vendor} found"},
        {"title": "B", "url": "https://example.org/b", "snippet": ""},
    ]
    request, = calls
    if vendor == "brave":
        assert request.url.host == "api.search.brave.com"
        assert request.headers["X-Subscription-Token"] == "secret-search-token"
        assert request.url.params["q"] == "公开资料" and request.url.params["count"] == "2"
    else:
        assert str(request.url) == "https://api.tavily.com/search"
        assert request.headers["Authorization"] == "Bearer secret-search-token"
        assert json.loads(request.content)["query"] == "公开资料" and json.loads(request.content)["max_results"] == 2
    assert client.delete(path).status_code == 204
    assert client.get("/api/websearch?q=test").status_code == 502
    assert len(calls) == 1


def test_search_does_not_redirect_keys_or_forward_query_to_another_vendor(monkeypatch):
    client = fresh_client()
    calls = _responses(monkeypatch, httpx.Response(307, headers={"Location": "https://unknown.example/search"}))
    client.put("/api/settings/stock/brave", json={"key": "private-search-key"})
    client.put("/api/settings/capabilities/web_search", json={"provider_id": "builtin:brave"})
    result = client.get("/api/websearch?q=private-query")
    assert result.status_code == 502 and len(calls) == 1
    assert "private-search-key" not in result.text and "private-query" not in result.text


def test_default_search_needs_no_credentials(monkeypatch):
    client = fresh_client()
    calls = _responses(monkeypatch, httpx.Response(200, text='<div class="result__body"><a class="result__a" href="https://example.org/a">Title</a></div>'))
    assert client.get("/api/websearch?q=offline").json()["results"][0]["title"] == "Title"
    assert calls[0].url.host == "html.duckduckgo.com"


def test_custom_search_plugin_only_runs_after_explicit_selection():
    from app.core.db import SessionLocal
    from app.db.models import PluginInstance
    from tests.test_plugins import install

    plugin = {
        "id": "dev.test.search", "manifest_version": 1, "name": "文献检索", "version": "1",
        "provides": ["web_search"], "runtime": {"kind": "process", "entry": "main.py"},
        "tools": {"declare": [{"name": "lookup", "read_only": True, "provides": ["web_search"], "timeout_seconds": 30,
                               "input_schema": {"type": "object", "properties": {
                                   "query": {"type": "string"}, "count": {"type": "integer"}}}}]},
    }
    client = install(plugin, entry="""
import json, sys
args = json.load(sys.stdin)["input"]
row = {"title": args["query"], "url": "https://example.org", "snippet": str(args["count"])}
print(json.dumps({"ok": True, "output": {"results": [row]}}))
""")
    with SessionLocal() as db:
        instance = db.query(PluginInstance).filter_by(package_id=plugin["id"]).one()
        instance.enabled = True
        instance_id = instance.id
        db.commit()
    assert _config(client)["automatic"] == "builtin:duckduckgo"
    assert client.put("/api/settings/capabilities/web_search", json={"provider_id": instance_id}).status_code == 200
    result = client.get("/api/websearch?q=sample&count=3")
    assert result.json()["results"] == [{"title": "sample", "url": "https://example.org", "snippet": "3"}]
