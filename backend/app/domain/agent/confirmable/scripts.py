"""通用脚本执行:任意本地脚本,每次都过确认卡。

和 `host_run_command` 的区别只有一条:解释器不限白名单(显式指定、shebang 或按后缀推断),
但参数仍然逐项传、不经 shell;工作目录仍必须是信任目录里的路径,且只有部署管理员能批。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field
from sqlalchemy.orm import Session

from app.domain import host_command
from app.domain.agent.command_allowances import record_from_card
from app.domain.agent.confirmable.files import command_cwd
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError


def _prepare(db: Session, payload: dict[str, Any], actor: str | None) -> tuple[Path, str, list[str]]:
    cwd = command_cwd(db, payload, actor)
    script = str(payload.get("script") or "").strip()
    try:
        command, argv = host_command.script_argv(script, payload.get("args") or [], str(payload.get("interpreter") or ""))
        cleaned = host_command.validate(
            command, argv,
            float(payload.get("timeout_seconds") or 60),
            background=bool(payload.get("background")),
            allow_any=True,
        )
        host_command.resolve_executable(command, allow_any=True)
    except host_command.HostCommandError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    return cwd, command, cleaned


def _validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    cwd, command, argv = _prepare(db, payload, actor)
    payload["_cwd"] = str(cwd)
    payload["_command"] = command
    payload["_argv"] = argv


def _summarize(db: Session, payload: dict[str, Any]) -> Summary:
    params = {
        "script": str(payload.get("script") or ""),
        "interpreter": str(payload.get("_command") or payload.get("interpreter") or ""),
        "cwd": str(payload.get("_cwd") or payload.get("cwd") or ""),
    }
    if payload.get("background"):
        return "confirm_runScriptBackground", params
    return "confirm_runScript", params


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload or {}
    cwd, command, argv = _prepare(db, payload, actor)
    record_from_card(db, confirmation)
    try:
        if payload.get("background"):
            job = host_command.start_job(
                db,
                workspace_id=confirmation.workspace_id,
                command=command,
                args=argv,
                cwd=cwd,
                timeout=float(payload.get("timeout_seconds") or 60),
                created_by=actor,
                allow_any=True,
            )
            return {"job_id": job.id, "status": job.status, "log": "host_command_output"}
        return host_command.run(
            command, argv, cwd=cwd,
            timeout=float(payload.get("timeout_seconds") or 60),
            allow_any=True,
        )
    except host_command.HostCommandError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


class RunScriptRequest(CardRequest):
    """`run_script` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    script: str
    args: Any = None
    cwd: str | None = None
    interpreter: str | None = None
    timeout_seconds: int | None = None
    background: bool = False
    from_source: str | None = Field(default=None, alias="from")


confirmable_tool(ConfirmableTool(
    name="run_script",
    request=RunScriptRequest,
    permission="external",
    cost="none",
    writes=(),
    validate=_validate,
    summarize=_summarize,
    execute=_execute,
))
