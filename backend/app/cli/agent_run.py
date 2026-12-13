"""`mosael agent run "<任务>"`:把一件事交给 Mosael 的智能体,在终端里看它做(ADR 0125 决定 5)。

和在 Mosael 里开一段对话是同一件事 —— 对话建在应用的工作区里(AI Studio 里看得见),这一轮用 Mosael 自己的全部工具,
权限模式、确认卡、自动放行都照 Mosael 的规矩。终端这边只做三件事:

1. **跟着看**:事件流(`/stream`)是这一轮到此刻的全量快照,这里只把新增的正文和工具的进展打出来;`--json` 一行一个事件;
2. **遇卡**:和 MCP 那条同一套判断(ADR 0125 决定 3)—— 应用能代批这一档、工具不是「每次都问」、终端有人,就在终端里问;
   否则打一句「去 Mosael 里确认」,接着等。后端在批的那一刻照样过全部的闸,这里的判断只决定**问不问**;
3. **说结局**:退出码就是结局(见 `Outcome`),脚本据此分支。

Ctrl-C 停下这一轮(和界面上的停止键同一个接口),结局是「被停」。
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, TextIO

from app.cli.connection import CliError, Connection, RefusedError
from app.core.i18n import tr

#: 对话标题里取任务的前多少个字(和 MCP 的 `mosael_agent` 一致)。
TITLE_TASK_CHARS = 40
#: 隔多久看一眼有没有新开的卡。
CARD_POLL_SECONDS = 1.0
#: 事件流断了 / 这一轮之后又排着一轮时,隔多久再接上。
RECONNECT_SECONDS = 0.5


class Outcome(IntEnum):
    """结局 = 退出码。2 留给用法错误(argparse 与「钥匙不对」)。"""

    DONE = 0
    FAILED = 1
    STOPPED = 3
    #: 有卡没人拍板:这一轮结束时它还在等、或已随这一轮作废。人拒绝的不算 —— 那是一个决定。
    CARDS_LEFT = 4


def register(sub: argparse._SubParsersAction) -> None:
    agent = sub.add_parser("agent", help="把事交给 Mosael 的智能体 / hand tasks to Mosael's agent")
    actions = agent.add_subparsers(dest="agent_command", required=True)
    run = actions.add_parser(
        "run",
        help="发一件事,看它做完 / run one task and watch it",
        description=(
            "把一件事交给 Mosael 的智能体,在终端里看它做。钥匙从环境变量 MOSAEL_TOKEN 取(设置 → 外部应用,要勾「交给智能体办事」)。"
            " 退出码:0 做完、1 失败、2 用法或钥匙不对、3 被停、4 有确认卡没人批。"
        ),
    )
    run.add_argument("task", help="要它做的事 / what to do")
    run.add_argument("--session", metavar="ID", help="接着这段对话说(不给就开一段新的) / continue this conversation")
    run.add_argument("--json", action="store_true", help="一行一个 JSON 事件(给脚本读) / one JSON event per line")
    run.add_argument("--no-input", action="store_true", help="遇卡不在终端里问,只提示去 Mosael 里确认 / never prompt")
    run.add_argument("--url", help="后端地址(缺省 MOSAEL_BACKEND_URL 或本机 8800) / backend address")
    run.set_defaults(handler=_run)


def _run(args: argparse.Namespace) -> int:
    connection = Connection.from_env(args.url)
    out = Printer(sys.stdout, as_json=args.json)
    interactive = not args.no_input and sys.stdin.isatty()
    return int(AgentRun(connection, out, interactive=interactive).run(args.task, session_id=args.session))


# ---------- 输出 ----------


class Printer:
    """人看的和脚本读的两种输出,同一组事件。两个线程(事件流、看卡)都往这里写,一把锁串起来 —— 问人的时候正文先停一停。"""

    def __init__(self, stream: TextIO, *, as_json: bool) -> None:
        self.stream = stream
        self.as_json = as_json
        self.lock = threading.RLock()
        self._mid_line = False

    def event(self, kind: str, text: str = "", **data: Any) -> None:
        with self.lock:
            if self.as_json:
                self.stream.write(json.dumps({"event": kind, **data}, ensure_ascii=False) + "\n")
            elif kind == "text":
                self.stream.write(text)
                self._mid_line = not text.endswith("\n")
            elif text:
                self._line(text)
            self.stream.flush()

    def ask(self, question: str) -> bool:
        """在终端里问一句是 / 否。JSON 模式下也问在 stderr 上 —— stdout 只留给事件。"""
        with self.lock:
            target = sys.stderr if self.as_json else self.stream
            if self._mid_line:
                target.write("\n")
                self._mid_line = False
            target.write(question + " ")
            target.flush()
            try:
                answer = sys.stdin.readline().strip().lower()
            except (OSError, ValueError):
                return False
            return answer in ("y", "yes", "是", "好")

    def _line(self, text: str) -> None:
        if self._mid_line:
            self.stream.write("\n")
            self._mid_line = False
        self.stream.write(text + "\n")


# ---------- 一次运行 ----------


@dataclass
class _Seen:
    """事件流上已经打过的东西:正文打到哪(按段)、每个工具最后报过的状态。"""

    segment: int = -1
    printed: int = 0
    tools: dict[str, str] = field(default_factory=dict)


class AgentRun:
    def __init__(self, connection: Connection, out: Printer, *, interactive: bool) -> None:
        self.connection = connection
        self.out = out
        self.interactive = interactive
        self.me: dict[str, Any] = {}
        self.session_id = ""
        #: 这一轮里见过的卡(id → 卡),结局看它们最后落在哪。
        self.cards: dict[str, dict[str, Any]] = {}
        self._finished = threading.Event()

    def run(self, task: str, *, session_id: str | None = None) -> Outcome:
        self.me = self.connection.get("/api/agent-apps/current")
        if "agent:run" not in self.me["scopes"]:
            raise CliError(tr("cliErr_noAgentScope"), exit_code=2)
        self.session_id = session_id or self._open_session(task)
        self.out.event("session", tr("cliAgent_session", id=self.session_id), session_id=self.session_id)
        asked = self.connection.post(f"/api/agent/sessions/{self.session_id}/messages", {"content": task})
        watcher = threading.Thread(target=self._watch_cards, name="mosael-cli-cards", daemon=True)
        watcher.start()
        try:
            self._follow()
        except KeyboardInterrupt:
            self.out.event("stopping", tr("cliAgent_stopping"))
            self.connection.post(f"/api/agent/sessions/{self.session_id}/stop")
            self._wait_idle()
        finally:
            self._finished.set()
            watcher.join(timeout=CARD_POLL_SECONDS * 3)
        return self._conclude(since=asked["created_at"])

    def _open_session(self, task: str) -> str:
        session = self.connection.post(
            "/api/agent/sessions",
            {
                "workspace_id": self.me["workspace_id"],
                "home": {"kind": "studio", "id": ""},
                "title": tr("cliAgent_title", app=self.me["name"], task=task[:TITLE_TASK_CHARS]),
            },
        )
        return str(session["id"])

    # ----- 跟着看 -----

    def _follow(self) -> None:
        """接事件流直到这一轮做完。流只属于一轮:这一轮之后排着的那一轮(这条消息排了队)要重新接上。"""
        seen = _Seen()
        while True:
            with self.connection.stream(f"/api/agent/sessions/{self.session_id}/stream") as lines:
                for line in lines:
                    if line.startswith("data: "):
                        self._show(json.loads(line[len("data: "):]), seen)
            if not self._running():
                return
            time.sleep(RECONNECT_SECONDS)
            seen = _Seen(tools=seen.tools)

    def _show(self, frame: dict[str, Any], seen: _Seen) -> None:
        segment = int(frame.get("segment") or 0)
        text = str(frame.get("text") or "")
        if segment != seen.segment:
            seen.segment, seen.printed = segment, 0
        if len(text) > seen.printed:
            self.out.event("text", text[seen.printed:], delta=text[seen.printed:])
            seen.printed = len(text)
        for item in frame.get("timeline") or []:
            tool = item.get("tool") if item.get("type") == "tool" else None
            if not isinstance(tool, dict):
                continue
            tool_id, status = str(tool.get("id") or ""), str(tool.get("status") or "")
            if seen.tools.get(tool_id) == status:
                continue
            seen.tools[tool_id] = status
            name = str(tool.get("name") or "")
            mark = {"running": "▸", "done": "✓", "error": "✗"}.get(status, "·")
            self.out.event("tool", f"  {mark} {name}", id=tool_id, name=name, status=status)

    def _running(self) -> bool:
        return self.connection.get(f"/api/agent/sessions/{self.session_id}").get("status") == "running"

    def _wait_idle(self, timeout: float = 30.0) -> None:
        deadline = time.monotonic() + timeout
        while self._running() and time.monotonic() < deadline:
            time.sleep(RECONNECT_SECONDS)

    # ----- 遇卡 -----

    def _watch_cards(self) -> None:
        while not self._finished.is_set():
            try:
                pending = self.connection.get(
                    "/api/confirmations",
                    workspace_id=self.me["workspace_id"], session_id=self.session_id, status="pending",
                )
            except CliError:
                pending = []
            for card in pending:
                if card["id"] not in self.cards:
                    self.cards[card["id"]] = card
                    self._settle(card)
            self._finished.wait(CARD_POLL_SECONDS)

    def _settle(self, card: dict[str, Any]) -> None:
        summary = str(card.get("summary") or card.get("tool") or "")
        self.out.event("card", tr("cliCard_opened", summary=summary), id=card["id"], tool=card.get("tool"),
                       permission=card.get("permission"), summary=summary, status="pending")
        if not (self.interactive and self._may_decide(card)):
            self.out.event("card_waiting", tr("cliCard_waiting", id=card["id"]), id=card["id"])
            return
        approve = self.out.ask(tr("cliCard_ask", tier=tr(f"mcpTier_{card.get('permission')}")))
        verb = "approve" if approve else "reject"
        try:
            settled = self.connection.post(f"/api/confirmations/{card['id']}/{verb}")
        except RefusedError as exc:
            self.out.event("card_refused", tr("cliCard_refused", reason=str(exc)), id=card["id"], reason=str(exc))
            return
        self.cards[card["id"]] = settled
        self.out.event("card_decided", tr(f"cliCard_{settled['status']}", summary=summary), id=card["id"], status=settled["status"])

    def _may_decide(self, card: dict[str, Any]) -> bool:
        """问不问:和 MCP 那条(confirmations.host_refusal)同三条 —— 有「替我确认」、档位勾过、不是「每次都问」。
        这里只决定问不问;批的那一刻后端照样过全部的闸。"""
        return (
            "cards:approve" in self.me["scopes"]
            and card.get("permission") in self.me["approves"]
            and not card.get("always_asks")
        )

    # ----- 结局 -----

    def _conclude(self, *, since: str) -> Outcome:
        messages = self.connection.get(f"/api/agent/sessions/{self.session_id}/messages")
        replies = [one for one in messages if one["role"] == "assistant" and one["created_at"] >= since]
        last = replies[-1] if replies else None
        cards = [self.connection.get(f"/api/confirmations/{card_id}") for card_id in self.cards]
        left = [card for card in cards if card["status"] in ("pending", "expired")]
        if last is not None and last.get("error"):
            outcome, message = Outcome.FAILED, tr("cliAgent_failed", error=last["error"])
        elif last is not None and (last.get("payload") or {}).get("stopped"):
            outcome, message = Outcome.STOPPED, tr("cliAgent_stopped")
        elif left:
            outcome, message = Outcome.CARDS_LEFT, tr("cliAgent_cardsLeft", count=len(left))
        else:
            outcome, message = Outcome.DONE, tr("cliAgent_done")
        self.out.event(
            "done",
            f"\n{message}\n{tr('cliAgent_where', id=self.session_id)}",
            outcome=outcome.name.lower(),
            exit_code=int(outcome),
            session_id=self.session_id,
            reply=(last or {}).get("content", ""),
            cards=[{"id": card["id"], "tool": card["tool"], "status": card["status"]} for card in cards],
        )
        return outcome
