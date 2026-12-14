"""编码沙箱(ADR 0126 决定 5):副本、diff、落回、容器接线、闸。

  · 拷:项目的 .gitignore(每一层)和缺省规则(依赖、虚拟环境、缓存、.git)跳过,符号链接不拷;同一个目录开两次是同一个副本;
  · diff:按基线比,容器里装出来的依赖不进 diff;真目录里拷出来之后又被改过的标冲突;
  · 落回:冲突的不覆盖、开卡之后副本里又改过的不落,落了的换基线;
  · 经工具:副本对文件工具免卡、别的对话够不着;命令在容器里跑(这里换成在副本目录里直接跑的替身 —— 验的是接线,
    隔离是 Docker 的事)、联网要先批;落回是一张 `edit` 卡,卡上是整份 diff,批了才写;关副本时没落回的改动要明说不要;
    删会话连副本一起删;没有容器运行时这组工具不进清单。
"""

from __future__ import annotations

import os
import subprocess
import uuid
from pathlib import Path

import pytest

from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import User
from app.domain.agent.tools import catalog, manifest
from app.domain.coding_sandbox import changes, container, copies
from app.domain.coding_sandbox.errors import CodingSandboxError, SandboxMissing
from tests.util import fresh_client

SANDBOX_TOOLS = {"sandbox_open", "sandbox_run", "sandbox_diff", "sandbox_apply", "sandbox_allow_network", "sandbox_close"}


class _LocalRuntime:
    """容器的替身:在副本目录里直接 `sh -c`。记下每次要没要网络、用的哪个镜像。"""

    name = "local-stand-in"

    def __init__(self) -> None:
        self.runs: list[dict] = []
        self.images: list[str] = []

    def available(self) -> bool:
        return True

    def ensure_image(self, image: str) -> None:
        self.images.append(image)

    def run(self, *, work: Path, log: Path, image: str, command: str, network: bool, timeout: float) -> container.RunResult:
        self.runs.append({"image": image, "command": command, "network": network})
        with log.open("wb") as sink:
            done = subprocess.run(["sh", "-c", command], cwd=work, stdout=sink, stderr=subprocess.STDOUT, timeout=timeout)
        output, truncated = container.read_log(log)
        return container.RunResult(exit_code=done.returncode, output=output, truncated=truncated, timed_out=False, seconds=0.1)


@pytest.fixture
def runtime(monkeypatch) -> _LocalRuntime:
    fake = _LocalRuntime()
    monkeypatch.setattr(container, "_RUNTIMES", (fake,))
    container.forget()
    yield fake
    container.forget()


@pytest.fixture
def sid() -> str:
    """一段对话的 id(数据目录是整套测试共用的,每条用例各用各的)。"""
    return uuid.uuid4().hex


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "proj").resolve()
    (root / "src" / "gen").mkdir(parents=True)
    (root / "src" / "app.py").write_text("def add(a, b):\n    return a - b\n")
    (root / "src" / "gen" / "out.txt").write_text("generated\n")
    (root / "src" / ".gitignore").write_text("gen/\n")
    (root / ".gitignore").write_text("*.log\n")
    (root / "debug.log").write_text("noise\n")
    (root / "README.md").write_text("# proj\n")
    (root / "node_modules" / "left").mkdir(parents=True)
    (root / "node_modules" / "left" / "index.js").write_text("x\n")
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n")
    (root / "run.sh").write_text("#!/bin/sh\necho ok\n")
    (root / "run.sh").chmod(0o755)
    (root / "outside-link").symlink_to(tmp_path)
    return root


# —— 拷 ——————————————————————————————————————————————————————————————————————————————


def test_拷的是项目自己的文件_忽略规则逐层认_链接不拷(sid: str, project: Path) -> None:
    opened = copies.open_copy(sid, project, image="python:3.14-slim")
    work = opened.sandbox.work
    copied = sorted(rel for rel, _ in copies.project_files(work))
    assert copied == [".gitignore", "README.md", "run.sh", "src/.gitignore", "src/app.py"]
    assert sorted(opened.sandbox.baseline) == copied
    assert opened.skipped_links == ["outside-link"]
    assert (work / "run.sh").stat().st_mode & 0o111, "可执行位跟着拷"
    assert not opened.reused

    again = copies.open_copy(sid, project, image="python:3.14-slim")
    assert again.reused and again.sandbox.id == opened.sandbox.id, "同一个目录开第二次交回同一个副本"
    assert copies.work_roots(sid) == [work.resolve()]
    assert copies.work_roots(uuid.uuid4().hex) == [], "别的对话看不到"


