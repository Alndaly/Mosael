"""本机文件删除与本机命令:撤不回来,必须过确认卡。

文件工具本身按信任目录放行;删除是唯一一个即使路径在信任目录内也要人点头的动作。

命令(`host_run_command`)每张都开卡;卡上多一个开关「本会话允许 `<前缀>` 在 `<信任目录>` 里运行」(ADR 0125 决定 6)。
前缀和信任目录在开卡时就算好、写进 payload(`_prefix`、`_root`、`_cwd`),批的人看见的就是将要记下的;开关缺省关、
开卡时一律拨回关 —— 只有批的人能打开它。人亲手批了一张开着它的卡,批准那一下记一条(domain/agent/command_allowances);
之后同一对话里被它覆盖的卡由 `grant` 放行(autopilot.decide)。

`background=true` 的命令批了之后不在这一次里跑完,而是放成一个 `host_command` 后台任务(domain/host_command:最多 30 分钟、
能停、输出写盘,模型用 `host_command_output` 读)。卡上照实写「在后台运行」,前缀授权对前台后台一视同仁 —— 授权的是这一类命令。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.domain import host_command, host_command_prefixes, host_files
from app.domain.agent import command_allowances
from app.domain.agent.confirmable.registry import CardRequest, ConfirmableTool, Summary, confirmable_tool
from app.domain.agent.errors import ConfirmationError


def _target(db: Session, payload: dict[str, Any], actor: str | None):
    try:
        return host_files.ensure_trusted_path(db, str(payload.get("path") or ""), actor=actor, must_exist=True)
    except host_files.HostFileError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    except host_files.HostFileNotAllowed as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


def _validate(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    target = _target(db, payload, actor)
    if target.path.is_dir():
        raise ConfirmationError("confirmErr_hostDirectoryDelete")
    payload["_name"] = target.path.name


def _summarize(db: Session, payload: dict[str, Any]) -> Summary:
    return "confirm_deleteHostFile", {"path": payload.get("path") or ""}


def _execute(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    target = _target(db, confirmation.payload or {}, actor)
    target.path.unlink(missing_ok=True)
    return {"path": str(target.path), "deleted": True}


def _command_cwd(db: Session, payload: dict[str, Any], actor: str | None) -> Path:
    try:
        host_files.ensure_whole_machine(db, actor=actor)
    except host_files.HostFileNotAllowed as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    raw = str(payload.get("cwd") or "").strip()
    if raw:
        try:
            return host_files.ensure_trusted_path(db, raw, actor=actor, must_exist=True, directory=True).path
        except host_files.HostFileError as exc:
            raise ConfirmationError(exc.key, **exc.params) from exc
        except host_files.HostFileNotAllowed as exc:
            raise ConfirmationError(exc.key, **exc.params) from exc
    folders = host_files.trusted_folders(db, actor=actor)
    for folder in folders:
        candidate = Path(folder)
        if candidate.is_dir():
            return candidate
    if folders:
        candidate = Path(folders[0])
        candidate.mkdir(parents=True, exist_ok=True)
        return candidate
    raise ConfirmationError("hostCmdErr_noCwd")


def _validate_command(db: Session, workspace_id: str, payload: dict[str, Any], actor: str | None) -> None:
    cwd = _command_cwd(db, payload, actor)
    try:
        payload["args"] = host_command.validate(
            str(payload.get("command") or ""),
            payload.get("args") or [],
            float(payload.get("timeout_seconds") or 60),
            background=bool(payload.get("background")),
        )
    except host_command.HostCommandError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc
    argv = [str(payload.get("command") or ""), *payload["args"]]
    payload["_cwd"] = str(cwd)
    payload["_root"] = _trusted_root(db, cwd, actor)
    prefix = host_command_prefixes.proposed_prefix(argv)
    if prefix is not None:  # 给不出前缀的命令(`ls`、`git -C …`)卡上就没有这个开关
        payload["_prefix"] = prefix
    payload[command_allowances.CHOICE] = False


def _trusted_root(db: Session, cwd: Path, actor: str | None) -> str:
    """工作目录落在哪个信任目录里(嵌套的取最深那个 —— 授权圈得越小越好)。"""
    inside = [Path(folder) for folder in host_files.trusted_folders(db, actor=actor)
              if cwd == Path(folder) or cwd.is_relative_to(Path(folder))]
    return str(max(inside, key=lambda folder: len(folder.parts))) if inside else ""


def _command_grant(db: Session, confirmation: Any, user_id: str) -> dict[str, Any] | None:
    return command_allowances.covering(db, confirmation, user_id)


def _summarize_command(db: Session, payload: dict[str, Any]) -> Summary:
    params = {
        "command": " ".join([str(payload.get("command") or ""), *[str(one) for one in payload.get("args") or []]]),
        "cwd": str(payload.get("cwd") or ""),
    }
    if payload.get("background"):
        return "confirm_runHostCommandBackground", params
    return "confirm_runHostCommand", params


def _execute_command(db: Session, confirmation: Any, actor: str | None) -> dict[str, Any]:
    payload = confirmation.payload or {}
    cwd = _command_cwd(db, payload, actor)
    # 批准这一下就是授权本身:先记下前缀(命令跑失败也算数 —— 人批的是「这一类命令」,不是这一次的结果)。
    command_allowances.record_from_card(db, confirmation)
    try:
        if payload.get("background"):
            job = host_command.start_job(
                db,
                workspace_id=confirmation.workspace_id,
                command=str(payload.get("command") or ""),
                args=payload.get("args") or [],
                cwd=cwd,
                timeout=float(payload.get("timeout_seconds") or 60),
                created_by=actor,
            )
            return {"job_id": job.id, "status": job.status, "log": "host_command_output"}
        return host_command.run(
            str(payload.get("command") or ""),
            payload.get("args") or [],
            cwd=cwd,
            timeout=float(payload.get("timeout_seconds") or 60),
        )
    except host_command.HostCommandError as exc:
        raise ConfirmationError(exc.key, **exc.params) from exc


class HostRunCommandRequest(CardRequest):
    """`host_run_command` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。

    `allow_prefix` **不在这里**:开卡的人(模型)不能替人勾它,它只经批准时的 `choices` 进 payload。
    """

    command: str
    args: Any = None
    cwd: str | None = None
    timeout_seconds: int | None = None
    background: bool = False


confirmable_tool(ConfirmableTool(
    name="host_run_command",
    request=HostRunCommandRequest,
    permission="external",
    cost="none",
    writes=(),
    validate=_validate_command,
    summarize=_summarize_command,
    execute=_execute_command,
    grant=_command_grant,
    choices=(command_allowances.CHOICE,),
))


class HostDeleteFileRequest(CardRequest):
    """`host_delete_file` 这张卡收的参数(和工具那侧拼的一致,见 tests/test_card_requests)。"""

    path: str


confirmable_tool(ConfirmableTool(
    name="host_delete_file",
    request=HostDeleteFileRequest,
    permission="destroy",
    cost="none",
    writes=(),
    validate=_validate,
    summarize=_summarize,
    execute=_execute,
))
