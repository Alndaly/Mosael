"""一次触发:找出认这一次的 hook,挨个跑,在时间线上留行,归纳出这一次的结论。

**挨个跑,不并发。** 顺序就是建的先后,时间线上的行也按这个顺序;`before_tool` 一条拦下就停 —— 后面的不必再跑。

**每条 hook 在时间线上一行**(`{"type": "hook", "hook": {...}}`,见 domain/agent/stream.stream_hook_run):
开跑时一份「进行中」,跑完一份结果,同一个 `id`。一行写着哪条 hook、什么时刻、哪个工具、用时、结果和输出 ——
人回看时知道这一轮里规矩做过什么,拦下的那一次为什么被拦。

**不持有数据库连接跑动作。** 读 hook、确认目录仍受信任、起工作流运行各是一个短会话;命令跑的那几十秒里不占连接。
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.i18n import tr
from app.core.unit_of_work import unit_of_work
from app.db.model_base import new_id, now
from app.db.models import AgentHook, Workflow
from app.domain import host_files
from app.domain.agent.hooks import actions
from app.domain.agent.hooks.actions import Outcome
from app.domain.agent.hooks.catalog import HookEvent, hooks_for
from app.domain.agent.stream import stream_hook_run

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HookNote:
    """`turn_start` 的一段输出:哪条 hook 说的、说了什么。"""

    label: str
    text: str


@dataclass(frozen=True)
class Verdict:
    """一次触发的结论。只有 `before_tool` 会 `blocked`,只有 `turn_start` 会有 `notes`。"""

    blocked: bool = False
    #: 拦下时交给模型的那句话(哪条 hook、它的 stderr)。
    reason: str = ""
    notes: list[HookNote] = field(default_factory=list)


@dataclass(frozen=True)
class _Planned:
    """读出来的一条 hook。不带 ORM 对象出会话 —— 动作在会话之外跑。"""

    id: str
    label: str
    action: str
    command: str
    cwd: str
    workflow_id: str | None
    created_by: str


def fire(event: HookEvent) -> Verdict:
    """跑认这一次的全部 hook。不抛:一条 hook 出了任何岔子都只是那一行失败,不连累这一轮。"""
    with SessionLocal() as db:
        planned = [_plan(hook) for hook in hooks_for(db, event)]
    notes: list[HookNote] = []
    for hook in planned:
        outcome = _run_one(hook, event)
        if outcome.status == "blocked":
            return Verdict(blocked=True, reason=tr("hookBlocked", label=hook.label, reason=outcome.output or "-"))
        if event.moment == "turn_start" and outcome.status == "ok" and outcome.output:
            notes.append(HookNote(hook.label, outcome.output))
    return Verdict(notes=notes)


def notes_for_model(notes: list[HookNote]) -> str:
    """`turn_start` 的输出 → 接在这一轮提示后面的那段。一条 hook 一个标签,模型分得清哪段是谁说的。"""
    return "".join(f'\n\n<hook_output name="{note.label}">\n{note.text}\n</hook_output>' for note in notes)


def _plan(hook: AgentHook) -> _Planned:
    return _Planned(
        id=hook.id, label=hook.label, action=hook.action, command=hook.command, cwd=hook.cwd,
        workflow_id=hook.workflow_id, created_by=hook.created_by,
    )


def _run_one(hook: _Planned, event: HookEvent) -> Outcome:
    row = {
        "id": new_id(),
        "hook_id": hook.id,
        "label": hook.label,
        "moment": event.moment,
        "action": hook.action,
        **({"tool": event.tool_name, "tool_call_id": event.tool_call_id} if event.tool_name else {}),
        "status": "running",
        "usage": {"started_at": now().isoformat()},
    }
    stream_hook_run(event.session_id, row)
    started = time.monotonic()
    try:
        outcome = _command(hook, event) if hook.action == "command" else _workflow(hook, event)
    except Exception as exc:  # noqa: BLE001 —— 一条 hook 的任何意外都只算它自己失败
        logger.exception("agent hook %s failed", hook.id)
        outcome = Outcome("failed", actions.clip(str(exc)))
    stream_hook_run(event.session_id, {
        **row,
        "status": outcome.status,
        **({"output": outcome.output} if outcome.output else {}),
        **({"job_id": outcome.job_id} if outcome.job_id else {}),
        "usage": {
            **row["usage"],
            "finished_at": now().isoformat(),
            "duration_seconds": round(time.monotonic() - started, 1),
        },
    })
    return outcome


def _command(hook: _Planned, event: HookEvent) -> Outcome:
    """批的那一刻目录是受信任的;**每次跑之前再问一遍** —— 人后来可能把那个目录移出了信任列表。"""
    if not settings.local_desktop:
        return Outcome("failed", tr("hookErr_commandNeedsDesktop"))
    with SessionLocal() as db:
        try:
            target = host_files.ensure_trusted_path(db, hook.cwd, actor=hook.created_by, must_exist=True, directory=True)
        except Exception as exc:  # noqa: BLE001 —— 不再受信任就是不跑,原因写在那一行上
            return Outcome("failed", actions.clip(str(exc)))
    return actions.run_command(hook.command, cwd=str(target.path), event=event)


def _workflow(hook: _Planned, event: HookEvent) -> Outcome:
    with unit_of_work() as db:
        workflow = db.get(Workflow, hook.workflow_id) if hook.workflow_id else None
        if workflow is None:
            return Outcome("failed", tr("hookOut_workflowGone"))
        job = actions.start_workflow(db, workflow, actor=hook.created_by, hook_id=hook.id, event=event)
        job_id = job.id
    if event.moment != "turn_start":
        return Outcome("started", job_id=job_id)
    return actions.wait_for_output(job_id)