def test_太大的目录不拷(sid: str, project: Path, monkeypatch) -> None:
    monkeypatch.setattr(copies, "MAX_COPY_FILES", 2)
    with pytest.raises(CodingSandboxError) as caught:
        copies.open_copy(sid, project, image="i")
    assert caught.value.key == "codingSandboxErr_tooLarge"
    assert copies.for_session(sid) == []


# —— diff 与落回 ————————————————————————————————————————————————————————————————————————


def test_diff_按基线比_依赖不进_真目录又改过的标冲突(sid: str, project: Path) -> None:
    sandbox = copies.open_copy(sid, project, image="i").sandbox
    work = sandbox.work
    (work / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
    (work / "src" / "new.py").write_text("NEW = 1\n")
    (work / "README.md").unlink()
    (work / "node_modules" / "big").mkdir(parents=True)
    (work / "node_modules" / "big" / "index.js").write_text("installed\n")
    (work / ".venv" / "bin").mkdir(parents=True)
    (work / ".venv" / "bin" / "python").write_text("venv\n")
    (project / "README.md").write_text("# proj, edited by the user meanwhile\n")

    found = {change.path: change for change in changes.changes(sandbox)}
    assert {path: change.status for path, change in found.items()} == {
        "README.md": "deleted", "src/app.py": "modified", "src/new.py": "added",
    }
    assert "-    return a - b\n+    return a + b\n" in found["src/app.py"].diff
    assert found["src/new.py"].diff.startswith("--- /dev/null\n+++ b/src/new.py\n")
    assert found["README.md"].conflict and not found["src/app.py"].conflict
    assert [change.path for change in changes.changes(sandbox, ["src/app.py"])] == ["src/app.py"]
    with pytest.raises(CodingSandboxError) as caught:
        changes.changes(sandbox, ["run.sh"])
    assert caught.value.key == "codingSandboxErr_unchangedPaths"


def test_落回_冲突不覆盖_开卡之后又改过的不落_落了的换基线(sid: str, project: Path) -> None:
    sandbox = copies.open_copy(sid, project, image="i").sandbox
    work = sandbox.work
    (work / "src" / "app.py").write_text("def add(a, b):\n    return a + b\n")
    (work / "src" / "new.py").write_text("NEW = 1\n")
    (work / "README.md").write_text("# proj from the sandbox\n")
    (work / "run.sh").unlink()
    card = {change.path: change.after for change in changes.changes(sandbox)}
    (project / "README.md").write_text("# edited by the user meanwhile\n")
    (work / "src" / "new.py").write_text("NEW = 2  # after the card opened\n")

    landing = changes.land(sandbox, card)
    assert landing.applied == ["run.sh", "src/app.py"]
    assert landing.conflicts == ["README.md"] and landing.changed_since_card == ["src/new.py"]
    assert (project / "src" / "app.py").read_text().endswith("return a + b\n")
    assert not (project / "run.sh").exists() and not (project / "src" / "new.py").exists()
    assert (project / "README.md").read_text() == "# edited by the user meanwhile\n", "人的改动不被覆盖"

    settled = copies.settle(sid, sandbox.id, landing.landed)
    assert sorted(change.path for change in changes.changes(settled)) == ["README.md", "src/new.py"], "落了的不再列"


def test_经符号链接写到项目外面的不写(sid: str, project: Path, tmp_path: Path) -> None:
    sandbox = copies.open_copy(sid, project, image="i").sandbox
    (sandbox.work / "outside-link").mkdir()
    (sandbox.work / "outside-link" / "planted.txt").write_text("x\n")
    card = {change.path: change.after for change in changes.changes(sandbox)}
    assert list(card) == ["outside-link/planted.txt"]
    with pytest.raises(CodingSandboxError) as caught:
        changes.land(sandbox, card)
    assert caught.value.key == "codingSandboxErr_escapes"
    assert not (tmp_path / "planted.txt").exists()


# —— 经工具 ————————————————————————————————————————————————————————————————————————————


@pytest.fixture
def trusted_home(tmp_path: Path, monkeypatch, project: Path) -> Path:
    """部署管理员的默认信任目录在家目录下:把家目录换成临时目录,项目搬进去。"""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    folder = (tmp_path / "home" / "Documents" / "Mosael").resolve()
    folder.mkdir(parents=True)
    moved = folder / "proj"
    project.rename(moved)
    return moved


class _Agent:
    """一段对话:人用 `human` 批卡,智能体带着这段对话的凭据调工具。"""

    def __init__(self) -> None:
        self.human = fresh_client()
        workspace = self.human.post("/api/workspaces", json={"name": "W"}).json()["id"]
        self.workspace = workspace
        self.session = self.new_session()
        self.token = self.token_for(self.session)

    def new_session(self) -> str:
        return self.human.post("/api/agent/sessions",
                               json={"home": {"kind": "studio"}, "workspace_id": self.workspace, "title": "T"}).json()["id"]

    def token_for(self, session: str) -> str:
        with SessionLocal() as db:
            user = db.query(User).filter(User.username == "tester").one()
            return mint_service_session(db, user.id, agent_session_id=session)

    def call(self, name: str, *, token: str | None = None, **arguments) -> dict:
        response = self.human.post(f"/api/agent/tools/{name}", json={"arguments": arguments},
                                   headers={"Authorization": f"Bearer {token or self.token}"})
        assert response.status_code == 200, response.text
        return response.json()

    def approve(self, card: dict) -> dict:
        approved = self.human.post(f"/api/confirmations/{card['confirmation_id']}/approve", json={})
        assert approved.status_code == 200, approved.text
        return approved.json()


def test_一整趟_开副本_容器里跑_免卡改文件_一张卡落回(trusted_home: Path, runtime: _LocalRuntime) -> None:
    agent = _Agent()
    opened = agent.call("sandbox_open", path=str(trusted_home))["result"]
    work = Path(opened["work"])
    assert opened["image"] == "python:3.14-slim" and runtime.images == ["python:3.14-slim"]
    assert opened["files"] == 5 and opened["reused"] is False

    ran = agent.call("sandbox_run", sandbox_id=opened["sandbox_id"], command="echo built > build.txt && cat build.txt")["result"]
    assert (ran["exit_code"], ran["output"], ran["network"]) == (0, "built\n", False)
    assert (work / "build.txt").read_text() == "built\n" and not (trusted_home / "build.txt").exists()

    edited = agent.call("host_edit_file", path=str(work / "src" / "app.py"), edits=[{"old": "a - b", "new": "a + b"}])
    assert "error" not in edited, edited
    assert "a + b" in agent.call("host_read_file", path=str(work / "src" / "app.py"))["result"]["text"]
    listed = agent.call("host_trusted_dirs")["result"]
    assert listed["sandboxes"] == [{"sandbox_id": opened["sandbox_id"], "work": str(work), "source": str(trusted_home)}]

    diff = agent.call("sandbox_diff", sandbox_id=opened["sandbox_id"])["result"]
    assert [(one["path"], one["status"]) for one in diff["files"]] == [("build.txt", "added"), ("src/app.py", "modified")]

    card = agent.call("sandbox_apply", sandbox_id=opened["sandbox_id"], paths=["src/app.py"])["result"]
    assert card["status"] == "pending" and card["permission"] == "edit"
    assert (trusted_home / "src" / "app.py").read_text().endswith("a - b\n"), "批之前不写"
    pending = agent.human.get(f"/api/confirmations?workspace_id={agent.workspace}&status=pending").json()
    files = next(one for one in pending if one["id"] == card["confirmation_id"])["payload"]["_files"]
    assert [one["path"] for one in files] == ["src/app.py"] and "+    return a + b" in files[0]["diff"], "卡上是整份 diff"

    executed = agent.approve(card)
    assert executed["status"] == "executed", executed
    assert executed["result"]["applied"] == ["src/app.py"]
    assert (trusted_home / "src" / "app.py").read_text().endswith("a + b\n")
    remaining = agent.call("sandbox_diff", sandbox_id=opened["sandbox_id"])["result"]["files"]
    assert [one["path"] for one in remaining] == ["build.txt"]

    refused = agent.call("sandbox_close", sandbox_id=opened["sandbox_id"])
    assert "build.txt" in refused["error"], "没落回的改动要明说不要"
    closed = agent.call("sandbox_close", sandbox_id=opened["sandbox_id"], discard_changes=True)["result"]
    assert closed["discarded"] == ["build.txt"] and not work.exists()


def test_联网要先批_一个副本批一次(trusted_home: Path, runtime: _LocalRuntime) -> None:
    agent = _Agent()
    sandbox_id = agent.call("sandbox_open", path=str(trusted_home))["result"]["sandbox_id"]
    refused = agent.call("sandbox_run", sandbox_id=sandbox_id, command="true", network=True)
    assert "sandbox_allow_network" in refused["error"] and runtime.runs == []

    card = agent.call("sandbox_allow_network", sandbox_id=sandbox_id, reason="pip install -r requirements.txt")["result"]
    assert card["permission"] == "external" and "pip install" in card["summary"]
    assert agent.approve(card)["status"] == "executed"
    agent.call("sandbox_run", sandbox_id=sandbox_id, command="true", network=True)
    agent.call("sandbox_run", sandbox_id=sandbox_id, command="true")
    assert [run["network"] for run in runtime.runs] == [True, False], "批过之后要网才给网,不要的照样断网"
    assert "error" in agent.call("sandbox_allow_network", sandbox_id=sandbox_id, reason="again")


def test_别的对话够不着这个副本_删会话连副本一起删(trusted_home: Path, runtime: _LocalRuntime) -> None:
    agent = _Agent()
    opened = agent.call("sandbox_open", path=str(trusted_home))["result"]
    other = agent.token_for(agent.new_session())

    assert "error" in agent.call("sandbox_run", token=other, sandbox_id=opened["sandbox_id"], command="true")
    assert "error" in agent.call("host_read_file", token=other, path=f"{opened['work']}/src/app.py")
    assert "error" in agent.call("sandbox_apply", token=other, sandbox_id=opened["sandbox_id"])
    with pytest.raises(SandboxMissing):
        copies.find("no-such-session", opened["sandbox_id"])

    assert agent.human.delete(f"/api/agent/sessions/{agent.session}").status_code in (200, 204)
    assert not Path(opened["work"]).exists()


def test_没有容器运行时_这组工具不进清单(monkeypatch) -> None:
    class _Missing:
        name = "missing"

        def available(self) -> bool:
            return False

    monkeypatch.setattr(container, "_RUNTIMES", (_Missing(),))
    container.forget()
    try:
        names = {spec.name for spec in manifest.builtin_specs(None, None, None)}
        assert not names & SANDBOX_TOOLS
        assert {"host_edit_file", "host_run_command"} <= names, "智能体照旧在信任目录里直接改"
    finally:
        container.forget()


_FAKE_DOCKER = """#!/bin/sh
printf '%s\\n' "$*" >> "{calls}"
case "$1" in
  info) echo linux ;;
  image) exit 1 ;;
  pull) [ "$3" = "broken:tag" ] && {{ echo "Pulling..." ; echo "Error response from daemon: manifest unknown" >&2 ; exit 1 ; }} ; exit 0 ;;
  start) echo "hello from /work" ; exit 3 ;;
esac
exit 0
"""


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="假的 docker 是一段 sh 脚本")
def test_真的Docker运行时_按约定的参数调docker_收得到输出和退出码(tmp_path: Path, monkeypatch) -> None:
    """CI 测的是替身;这一条让 `DockerRuntime` 自己的代码在每台机器上都跑一遍 —— PATH 上放一个假的 `docker`,
    记下每一次被怎么调。第 8 步第一次推上去,有 Docker 的 CI 上 `docker info` 的输出没被收下(`stdout` 是 None),
    清单一构建就崩;本机没开 Docker 走不到那一行。"""
    calls = tmp_path / "calls.txt"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "docker"
    fake.write_text(_FAKE_DOCKER.format(calls=calls))
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    work = tmp_path / "work"
    work.mkdir()

    docker = container.DockerRuntime()
    assert docker.available()
    docker.ensure_image("python:3.14-slim")
    with pytest.raises(CodingSandboxError) as failed:
        docker.ensure_image("broken:tag")
    assert "manifest unknown" in str(failed.value.params.get("detail")), "报的是说明原因的那一行,不是最后一行"
    result = docker.run(work=work, log=tmp_path / "run.log", image="python:3.14-slim", command="pytest -q",
                        network=False, timeout=30)

    assert (result.exit_code, result.output.strip(), result.timed_out) == (3, "hello from /work", False)
    assert not (tmp_path / "run.log").exists(), "输出读完就删"
    lines = calls.read_text().splitlines()
    assert lines[:3] == ["info --format {{.OSType}}", "image inspect --format {{.Id}} python:3.14-slim", "pull --quiet python:3.14-slim"]
    create = next(line for line in lines if line.startswith("create "))
    for expected in ("--pull=never", "--network none", "--read-only", f"type=bind,source={work},target=/work",
                     f"--user {os.getuid()}:{os.getgid()}", "--cap-drop ALL", "no-new-privileges", "python:3.14-slim sh -c pytest -q"):
        assert expected in create, expected
    name = create.split("--name ", 1)[1].split()[0]
    assert lines[-2:] == [f"start --attach {name}", f"rm --force {name}"], "跑完按名字删容器"


def test_这组工具的声明() -> None:
    declared = {name: catalog.get(name) for name in SANDBOX_TOOLS}
    assert all(one is not None and one.audience == "in_app" and one.available is container.available for one in declared.values())
    assert {name for name, one in declared.items() if one.effect == "confirms"} == {"sandbox_apply", "sandbox_allow_network"}
    assert declared["sandbox_diff"].effect == "reads"
    assert declared["sandbox_run"].authorized_by == ("gate:sandbox-copy",)
