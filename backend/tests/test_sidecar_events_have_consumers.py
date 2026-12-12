"""sidecar 发得出的每一种事件,后端都要有一个分支接它。

## 为什么这条看不出来

两侧是两种语言、两个运行时:`agent-sidecar/src/protocol.ts` 的 `Event` 联合是 TypeScript,
接它的是 `ai/sidecar/pi_client.py` / `domain/agent/login.py` 里的 `elif` 链。**没有任何一处同时看得见这两边。**
sidecar 多发一种事件,后端那条 `elif` 链默默落到末尾什么也不做;两侧都不报错,行为只是少了一块。

本仓库真实发生过:sidecar 专门为「那一轮在用户打字和这一帧到达之间结束了」发一条
`queued{pending:false}`,注释写着"说出来是为了让后端把它当成普通的下一轮发过去而不是丢掉"
—— 而 `_run_pi` 的事件循环里**没有 `queued` 分支**。后端把「字节写出去了」当成「对面接住了」,
摘掉那条消息的队列标,于是它既没进正在跑的那一轮,也不会再被排队执行。用户丢的是自己刚打的
一句话,而界面显示成功。

这和 `test_executor_outputs_are_declared.py` 是同一类检查(一侧产出的东西,另一侧要有落点),
只是换到了进程边界上。

## 第二层:按字段,不按名字

名字对齐之后负载仍会漂 —— `aborted` 曾经只回一个 turnId、`error` 少了 `compaction`,而这两种
帧的名字一直都对。所以这里再加一层:契约 `frames` 里每一帧的每个字段,都必须被后端的消费方
**读过**。判据是 AST 里的 `event.get("字段")` / `event["字段"]` —— 只认挂在**事件字典本身**上的
读取,不认「文件里出现过这个名字」:`turnId` 在 pi_client 里出现过一次(`frame["turnId"]` 构造
发给 sidecar 的请求帧),名字碰撞正是第 7 / 8 条免检的通道。

读事件的除了事件循环本身(pi_client),还有转发之后真正拆开它们的登录流程(login)与工具事件
(stream) —— 三个文件合起来才是「后端读了这一帧的哪些字段」。

**嵌套对象也一样**(契约的 `nested_frames`):`compaction` / `context` / `archive` / 登录目录
这些对象里的子字段,要在拆开它们的地方按字段读过;没被读的写进该表的 `not_read` 并说理由。
子字段的读法必须**不是**挂在 `event` 上 —— 子字段永远不会从事件字典本身读出来,`event.get("name")`
是顶层的工具名,不是目录里那个 `name`。
"""

from __future__ import annotations

# 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
RATCHET = True

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
CONTRACT = REPO / "contracts" / "sidecar-protocol.json"
#: 接事件的那几处。新增一处读 sidecar 事件的地方,要加进来。
CONSUMERS = (
    REPO / "backend" / "app" / "ai" / "sidecar" / "pi_client.py",
    REPO / "backend" / "app" / "domain" / "agent" / "login.py",
)

#: 后端不接、且有理由不接的。每一条都要写清楚为什么。
NOT_CONSUMED: dict[str, str] = {
    # 握手帧:sidecar 起来时发一次,后端按「进程起来了」处理,不进事件循环。
    "ready": "启动握手,不在回合的事件循环里",
}

#: 真正**读**事件字段的那几处:事件循环、登录流程、工具事件转时间线。
EVENT_READERS = (
    REPO / "backend" / "app" / "ai" / "sidecar" / "pi_client.py",
    REPO / "backend" / "app" / "domain" / "agent" / "login.py",
    REPO / "backend" / "app" / "domain" / "agent" / "stream.py",
)

#: 拆开事件里那些**嵌套对象**的地方。登录目录不在读流的那两个文件里拆:login 只把整份目录存进
#: 会话,`provider_oauth` / `models.catalog` 才是把 `{id, contextWindow, maxTokens, cost}` 拆开的人。
NESTED_EVENT_READERS = EVENT_READERS + (
    REPO / "backend" / "app" / "api" / "routes" / "settings" / "provider_oauth.py",
    REPO / "backend" / "app" / "domain" / "providers" / "models.py",
)


