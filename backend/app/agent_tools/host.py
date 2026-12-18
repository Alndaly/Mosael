"""这台电脑上的文件与命令、HTTP 请求、跑代码。闸在 domain/host_files 与确认卡里。

从仓库根的 mcp_server.py 按工具族拆出来(架构体检第 8 条)。登记、调用身份、领域用例的调用方式见 ./registry。
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from app.agent_tools.registry import (
    ToolInputError, confirmation_reply, default_workspace_id, open_card, REQUESTED_BY, SESSION_ID, tool, use_case,
)
from app.api.schemas import AssetOut
from app.core.config import settings
from app.domain import host_command, host_edits, host_files
from app.domain import host_grep as grep_engine
from app.domain.agent.skills import use_cases as skills_use_cases
from app.domain.assets import use_cases as assets_use_cases
from app.domain.coding_sandbox import copies
from app.domain.job_center import use_cases as job_center_use_cases

# ---------- 本机文件:只在信任目录内自动操作 ----------
#
# 文件工具按**路径**判信任,而不是把 run_host_code 的整机器风险按目录放行。信任目录见
# domain/host_files:桌面管理员是两个 Mosael 工作目录,成员只有管理员共享的目录。


def _own_sandboxes() -> list[Path]:
    """**这段对话自己的**编码沙箱副本(ADR 0126 决定 5):文件工具对它们和信任目录一样免卡。

    副本在数据目录里、只属于开它的那段对话;会话来自凭据(`SESSION_ID`),拿着别的对话的副本路径照样是「不在信任目录里」。
    删文件、跑本机命令不放行副本:副本里的删和跑走 sandbox_run。
    """
    return copies.work_roots(SESSION_ID.get())


# 这一族都只给 Mosael 自己的智能体(audience="in_app",ADR 0125 决定 2):外部宿主本来就在这台机器上、
# 有自己的文件与命令工具,经 Mosael 再绕一圈只多出一个把可信目录借出去的口子。run_code 跑在沙箱里,照常对外。


@tool(effect="reads", audience="in_app")
def host_trusted_dirs() -> dict[str, Any]:
    """Read-only: list the local folders where file tools may operate without a confirmation card.

    These are the deployment admin's Mosael folders (Documents/Mosael, Downloads/Mosael) plus
    folders shared with members. Paths outside them are refused; arbitrary code still needs its
    own confirmation card.
    """

    def run(db, user) -> dict[str, Any]:
        sandboxes = copies.for_session(SESSION_ID.get()) if SESSION_ID.get() else []
        return {
            "folders": host_files.trusted_folders(db, actor=user.id),
            #: 这段对话开着的编码沙箱副本:文件工具对它们同样免卡(见 agent_tools/coding_sandbox)。
            "sandboxes": [{"sandbox_id": one.id, "work": str(one.work), "source": one.source} for one in sandboxes],
        }

    return use_case(run)


@tool(effect="reads", audience="in_app")
def host_list_dir(path: str) -> dict[str, Any]:
    """Read-only: list one local folder inside a trusted folder.

    `path` must be absolute and inside a folder returned by host_trusted_dirs. Entries are
    bounded; symlinks are shown but file tools still resolve their real path before reading.
    """

    def run(db, user) -> dict[str, Any]:
        root = host_files.ensure_trusted_path(db, path, actor=user.id, also=_own_sandboxes(), must_exist=True, directory=True)
        entries: list[dict[str, Any]] = []
        truncated = False
        for child in sorted(root.path.iterdir(), key=lambda one: (not one.is_dir(), one.name.lower())):
            if len(entries) >= 500:
                truncated = True
                break
            try:
                stat = child.stat()
                kind = "dir" if child.is_dir() else "file"
                size = None if kind == "dir" else stat.st_size
            except OSError:
                kind, size = "other", None
            entries.append({"name": child.name, "path": str(child), "kind": kind, "size": size})
        return {"path": str(root.path), "entries": entries, "truncated": truncated}

    return use_case(run)


@tool(effect="reads", audience="in_app")
def host_read_file(path: str, offset: int = 0, length: int = 20000) -> dict[str, Any]:
    """Read-only: read a text file inside a trusted folder.

    At most 20000 characters per call; use the returned `next_offset` to continue. Binary files
    return metadata only. The path is resolved with realpath before the trust check.
    """

    def run(db, user) -> dict[str, Any]:
        target = host_files.ensure_trusted_path(db, path, actor=user.id, also=_own_sandboxes(), must_exist=True)
        size = target.path.stat().st_size
        if size > 8 * 1024 * 1024:
            raise ValueError("file is larger than 8 MiB; use a narrower file")
        data = target.path.read_bytes()
        if b"\0" in data[:4096]:
            return {"path": str(target.path), "binary": True, "size": size}
        text = data.decode("utf-8", errors="replace")
        start = max(0, offset)
        chunk = text[start:start + max(1, min(length, 20000))]
        end = start + len(chunk)
        return {"path": str(target.path), "text": chunk, "next_offset": None if end >= len(text) else end, "size": size}

    return use_case(run)


@tool(effect="writes", permission="external", authorized_by=("gate:trusted-paths",), audience="in_app")
def host_write_file(path: str, content: str, overwrite: bool = False) -> dict[str, Any]:
    """Write a UTF-8 file inside a trusted folder, creating parent folders as needed.

    Existing files are not replaced unless `overwrite=true`. This tool never leaves a trusted
    folder; arbitrary code is a different tool and still requires confirmation.
    """

    if len(content.encode("utf-8")) > 1024 * 1024:
        raise ValueError("content is larger than 1 MiB")

    def run(db, user) -> dict[str, Any]:
        target = host_files.ensure_trusted_path(db, path, actor=user.id, also=_own_sandboxes())
        if target.path.exists() and not overwrite:
            raise ValueError("file exists; pass overwrite=true to replace it")
        target.path.parent.mkdir(parents=True, exist_ok=True)
        target.path.write_text(content, encoding="utf-8")
        return {"path": str(target.path), "bytes": target.path.stat().st_size}

    return use_case(run)


@tool(effect="reads", audience="in_app")
def host_search_files(path: str, pattern: str = "", max_results: int = 100) -> dict[str, Any]:
    """Read-only: find files under one trusted folder by a case-insensitive name substring.

    Walks recursively, skips symlinks, and returns at most 500 entries. Use it before moving or
    importing files when the exact name is not known.
    """

    def run(db, user) -> dict[str, Any]:
        root = host_files.ensure_trusted_path(db, path, actor=user.id, also=_own_sandboxes(), must_exist=True, directory=True)
        limit = max(1, min(max_results, 500))
        needle = pattern.strip().lower()
        entries: list[dict[str, Any]] = []
        truncated = False
        for child in root.path.rglob("*"):
            if child.is_symlink():
                continue
            if needle and needle not in child.name.lower():
                continue
            if len(entries) >= limit:
                truncated = True
                break
            try:
                stat = child.stat()
                entries.append({
                    "name": child.name,
                    "path": str(child),
                    "relative_path": str(child.relative_to(root.path)),
                    "kind": "dir" if child.is_dir() else "file",
                    "size": None if child.is_dir() else stat.st_size,
                })
            except OSError:
                continue
        return {"path": str(root.path), "entries": entries, "truncated": truncated}

    return use_case(run)


@tool(effect="reads", audience="in_app")
def host_grep(path: str, pattern: str, glob: str = "", context: int = 0, max_results: int = 100) -> dict[str, Any]:
    """Read-only: search file CONTENTS under one trusted folder (or in one file) with a regular expression.

    Returns matching lines with `line` numbers and `context` lines before/after (0–5), at most
    500 matches. `glob` narrows the files: "*.py" matches names at any depth, "src/**/*.ts"
    matches relative paths. Uses ripgrep when installed (honours .gitignore), otherwise a
    built-in search; both skip hidden files, binaries and symlinks. Stick to the common regex
    subset (literals, classes, \\b, \\d, .*, groups, |). Use it to find where to edit before
    host_read_file / host_edit_file.
    """

    def run(db, user) -> dict[str, Any]:
        # 先判信任再看存不存在:信任目录外的路径不该从「有 / 没有」的区别里探出什么(和 host_files 同一条)。
        root = host_files.ensure_trusted_path(db, path, actor=user.id, also=_own_sandboxes())
        if not root.path.exists():
            raise grep_engine.HostGrepError("hostGrepErr_missing")
        return grep_engine.search(root.path, pattern, glob=glob, context=context, max_results=max_results)

    return use_case(run)


@tool(effect="writes", permission="external", authorized_by=("gate:trusted-paths",), audience="in_app")
def host_edit_file(path: str, edits: list[dict[str, str]]) -> dict[str, Any]:
    """Edit an existing UTF-8 file inside a trusted folder by exact replacements: [{"old", "new"}, ...].

    Edits apply in order, each to the text left by the previous one. Every `old` must occur
    EXACTLY ONCE at that point — include enough surrounding lines to make it unique. If any edit
    finds zero or several matches, nothing is written and the error says which edit; re-read the
    file and retry. Prefer this to rewriting the whole file with host_write_file.
    """

    parsed = host_edits.parse_edits(edits)

    def run(db, user) -> dict[str, Any]:
        target = host_files.ensure_trusted_path(db, path, actor=user.id, also=_own_sandboxes(), must_exist=True)
        return host_edits.edit_file(target.path, parsed)

    return use_case(run)


@tool(effect="writes", permission="external", authorized_by=("gate:trusted-paths",), audience="in_app")
def host_move_file(source: str, destination: str, overwrite: bool = False) -> dict[str, Any]:
    """Move or rename one file/directory between trusted folders.

    Both paths are trusted-path checked. Existing destinations are not replaced unless
    `overwrite=true`. Cross-filesystem moves fall back to copy+remove; the source is removed only
    after the destination is complete.
    """
    import shutil

    def run(db, user) -> dict[str, Any]:
        src = host_files.ensure_trusted_path(db, source, actor=user.id, also=_own_sandboxes(), must_exist=True)
        dst = host_files.ensure_trusted_path(db, destination, actor=user.id, also=_own_sandboxes())
        if dst.path.exists() and not overwrite:
            raise ValueError("destination exists; pass overwrite=true to replace it")
        dst.path.parent.mkdir(parents=True, exist_ok=True)
        if dst.path.exists() and overwrite:
            if dst.path.is_dir():
                raise ValueError("destination is a directory")
            dst.path.unlink()
        shutil.move(str(src.path), str(dst.path))
        return {"source": str(src.path), "destination": str(dst.path)}

    return use_case(run)


@tool(effect="confirms", audience="in_app")
def host_delete_file(path: str, workspace_id: str = "") -> dict[str, Any]:
    """Confirmation required: permanently delete one file inside a trusted folder.

    Directories are refused; this tool never deletes recursively. Get the exact path from
    host_search_files / host_list_dir first.
    """
    confirmation = open_card(
        {
            "workspace_id": workspace_id or default_workspace_id(),
            "tool": "host_delete_file",
            "requested_by": REQUESTED_BY.get(),
            "payload": {"path": path},
        },
    )
    return confirmation_reply(confirmation)


@tool(effect="writes", permission="external", authorized_by=("gate:trusted-paths",), audience="in_app")
def host_import_asset(path: str, workspace_id: str = "", project_id: str = "") -> dict[str, Any]:
    """Import one local media file from a trusted folder into the Mosael asset library.

    The file is registered (not copied twice); supported media suffixes are the same as the
    desktop import action. Requires the desktop backend.
    """

    if not settings.local_desktop:
        raise ValueError("local asset import is only available on the desktop backend")
    suffixes = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".mp3", ".wav", ".m4a", ".aac", ".flac",
                ".png", ".jpg", ".jpeg", ".webp", ".gif"}

    def run(db, user) -> Any:
        target = host_files.ensure_trusted_path(db, path, actor=user.id, must_exist=True)
        if target.path.suffix.lower() not in suffixes:
            raise ValueError(f"unsupported media suffix: {target.path.suffix}")
        ws = workspace_id or default_workspace_id()
        return assets_use_cases.import_local(
            db, user, ws, project_id=(project_id or None), path=target.path,
        )

    return use_case(run, out=AssetOut)


@tool(effect="confirms", audience="in_app")
def host_run_command(
    command: str,
    args: list[str] | None = None,
    cwd: str = "",
    timeout_seconds: int = 60,
    background: bool = False,
    workspace_id: str = "",
) -> dict[str, Any]:
    """Confirmation required: run one allowlisted local developer command with structured argv.

    No shell is involved: pass the executable name in `command` and every argument in `args`.
    The working directory must be inside a trusted folder; omitted uses the first trusted folder.
    Only git, Python/Node/pnpm/npm, ffmpeg/ffprobe, rg, ls/pwd/cat/head/tail/wc and mkdir are
    allowed. Still requires a deployment admin and a confirmation card (or a prefix the user
    allowed for this conversation).

    Foreground (default) waits up to 120 s and returns stdout/stderr. `background=true` is for
    long work (full test suites, builds, dev servers): up to 1800 s, returns a `job_id` at once;
    read the combined output with host_command_output and poll status with get_job.
    """
    confirmation = open_card(
        {
            "workspace_id": workspace_id or default_workspace_id(),
            "tool": "host_run_command",
            "requested_by": REQUESTED_BY.get(),
            "payload": {
                "command": command,
                "args": args or [],
                "cwd": cwd,
                "timeout_seconds": timeout_seconds,
                "background": background,
            },
        },
    )
    return confirmation_reply(confirmation)


@tool(effect="confirms", audience="in_app")
def run_script(
    script: str,
    from_: Annotated[str, Field(alias="from")] = "",
    args: list[str] | None = None,
    cwd: str = "",
    interpreter: str = "",
    timeout_seconds: int = 60,
    background: bool = False,
    workspace_id: str = "",
) -> dict[str, Any]:
    """Confirmation required: run one local script with a structured interpreter argv (no shell).

    `from` selects where the script comes from: `skill:<ref>` resolves `script` inside an enabled
    workspace skill; empty or `path` treats `script` as an absolute path. `interpreter` is optional:
    the shebang wins, then the suffix (.py → python3, .js/.mjs/.cjs → node, .sh/.bash → bash,
    .zsh → zsh, .rb → ruby, .pl → perl, .php → php); pass it explicitly (for example "python3 -u"
    or "/bin/bash") when the file has no shebang and no known suffix. Every item in `args` is passed
    verbatim, never through a shell. `cwd` must be inside a trusted folder (defaults to the first
    trusted folder). Requires the desktop app, a deployment admin, and the confirmation card.
    Foreground waits up to 120 s; background=true starts a job (read with host_command_output).
    """

    ws = workspace_id or default_workspace_id()
    source = from_.strip()
    if source.startswith("skill:"):
        skill_ref = source.removeprefix("skill:").strip()
        if not skill_ref:
            raise ToolInputError("scriptErr_badFrom", value=from_)
        resolved = use_case(skills_use_cases.script_path, ws, skill_ref, script)
    elif source in ("", "path"):
        target = Path(script).expanduser()
        if not target.is_absolute():
            raise ToolInputError("scriptErr_notAbsolute", script=script)
        resolved = str(target)
    else:
        raise ToolInputError("scriptErr_badFrom", value=from_)
    confirmation = open_card(
        {
            "workspace_id": ws,
            "tool": "run_script",
            "requested_by": REQUESTED_BY.get(),
            "payload": {
                "script": resolved,
                "args": args or [],
                "cwd": cwd,
                "interpreter": interpreter,
                "timeout_seconds": timeout_seconds,
                "background": background,
                "from": from_,
            },
        },
    )
    return confirmation_reply(confirmation)


@tool(effect="reads", audience="in_app")
def host_command_output(job_id: str, offset: int = 0, length: int = 16384) -> dict[str, Any]:
    """Read-only: read the log of a background host_run_command, `length` bytes from byte `offset`.

    stdout and stderr are combined. Returns {status, exit_code, text, next_offset, size, eof};
    pass `next_offset` as the next `offset` to continue. `eof` true means the command finished
    and you have read everything. At most 65536 bytes per call.
    """

    def run(db, user) -> dict[str, Any]:
        # 日志是整机命令的输出:和开卡跑命令同一道闸(部署管理员),外加这个任务对他可见。
        host_files.ensure_whole_machine(db, actor=user.id)
        job = job_center_use_cases.readable(db, user, job_id)
        return host_command.read_output(job, offset=offset, length=length)

    return use_case(run)


@tool(effect="confirms")
def http_request(
    url: str, method: str = "POST", headers: dict[str, Any] | None = None, body: str = ""
) -> dict[str, Any]:
    """Confirmation required: call an external HTTP API (POST/PUT/PATCH/DELETE).

    Use for APIs the built-in tools do not cover. **To READ a page or a JSON endpoint use
    fetch_url instead** — it needs no approval. This one always asks, because it changes
    something on a server we do not control. Returns {status, text, json}.
    """
    verb = (method or "POST").upper()
    payload = {"url": url, "method": verb, "headers": headers or {}, "body": body}
    confirmation = open_card(
        {
            "workspace_id": default_workspace_id(),
            "tool": "http_request",
            "requested_by": REQUESTED_BY.get(),
            "payload": payload,
        },
    )
    return confirmation_reply(confirmation)


@tool(effect="confirms")
def run_code(code: str, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Confirmation required: run a short Python snippet in an ISOLATED sandbox and return `output`.

    Use for computation the other tools cannot express (parsing, math, reshaping data).
    The snippet reads `inputs` (a dict) and must assign its result to `output`.
    The sandbox has no network and cannot see the user's files (standard library only). To act
    on the user's own computer — their files, local programs — use run_host_code instead.
    """
    confirmation = open_card(
        {
            "workspace_id": default_workspace_id(),
            "tool": "run_code",
            "requested_by": REQUESTED_BY.get(),
            "payload": {"code": code, "inputs": inputs or {}},
        },
    )
    return confirmation_reply(confirmation)


@tool(effect="confirms", audience="in_app")
def run_host_code(code: str, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Confirmation required: run Python directly on the user's computer, NOT isolated.

    For work whose whole point is the local machine: reading or organising the user's files,
    calling locally installed programs, touching paths they gave you. It runs as the user, in
    their home directory, with full file access (credential-like env vars are removed) — so use
    run_code for pure computation, and state plainly in your reply what this one changed.
    The snippet reads `inputs` and assigns its result to `output`; print() output is returned
    as `printed`. Only available on the local desktop app. Returns a background job — poll it
    with get_job. Long downloads and local programs can run for up to one hour; cancel the job
    to stop the process tree.
    """
    confirmation = open_card(
        {
            "workspace_id": default_workspace_id(),
            "tool": "run_host_code",
            "requested_by": REQUESTED_BY.get(),
            "payload": {"code": code, "inputs": inputs or {}},
        },
    )
    return confirmation_reply(confirmation)
