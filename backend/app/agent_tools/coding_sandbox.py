"""编码沙箱:拷一份项目进容器,随便改、随便跑,改完一张卡落回去(ADR 0126 决定 5)。领域在 domain/coding_sandbox。

| 工具 | 做什么 | 闸 |
| --- | --- | --- |
| `sandbox_open` | 把信任目录里的一个项目拷成这段对话的副本 | 源目录要在信任目录里 |
| `sandbox_run` | 在只挂副本的容器里跑一条命令(经 `sh -c`) | 不开卡:碰不到副本之外的任何东西;联网要先批 |
| `sandbox_diff` | 副本相对真目录改了什么(unified diff) | 只读 |
| `sandbox_apply` | 把改动写回真目录 | `edit` 卡,卡上是整份 diff |
| `sandbox_allow_network` | 让这个副本里的命令可以联网(装依赖) | `external` 卡,一个副本批一次 |
| `sandbox_close` | 删掉副本 | 还有没落回的改动时要明说不要了 |

副本里的文件用 host_read_file / host_grep / host_edit_file 读改,免卡(它是这段对话自己的地方,见 agent_tools/host)。
**没有 Docker 的机器上这组工具不进清单**(`available`),智能体照旧在信任目录里直接改。
会话来自凭据(`SESSION_ID`),不来自参数:别的对话的副本 id 在这里查不到。
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from app.agent_tools.registry import REQUESTED_BY, SESSION_ID, confirmation_reply, default_workspace_id, open_card, tool, use_case
from app.domain import host_files
from app.domain.coding_sandbox import changes, container, copies, images
from app.domain.coding_sandbox.errors import CodingSandboxError

#: 一条命令不给时限时跑多久。
DEFAULT_TIMEOUT_SECONDS = 60
#: 关副本时,没落回的改动在错误里最多列这么多个。
LISTED_PATHS = 20


def _session() -> str:
    session_id = SESSION_ID.get()
    if not session_id:
        raise CodingSandboxError("codingSandboxErr_noSession")
    return session_id


def _caller_check() -> None:
    """沙箱工具也只给有调用人的调用(登录令牌对得上一个还在的账号);别的什么都不用查。"""
    use_case(lambda db, user: None)


def _summary(sandbox: copies.Sandbox) -> dict[str, Any]:
    return {"sandbox_id": sandbox.id, "work": str(sandbox.work), "source": sandbox.source,
            "image": sandbox.image, "network": sandbox.network}


@tool(effect="writes", permission="edit", authorized_by=("gate:trusted-paths",), audience="in_app",
      available=container.available)
def sandbox_open(path: str, image: str = "auto") -> dict[str, Any]:
    """Copy a project folder from a trusted folder into a private sandbox for this conversation.

    Use the sandbox for big changes, installing dependencies, or running tests over and over: edit
    the copy freely, run commands in an isolated container, then show the user one diff to approve
    with sandbox_apply. Small edits are simpler directly in the trusted folder.

    Copies every file the project's .gitignore keeps (plus it always skips .git, node_modules,
    virtualenvs and caches); symlinks are skipped. `image`: auto (node if package.json exists,
    otherwise python), python or node. Returns `sandbox_id` and `work` — the copy's absolute
    path: read and edit files under it with host_read_file / host_grep / host_edit_file /
    host_write_file (no confirmation). Opening the same folder again returns the same sandbox.
    """
    session_id = _session()

    def resolve(db, user) -> tuple[str, str]:
        source = host_files.ensure_trusted_path(db, path, actor=user.id, must_exist=True, directory=True).path
        return str(source), images.choose(db, source, image)

    # 拉镜像、拷文件都可能要几十秒:放在事务外面做,不占着数据库连接。
    source, chosen = use_case(resolve)
    container.required().ensure_image(chosen)
    opened = copies.open_copy(session_id, Path(source), image=chosen)
    return {**_summary(opened.sandbox), "files": opened.files, "bytes": opened.bytes,
            "skipped_symlinks": opened.skipped_links[:LISTED_PATHS], "reused": opened.reused}


@tool(effect="writes", permission="edit", authorized_by=("gate:sandbox-copy",), audience="in_app",
      available=container.available)
def sandbox_run(sandbox_id: str, command: str, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS, network: bool = False) -> dict[str, Any]:
    """Run one shell command inside the sandbox's container, in /work (the copy). No confirmation.

    The container sees only the copy: it cannot touch the user's real files, and it has NO network
    unless the user approved sandbox_allow_network for this sandbox — then pass network=true (for
    installing dependencies). `command` runs with `sh -c`, so pipes and && work. Install packages
    INTO the copy so they persist between runs: `python -m venv .venv && .venv/bin/pip install -r
    requirements.txt`, `npm install`. The root filesystem is read-only; HOME is /tmp.
    At most 150 s per run. Returns {exit_code, output, truncated, timed_out, seconds}; long output
    keeps its beginning and a large tail.
    """
    session_id = _session()
    _caller_check()
    sandbox = copies.find(session_id, sandbox_id)
    if network and not sandbox.network:
        raise CodingSandboxError("codingSandboxErr_networkNotAllowed")
    timeout = max(1, min(int(timeout_seconds or DEFAULT_TIMEOUT_SECONDS), container.MAX_TIMEOUT_SECONDS))
    result = container.required().run(
        work=sandbox.work, log=sandbox.work.parent / f"run-{uuid.uuid4().hex}.log",
        image=sandbox.image, command=command, network=network, timeout=timeout,
    )
    return {"exit_code": result.exit_code, "output": result.output, "truncated": result.truncated,
            "timed_out": result.timed_out, "seconds": result.seconds, "network": network}


@tool(effect="reads", audience="in_app", available=container.available)
def sandbox_diff(sandbox_id: str, paths: list[str] | None = None) -> dict[str, Any]:
    """Read-only: what the sandbox copy changed compared with the real folder, as unified diffs.

    Each file has status (added / modified / deleted), `diff`, `binary`, and `conflict` — true when
    the real file was changed by someone else after the copy was made (sandbox_apply will not
    overwrite those). Dependency folders and .gitignore'd files are not listed. `paths` narrows it
    to some files.
    """
    session_id = _session()
    _caller_check()
    sandbox = copies.find(session_id, sandbox_id)
    found = changes.changes(sandbox, paths or ())
    return {"sandbox_id": sandbox.id, "source": sandbox.source,
            "files": [{key: value for key, value in change.as_dict().items() if key != "after"} for change in found]}


@tool(effect="confirms", audience="in_app", available=container.available)
def sandbox_apply(sandbox_id: str, paths: list[str] | None = None) -> dict[str, Any]:
    """Confirmation required: write the sandbox copy's changes back to the real folder.

    The card shows the user the whole diff; nothing is written until they approve. Files changed
    in the real folder since the copy was made are NOT overwritten, and files you change in the
    copy after the card opens are NOT applied — both are listed in the result. Run sandbox_diff
    and the tests first. Too many changes for one card: pass `paths` and apply in parts.
    """
    confirmation = open_card({
        "workspace_id": default_workspace_id(),
        "tool": "sandbox_apply",
        "requested_by": REQUESTED_BY.get(),
        "payload": {"sandbox_id": sandbox_id, "paths": paths or []},
    })
    return confirmation_reply(confirmation)


@tool(effect="confirms", audience="in_app", available=container.available)
def sandbox_allow_network(sandbox_id: str, reason: str) -> dict[str, Any]:
    """Confirmation required: let commands in this sandbox use the network (once per sandbox).

    Ask only when a command needs it — installing dependencies is the usual reason — and say why
    in `reason`; the user reads it on the card. After approval, pass network=true to sandbox_run.
    """
    confirmation = open_card({
        "workspace_id": default_workspace_id(),
        "tool": "sandbox_allow_network",
        "requested_by": REQUESTED_BY.get(),
        "payload": {"sandbox_id": sandbox_id, "reason": reason},
    })
    return confirmation_reply(confirmation)


@tool(effect="writes", permission="edit", authorized_by=("gate:sandbox-copy",), audience="in_app",
      available=container.available)
def sandbox_close(sandbox_id: str, discard_changes: bool = False) -> dict[str, Any]:
    """Delete the sandbox copy. The real folder is not touched.

    Refuses while the copy still has changes that were not applied, unless `discard_changes=true`
    — only pass that when the user does not want them.
    """
    session_id = _session()
    _caller_check()
    sandbox = copies.find(session_id, sandbox_id)
    pending = [change.path for change in changes.changes(sandbox)]
    if pending and not discard_changes:
        listed = ", ".join(pending[:LISTED_PATHS]) + (f" …(+{len(pending) - LISTED_PATHS})" if len(pending) > LISTED_PATHS else "")
        raise CodingSandboxError("codingSandboxErr_unappliedChanges", paths=listed)
    copies.close(session_id, sandbox_id)
    return {"sandbox_id": sandbox_id, "closed": True, "discarded": pending}
