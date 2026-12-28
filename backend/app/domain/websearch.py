"""按用户选择检索网页。默认 DuckDuckGo，付费或插件提供方均须明确选择。"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from app.core import outbound_guard
from app.core.http_retry import RetryingClient
from app.core.i18n import fragment, tr
from app.domain import capabilities
from app.domain.plugins import tools as plugin_tools
from app.domain.plugins.errors import PluginDomainError
from app.domain.plugins.runtime import PluginRuntimeError
from app.domain.stock.service import web_key
from mosael_formats.plugin_manifest import WEB_SEARCH

_MAX_REDIRECTS = 5
_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"
_DDG = "https://html.duckduckgo.com/html/"
_BRAVE = "https://api.search.brave.com/res/v1/web/search"
_TAVILY = "https://api.tavily.com/search"


class WebSearchError(capabilities.CapabilityUnavailable):
    """搜索 / 抓取失败。"""


def _key_required(provider: str):
    def missing(db: Session, owner: str | None) -> tuple[str, ...]:
        return () if owner and web_key(db, owner, provider) else (tr("webErr_missingKey"),)

    return missing


CAPABILITY = capabilities.Capability(
    name=WEB_SEARCH,
    label_key="capability_webSearch",
    description_key="capability_webSearch_desc",
    error=WebSearchError,
    builtins=(
        capabilities.Builtin("builtin:duckduckgo", "webProvider_duckduckgo"),
        capabilities.Builtin("builtin:brave", "webProvider_brave", ready=_key_required("brave"), automatic=False),
        capabilities.Builtin("builtin:tavily", "webProvider_tavily", ready=_key_required("tavily"), automatic=False),
    ),
    auto_single=False,
)


def register_uses() -> None:
    capabilities.register_use(capabilities.Use(WEB_SEARCH, "agent", fragment("capUse_agentTool", tool="web_search")))


def _results(rows: Any, limit: int, snippet: str = "snippet") -> list[dict[str, str]]:
    if not isinstance(rows, list):
        raise WebSearchError("webErr_invalidResult")
    items: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        url, title, summary = row.get("url"), row.get("title"), row.get(snippet)
        if not isinstance(url, str) or not isinstance(title, str) or not title.strip():
            continue
        try:
            value = urlsplit(url)
            if value.scheme not in {"http", "https"} or not value.hostname or value.username or value.password:
                continue
        except ValueError:
            continue
        if url in seen or len(url) > 8192:
            continue
        seen.add(url)
        items.append({"title": title.strip()[:500], "url": url, "snippet": summary[:2000] if isinstance(summary, str) else ""})
        if len(items) >= limit:
            break
    return items


def _plugin_search(db: Session, instance_id: str, query: str, count: int) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []

    def collect(output: dict, _scratch: Any) -> dict:
        items.extend(_results(output.get("results"), count))
        return {"count": len(items)}

    try:
        plugin_tools.invoke_host(db, instance_id, WEB_SEARCH, {"query": query, "count": count}, collect=collect, record=True)
    except (PluginDomainError, PluginRuntimeError) as exc:
        raise WebSearchError("webErr_searchFailed", detail=type(exc).__name__) from exc
    return items


def search(db: Session, user_id: str, query: str, count: int = 5) -> list[dict[str, str]]:
    query = (query or "").strip()
    if not query:
        raise WebSearchError("webErr_emptyQuery")
    count = max(1, min(int(count), 10))
    # 已选择的连接失效后不能把原查询转交另一家。
    pinned = capabilities.default_id(db, user_id, CAPABILITY)
    provider = capabilities.pick(db, user_id, CAPABILITY, pinned)
    if not provider.builtin:
        return _plugin_search(db, provider.id, query, count)
    if provider.id == "builtin:duckduckgo":
        return _duckduckgo(query, count)
    vendor = provider.id.removeprefix(capabilities.BUILTIN_PREFIX)
    key = web_key(db, user_id, vendor)
    if not key:
        raise WebSearchError("webErr_missingKey")
    try:
        with RetryingClient(timeout=15, max_retries=0, follow_redirects=False) as client:
            if vendor == "brave":
                response = client.get(_BRAVE, params={"q": query, "count": count, "text_decorations": "false"},
                                      headers={"X-Subscription-Token": key, "Accept": "application/json"})
            elif vendor == "tavily":
                response = client.post(_TAVILY, json={"query": query, "max_results": count, "search_depth": "basic",
                                                      "include_raw_content": False, "include_answer": False},
                                       headers={"Authorization": f"Bearer {key}"})
            else:
                raise WebSearchError("webErr_invalidResult")
            response.raise_for_status()
            body = response.json()
    except httpx.HTTPError as exc:
        # 上游错误体、请求参数、重定向目标都可能携带用户输入或密钥。
        detail = str(exc.response.status_code) if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
        raise WebSearchError("webErr_searchFailed", detail=detail) from exc
    except ValueError as exc:
        raise WebSearchError("webErr_invalidResult") from exc
    if not isinstance(body, dict):
        raise WebSearchError("webErr_invalidResult")
    if vendor == "brave":
        web = body.get("web", {})
        if not isinstance(web, dict):
            raise WebSearchError("webErr_invalidResult")
        return _results(web.get("results", []), count, "description")
    return _results(body.get("results"), count, "content")


def _duckduckgo(query: str, count: int) -> list[dict[str, str]]:
    try:
        with RetryingClient(timeout=15, max_retries=0, headers={"User-Agent": _UA}, follow_redirects=True) as client:
            response = client.post(_DDG, data={"q": query})
            response.raise_for_status()
    except httpx.HTTPError as exc:
        raise WebSearchError("webErr_searchFailed", detail=str(exc)) from exc

    soup = BeautifulSoup(response.text, "html.parser")
    results: list[dict[str, str]] = []
    seen: set[str] = set()
    for node in soup.select(".result__body, .web-result"):
        if node.select_one(".badge--ad") or "result--ad" in (node.get("class") or []):
            continue  # skip sponsored results
        link = node.select_one("a.result__a")
        if link is None:
            continue
        url = link.get("href", "")
        title = link.get_text(" ", strip=True)
        if not url or not title or "duckduckgo.com/y.js" in url or "ad_domain" in url:
            continue
        if url in seen:
            continue
        seen.add(url)
        snippet = node.select_one(".result__snippet")
        results.append({"title": title, "url": url, "snippet": snippet.get_text(" ", strip=True) if snippet else ""})
        if len(results) >= count:
            break
    return results


#: 读一个网页最多收多少字节。交回去的只是前几千字,而此前整份先读进内存再截 —— 任何登录用户都能让后端去读一个
#: 几个 GB 的地址(SEC-4)。网页正文远小于这个数;超了就停,说清是太大了。
FETCH_MAX_BYTES = 8 * 1024 * 1024


def fetch(url: str, max_chars: int = 6000) -> dict[str, str]:
    """Fetch a page and return {title, text} — readable text, scripts/styles stripped.

    出口走 core/outbound_guard:只许公网(或部署允许名单里的内网地址),按解析出来的 IP 判、连的就是查过的那个 IP,
    重定向每一跳重新判 —— 此前这里自己判一遍名字、再让 httpx 自己解析一遍,DNS 第二次答 127.0.0.1 就进去了。
    """
    url = (url or "").strip()
    try:
        exchange = outbound_guard.send(
            "GET", url, headers={"User-Agent": _UA}, timeout=20, follow_redirects=True, max_redirects=_MAX_REDIRECTS,
            max_bytes=FETCH_MAX_BYTES,
        )
        response = exchange.response
        response.raise_for_status()
    except (outbound_guard.OutboundBlocked, outbound_guard.ResponseTooLarge) as exc:
        raise WebSearchError.relay(exc) from exc
    except httpx.TooManyRedirects as exc:
        raise WebSearchError("webErr_tooManyRedirects") from exc
    except httpx.HTTPError as exc:
        raise WebSearchError("webErr_fetchFailed", detail=str(exc)) from exc

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg"]):
        tag.decompose()
    title = soup.title.get_text(strip=True) if soup.title else url
    text = " ".join((soup.body or soup).get_text(" ", strip=True).split())
    return {"title": title, "url": exchange.url, "text": text[:max_chars]}