def _contract() -> dict:
    import json

    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def _event_types() -> set[str]:
    """共享契约里的每一种事件。**契约是唯一清单**,TS 侧由 protocol-contract 测试比对。"""
    return set(_contract()["events"])


def _event_frames() -> dict[str, dict]:
    return {
        name: frame for name, frame in _contract()["frames"].items() if frame["direction"] == "event"
    }


def _read_fields(sources: dict[Path, str] | None = None) -> set[str]:
    """消费方从**事件字典本身**读过的字段名(`event.get("x")` / `event["x"]`)。

    只认这两种写法,是有意的:名字在别处出现过不算读过(见模块说明里的 `turnId` / `vendor`)。
    """
    if sources is None:
        sources = {path: path.read_text(encoding="utf-8") for path in EVENT_READERS}
    found: set[str] = set()
    for path, text in sources.items():
        for node in ast.walk(ast.parse(text, filename=str(path))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "event"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                found.add(node.args[0].value)
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.value, ast.Name)
                and node.value.id == "event"
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
            ):
                found.add(node.slice.value)
    return found


def _nested_event_frames() -> dict[str, dict]:
    """事件帧里那些对象字段的小表(`<帧名>.<字段名>`)。方向跟着父帧走。"""
    contract = _contract()
    frames = contract["frames"]
    return {
        path: entry
        for path, entry in contract.get("nested_frames", {}).items()
        if frames[path.split(".", 1)[0]]["direction"] == "event"
    }


def _read_nested_fields(sources: dict[Path, str] | None = None) -> set[str]:
    """子对象的字段名被读过吗 —— 只认**不是**从 `event` 上读的那些读取。

    子字段不可能长在事件字典这一层:`event.get("name")` 读的是顶层的工具名,不是登录目录里的
    `name`。所以这里把接收者是 `event` 的读取排除掉,剩下的 `item.get("…")` / `x["…"]` 才算。
    """
    if sources is None:
        sources = {path: path.read_text(encoding="utf-8") for path in NESTED_EVENT_READERS}
    found: set[str] = set()
    for path, text in sources.items():
        for node in ast.walk(ast.parse(text, filename=str(path))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                receiver = node.func.value
                if isinstance(receiver, ast.Name) and receiver.id == "event":
                    continue
                found.add(node.args[0].value)
            elif (
                isinstance(node, ast.Subscript)
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)
            ):
                receiver = node.value
                if isinstance(receiver, ast.Name) and receiver.id == "event":
                    continue
                found.add(node.slice.value)
    return found


def _consumed_types(sources: dict[Path, str] | None = None) -> set[str]:
    """消费方**拿来做分支判断**的那些字面量。

    **只认比较,不认"文件里出现过"。** 第一版在整个文件里搜 `"queued"`,而这两个文件里
    到处都是它 —— 注释、docstring、`live.ack("queued", …)` 这个处理器本身。于是我把分支删掉
    验证它会不会红,它**不红** —— 又一条判据对、扫描面太宽的棘轮,而这正是这轮审计里
    被点名最多的那一类。AST 只取 `Compare` 节点里的字符串,注释和调用参数天然进不来。
    """
    if sources is None:
        sources = {path: path.read_text(encoding="utf-8") for path in CONSUMERS}
    found: set[str] = set()
    for path, text in sources.items():
        for node in ast.walk(ast.parse(text, filename=str(path))):
            if not isinstance(node, ast.Compare):
                continue
            for operand in [node.left, *node.comparators]:
                items = operand.elts if isinstance(operand, (ast.Tuple, ast.List, ast.Set)) else [operand]
                for item in items:
                    if isinstance(item, ast.Constant) and isinstance(item.value, str):
                        found.add(item.value)
    return found


