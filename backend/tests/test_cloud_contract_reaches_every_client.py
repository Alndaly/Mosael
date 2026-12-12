"""Cloud 的接口描述是三个客户端共用的契约:iOS 直连它,桌面后端反代它。

这里不再抄一份端点表 —— **事实源是 `cloud/openapi.json`**(由 `cloud/scripts/export_openapi.py` 从
Cloud 的路由表生成),测试拿它去对两端真正发请求的地方:

- 桌面端:扫 `backend/app` 里调用 `cloud_binding.request_json` / `_send` / `_session_relay` /
  `_public_read` / `cloud_websocket_url` 的地方,路径必须是常量;
- iOS:扫 `CloudAccount.send` / `post` / `api` / `websocket` 的调用点。

Cloud 改了路径或方法、客户端没跟上,这里先红,而不是等真机上收到 404。响应形状不在这里对:
桌面端是整包转述,iOS 那几处 decode 依赖 Cloud 把响应写成 schema —— 那要先把 Cloud 的回包类型化。
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLOUD_SPEC = REPO / "cloud" / "openapi.json"
CLOUD_API = REPO / "cloud" / "src" / "cloud" / "api"
BACKEND = REPO / "backend" / "app"
CLOUD_ROUTES = BACKEND / "api" / "routes" / "cloud.py"
CLOUD_BINDING = BACKEND / "domain" / "cloud_binding.py"
IOS = REPO / "ios" / "Packages" / "MosaelKit" / "Sources"

#: 桌面端往 Cloud 发请求的缝:函数名 → (路径参数下标, 方法参数下标)。方法为 None 的写死成第三项。
_DESKTOP_SEAMS = {
    "_send": (1, 0),
    "_session_relay": (1, 0),
    "request_json": (1, 0),
    "_public_read": (2, None, "GET"),
    "post_json": (0, None, "POST"),
    "get_json": (0, None, "GET"),
}

#: 名字太普通,只在定义它们的模块里认:`_send` 在别处是另一件事(例如 agent 登录的 WebSocket)。
_SEAM_HOME = {
    "_send": CLOUD_ROUTES,
    "_session_relay": CLOUD_ROUTES,
    "_public_read": CLOUD_ROUTES,
    "request_json": CLOUD_BINDING,
    "post_json": CLOUD_BINDING,
    "get_json": CLOUD_BINDING,
}

#: 这些函数自己就是转手层:它们把收到的 path / method 原样交给下一条缝,
#: 所以函数体里出现非常量路径是正常的 —— 真正要检查的是它们的调用方。
_FORWARDERS = frozenset(_DESKTOP_SEAMS) | {"_request_json"}

#: iOS 里能发 Cloud 请求的四种写法。正则只认 CloudAccount 那几个入口,别的字符串不猜。
_IOS_CALLS = (
    (re.compile(r'CloudAccount\.send\(\s*"([A-Z]+)".{0,300}?"(/[^"]*)"', re.S), "method"),
    (re.compile(r'\bpost\(session, cloud, "(/[^"]*)"'), "POST"),
    (re.compile(r'\bapi\(cloud, "(/[^"]*)"'), "GET"),
    (re.compile(r'\bwebsocket\([^)]*?"(/[^"]*)"'), "GET"),
    # 登录那几条在 `Credential.request(for:)` 里是 (路径, 载荷) 元组,由调用方再 POST 出去。
    (re.compile(r'\("(/login[^"]*)",\s*\['), "POST"),
)


def _seam(node: ast.Call, source: Path) -> str | None:
    """这次调用是不是往 Cloud 发请求的那条缝;名字普通的不在别的模块里认。"""
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr if func.attr in {"request_json", "post_json", "get_json"} else None
    if not isinstance(func, ast.Name):
        return None
    return func.id if _SEAM_HOME.get(func.id) == source else None


def _callee(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _shape(path: str) -> str:
    """路径形状:参数名两边不必一致(iOS 写 `hostID`,Cloud 写 `host_id`),位置对上就行。"""
    path = re.sub(r"\\\([^)]*\)", "{}", path)  # Swift 插值 \(hostID)
    return re.sub(r"\{[^}]*\}", "{}", path)


def _literal_path(node: ast.expr) -> str | None:
    """常量路径;f-string 的参数位换成 `{}`;`_with_query("…")` 只取里面那条路径。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for piece in node.values:
            if isinstance(piece, ast.Constant) and isinstance(piece.value, str):
                parts.append(piece.value)
            elif isinstance(piece, ast.FormattedValue):
                parts.append("{}")
            else:
                return None
        return "".join(parts)
    if isinstance(node, ast.Call) and _callee(node) == "_with_query" and node.args:
        return _literal_path(node.args[0])
    return None


def _cloud_contract() -> tuple[set[tuple[str, str]], set[str], str]:
    """(方法 + 形状)集合、WebSocket 形状集合、路径前缀。"""
    spec = json.loads(CLOUD_SPEC.read_text(encoding="utf-8"))
    paths = spec["paths"]
    prefix = _common_prefix(paths)
    operations = {
        (method.upper(), _shape(path[len(prefix):] or "/"))
        for path, methods in paths.items()
        for method in methods
        if method != "parameters"
    }
    return operations, _cloud_websockets(), prefix


