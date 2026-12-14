"""两种动作怎么做:跑一条本机命令,或起一次工作流运行。

## 本机命令

- **不经 shell**:那一行按 shell 的引号规则切成 argv(`shlex`),但不展开变量、不接管道 —— 要管道就写一个脚本;
- 在批的那个目录里跑,环境里去掉 Mosael 自己的变量和带密钥字样的变量(和 `host_run_command` 同一份,见 domain/host_code);
  另给一个 `CLAUDE_PROJECT_DIR`(= 那个目录),Claude Code 那边现成的脚本靠它找项目;
- 输入是这一时刻的 JSON(stdin,见 catalog.HookEvent.as_input);
- 退出码 0 = 成功,stdout 是输出;**2 且时刻是 `before_tool`** = 拦下,stderr 是原因(和 Claude Code 同一个约定);
  别的非零 = 失败,不拦;超过 30 秒 = 失败,不拦。

没有可执行名白名单(`host_run_command` 有):这一行的命令是人在设置里逐字批过的,批的就是这一条。

## 工作流

替建这条 hook 的人起一次运行(他的连接、他的额度),入参按开始节点声明的名字给:`hook_input`(整份 JSON 文本)、
`tool_name`、`prompt`、`last_assistant_message` —— 声明了哪个给哪个。工作流自己的节点照常开卡、照常等人确认。

只有 `turn_start` **等**它交回输出(最多 30 秒,取「输出」节点的值当附加说明);别的时刻起了就走 —— 「只做事」,
也不拦:拦不拦只由本机命令的退出码说。
"""

from __future__ import annotations

import json
import shlex
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.core.child_process import ProcessOutputLimitExceeded, run_bounded
from app.core.db import SessionLocal
from app.core.i18n import tr
from app.db.models import Job, Workflow
from app.domain.agent.hooks.catalog import TIMEOUT_SECONDS, HookEvent
from app.domain.host_code import child_env
from app.domain.jobs import blame, create_job, finish_job
from app.domain.jobs.constants import TERMINAL_STATUSES
from app.domain.triggers.matching import start_param_names
from app.domain.workflows import engine as workflow_engine

Status = Literal["running", "ok", "blocked", "failed", "timed_out", "started"]

#: 命令的 stdout + stderr 最多收这么多;再多就停下它、算失败。
OUTPUT_BYTES_CAP = 1024 * 1024
#: 时间线那一行、交给模型的那段,最多留这么多字。
OUTPUT_CHARS = 4000
#: 命令那一行最长多少字。
COMMAND_CHARS = 2000
#: 工作流入参里,按开始节点声明的名字给的那几项。
WORKFLOW_PARAMS = ("hook_input", "tool_name", "prompt", "last_assistant_message")
_POLL_SECONDS = 0.5


@dataclass(frozen=True)
class Outcome:
    """一条 hook 跑完的样子。`output` 是给人看 / 给模型看的那段(已截到 OUTPUT_CHARS)。"""

    status: Status
    output: str = ""
    job_id: str | None = None


def clip(text: str) -> str:
    text = text.strip()
    return text if len(text) <= OUTPUT_CHARS else text[:OUTPUT_CHARS] + "\n…"


def argv_of(command: str) -> list[str]:
    """命令那一行 → argv。切不开(引号没配对)抛 ValueError。"""
    argv = shlex.split(command)
    if not argv:
        raise ValueError("empty command")
    return argv


def run_command(command: str, *, cwd: str, event: HookEvent) -> Outcome:
    """在 `cwd` 里跑那一行命令。调用方已经确认过 `cwd` 仍在建它的人的信任目录里。"""
    argv = argv_of(command)
    executable = argv[0]
    if "/" in executable and not Path(executable).is_absolute():
        #: `./scripts/check.sh` 这种:相对的是那个目录,不是后端进程的当前目录。
        argv[0] = str(Path(cwd) / executable)
    stdin = json.dumps(event.as_input(cwd=cwd), ensure_ascii=False, default=str).encode()
    try:
        done = run_bounded(
            argv, input=stdin, timeout=TIMEOUT_SECONDS, max_output_bytes=OUTPUT_BYTES_CAP,
            env={**child_env(), "CLAUDE_PROJECT_DIR": cwd}, cwd=cwd, what="agent hook",
        )
    except subprocess.TimeoutExpired:
        return Outcome("timed_out", tr("hookOut_timedOut", seconds=int(TIMEOUT_SECONDS)))
    except ProcessOutputLimitExceeded:
        return Outcome("failed", tr("hookOut_tooMuchOutput"))
    except OSError as exc:
        return Outcome("failed", tr("hookOut_couldNotStart", detail=exc.strerror or str(exc)))
    stdout = done.stdout.decode("utf-8", "replace")
    stderr = done.stderr.decode("utf-8", "replace")
    if done.returncode == 0:
        return Outcome("ok", clip(stdout))
    if done.returncode == 2 and event.moment == "before_tool":
        return Outcome("blocked", clip(stderr or stdout))
    return Outcome("failed", clip(stderr or stdout) or tr("hookOut_exitCode", code=done.returncode))


def workflow_params(workflow: Workflow, event: HookEvent) -> dict[str, Any]:
    """按开始节点声明的名字给入参;没声明的不给(多给一项,开跑前的检查会拒)。"""
    values = {
        "hook_input": json.dumps(event.as_input(), ensure_ascii=False, default=str),
        "tool_name": event.tool_name,
        "prompt": event.prompt,
        "last_assistant_message": event.last_assistant_message,
    }
    declared = set(start_param_names(workflow.graph))
    return {name: values[name] for name in WORKFLOW_PARAMS if name in declared}


def start_workflow(db: Session, workflow: Workflow, *, actor: str, hook_id: str, event: HookEvent) -> Job:
    """替 `actor` 起一次运行。起不来抛(原因是工作流那一侧的,原样给人看)。"""
    job = create_job(
        db,
        workspace_id=workflow.workspace_id,
        kind="workflow",
        created_by=actor,
        #: 运行历史据此说得出「这次是 hook 起的」。
        payload={"subject": workflow.name, "agent_hook_id": hook_id, "agent_session_id": event.session_id},
        message="jobMsg_workflowQueued",
        message_params={"name": workflow.name},
    )
    try:
        workflow_engine.start_workflow_job(db, workflow, created_by=actor, params=workflow_params(workflow, event), job=job)
    except Exception as exc:
        finish_job(db, job, status="failed", **blame(exc))
        raise
    return job


def wait_for_output(job_id: str) -> Outcome:
    """等一次运行落终态(最多 30 秒),取「输出」节点交回的值。"""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if job is None:
                return Outcome("failed", tr("hookOut_runGone"), job_id=job_id)
            if job.status in TERMINAL_STATUSES:
                return _settled(job)
        time.sleep(_POLL_SECONDS)
    return Outcome("timed_out", tr("hookOut_runStillGoing", seconds=int(TIMEOUT_SECONDS)), job_id=job_id)


def _settled(job: Job) -> Outcome:
    if job.status != "succeeded":
        return Outcome("failed", clip(job.error or job.message or job.status), job_id=job.id)
    output = (job.result or {}).get("output") or {}
    if not output:
        return Outcome("ok", "", job_id=job.id)
    if len(output) == 1:
        (value,) = output.values()
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    else:
        text = json.dumps(output, ensure_ascii=False, default=str)
    return Outcome("ok", clip(text), job_id=job.id)