def test_每一种事件都有人接() -> None:
    types = _event_types()
    assert len(types) > 10, f"只解析出 {len(types)} 种事件 —— Event 联合的形状变了,先修这条测试"

    consumed = _consumed_types()
    orphans = [name for name in sorted(types) if name not in NOT_CONSUMED and name not in consumed]
    assert not orphans, (
        "这些事件 sidecar 发得出来,而后端没有任何分支接它 —— 落进 elif 链的末尾,什么也不做,"
        "两侧都不报错:\n  " + "\n  ".join(orphans)
    )


def test_豁免清单只减不增() -> None:
    """不接也要一直说得出理由。清单变长时,先问问是不是又漏了一种。"""
    assert len(NOT_CONSUMED) <= 1
    for name, reason in NOT_CONSUMED.items():
        assert reason.strip(), f"{name} 的豁免没写理由"
        assert name in _event_types(), f"{name} 已经不是一种事件了,从豁免清单里删掉"


def test_事件帧的每个字段都被后端读过() -> None:
    frames = _event_frames()
    assert len(frames) > 15, f"只解析出 {len(frames)} 种事件帧 —— 契约的 frames 少了"

    read = _read_fields()
    unread = [
        f"{name}.{field}"
        for name, frame in sorted(frames.items())
        for field in frame["fields"]
        if field not in (frame.get("not_read") or {}) and field not in read
    ]
    assert not unread, (
        "这些字段 sidecar 发得出来,而后端没有任何一处读它 —— 帧照常送到,信息却没人接:\n  "
        + "\n  ".join(unread)
    )


def test_事件方向的豁免只收真的没被读的() -> None:
    """`not_read` 是**有理由的没读**,不是许愿池:列进去的字段必须真的没被读,理由也得写清。"""
    frames = _event_frames()
    read = _read_fields()
    for name, frame in sorted(frames.items()):
        for field, reason in (frame.get("not_read") or {}).items():
            assert field in frame["fields"], f"{name}.not_read 里的 {field} 不是这一帧的字段"
            assert reason.strip(), f"{name}.{field} 的 not_read 没写理由"
            assert field not in read, f"{name}.{field} 已经在被读了,从 not_read 里删掉"


def test_事件帧的嵌套子字段都被后端读过() -> None:
    nested = _nested_event_frames()
    assert len(nested) >= 10, f"只解析出 {len(nested)} 张事件嵌套表 —— 契约的 nested_frames 少了"

    read = _read_nested_fields()
    unread = [
        f"{path}.{field}"
        for path, entry in sorted(nested.items())
        if not (entry.get("open") or entry.get("external"))
        for field in entry["fields"]
        if field not in (entry.get("not_read") or {}) and field not in read
    ]
    assert not unread, (
        "这些子字段 sidecar 发得出来,而后端没有任何地方按字段读过它 —— 帧照常送到,信息却没人接:\n  "
        + "\n  ".join(unread)
    )


def test_事件方向的嵌套豁免只收真的没被读的() -> None:
    """`not_read` 里的子字段必须真的没有非 `event` 读取:哪天有人开始读它,这条豁免就该删掉。"""
    nested = _nested_event_frames()
    read = _read_nested_fields()
    for path, entry in sorted(nested.items()):
        for field, reason in (entry.get("not_read") or {}).items():
            assert field in entry["fields"], f"{path}.not_read 里的 {field} 不是它的子字段"
            assert reason.strip(), f"{path}.{field} 的 not_read 没写理由"
            assert field not in read, f"{path}.{field} 已经被读了,从 not_read 里删掉"


def test_turn_cut_short_codes_match_the_contract() -> None:
    """error 事件的 `code`(这一轮没说完的原因)后端认的那一组,就是契约里的 error_codes —— sidecar 多一种,后端会把它
    当成「供应商配置写错」去提示人;TS 那侧由 protocol-contract 测试比对。"""
    import json

    from app.ai.sidecar.pi_client import TURN_CUT_SHORT

    assert set(TURN_CUT_SHORT) == set(json.loads(CONTRACT.read_text(encoding="utf-8"))["error_codes"])