def _common_prefix(paths: list[str]) -> str:
    """所有路由共同的路径前缀(`/api/cloud/v1`),不写死 —— 改前缀时这里跟着变。"""
    segments = [path.split("/") for path in paths]
    common: list[str] = []
    for parts in zip(*segments):
        if len(set(parts)) != 1:
            break
        common.append(parts[0])
    return "/".join(common)


def _cloud_websockets() -> set[str]:
    """WebSocket 路由不在 OpenAPI 里,只能从 Cloud 的路由声明读。"""
    found: set[str] = set()
    for source in CLOUD_API.glob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        prefixes = {
            keyword.value.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and _callee(node) == "APIRouter"
            for keyword in node.keywords
            if keyword.arg == "prefix" and isinstance(keyword.value, ast.Constant)
        }
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and _callee(node) == "websocket"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                for prefix in prefixes or {""}:
                    found.add(_shape(prefix + node.args[0].value))
    return found


def _desktop_calls() -> set[tuple[str, str]]:
    calls: set[tuple[str, str]] = set()
    for source in BACKEND.rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        owners: dict[ast.AST, str] = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for child in ast.walk(node):
                    owners.setdefault(child, node.name)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _callee(node) == "cloud_websocket_url":
                path = _literal_path(node.args[0]) if node.args else None
                assert path is not None, f"{source}: cloud_websocket_url 的路径必须是常量"
                calls.add(("GET", _shape(path)))
                continue
            name = _seam(node, source)
            if name is None:
                continue
            path_index, method_index, *fixed = _DESKTOP_SEAMS[name]
            path = _literal_path(node.args[path_index]) if len(node.args) > path_index else None
            if path is None:
                assert owners.get(node) in _FORWARDERS, (
                    f"{source}:{node.lineno}: {name} 的路径不是常量,契约检查看不到它"
                )
                continue
            if fixed:
                method = fixed[0]
            elif method_index is not None and len(node.args) > method_index:
                method_node = node.args[method_index]
                assert isinstance(method_node, ast.Constant) and isinstance(method_node.value, str), (
                    f"{source}:{node.lineno}: {name} 的方法不是常量"
                )
                method = method_node.value.upper()
            else:
                continue
            calls.add((method, _shape(path)))
    return calls


def _ios_calls() -> set[tuple[str, str]]:
    calls: set[tuple[str, str]] = set()
    for source in IOS.rglob("*.swift"):
        text = source.read_text(encoding="utf-8")
        for pattern, how in _IOS_CALLS:
            for match in pattern.finditer(text):
                if how == "method":
                    calls.add((match.group(1), _shape(match.group(2))))
                else:
                    calls.add((how, _shape(match.group(1))))
    return calls


def _missing(calls: set[tuple[str, str]], operations: set[tuple[str, str]], websockets: set[str]) -> set[tuple[str, str]]:
    return {
        (method, path)
        for method, path in calls
        if path not in websockets and (method, path) not in operations
    }


def test_桌面端反代的_Cloud_端点都在契约里() -> None:
    operations, websockets, _ = _cloud_contract()
    calls = _desktop_calls()
    assert len(calls) >= 30, f"只认出 {len(calls)} 条桌面端调用 —— 提取规则失效了?"
    assert not _missing(calls, operations, websockets), (
        "这些端点 Cloud 那边没有了(或换了方法):"
        f"\n{sorted(_missing(calls, operations, websockets))}"
    )


def test_iOS_直连的_Cloud_端点都在契约里() -> None:
    operations, websockets, _ = _cloud_contract()
    calls = _ios_calls()
    assert len(calls) >= 12, f"只认出 {len(calls)} 条 iOS 调用 —— 提取规则失效了?"
    assert not _missing(calls, operations, websockets), (
        "这些端点 Cloud 那边没有了(或换了方法):"
        f"\n{sorted(_missing(calls, operations, websockets))}"
    )


def test_设备名上限跟着_Cloud_走() -> None:
    from app.domain import cloud_binding

    spec = json.loads(CLOUD_SPEC.read_text(encoding="utf-8"))
    assert cloud_binding.DEVICE_NAME_MAX == spec["x-mosael"]["device_name_max"]


def test_云地址的后缀就是契约的前缀(monkeypatch) -> None:
    """`cloud_binding.configuration_problem` 把 `/api/cloud/v1` 写死成"地址该有的后缀";
    那是 Cloud 路径前缀的另一份手抄,这里让两边对一次。"""
    from app.core.config import OFFICIAL_CLOUD_URL, settings
    from app.domain import cloud_binding

    _, _, prefix = _cloud_contract()
    assert OFFICIAL_CLOUD_URL.endswith(prefix), f"{OFFICIAL_CLOUD_URL} 不含 Cloud 的路径前缀 {prefix}"
    monkeypatch.setattr(settings, "cloud_url", f"https://example.com{prefix}")
    assert cloud_binding.configuration_problem() == ""
