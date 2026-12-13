"""在信任目录里写代码的两个工具(ADR 0125 决定 6):`host_grep` 按内容搜、`host_edit_file` 局部改。

  · 两种搜索引擎(ripgrep / 纯 Python)交出同一份结果 —— 同一棵树、同一组参数,逐条相等,截断时留下的也是同一批;
  · 两种引擎都不跟符号链接、跳过隐藏文件与二进制;
  · 局部改:依次替换,每段 `old` 恰好一处;任何一段不是,整次一个字都不写;
  · 两个工具都只认信任目录里的路径(和 host_write_file 同一道 `gate:trusted-paths`),都只给 Mosael 自己的智能体。
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from app.core.db import SessionLocal
from app.core.security import mint_service_session
from app.db.models import User
from app.domain import host_edits, host_grep
from app.domain.agent.tools import catalog
from tests.util import fresh_client

HAS_RG = shutil.which("rg") is not None


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = (tmp_path / "proj").resolve()
    (root / "src" / "deep").mkdir(parents=True)
    (root / "src" / "app.py").write_text("import os\n\ndef alpha():\n    return 1\n\ndef beta():\n    return alpha()\n")
    (root / "src" / "deep" / "util.py").write_text("# helper\ndef alpha_helper():\n    pass\n")
    (root / "src" / "notes.md").write_text("alpha in prose\n")
    (root / ".hidden.py").write_text("def alpha(): pass\n")
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("alpha\n")
    (root / "node_modules").mkdir()
    (root / "blob.bin").write_bytes(b"alpha\0\0\0binary")
    outside = tmp_path / "outside.py"
    outside.write_text("def alpha(): pass\n")
    (root / "src" / "link.py").symlink_to(outside)
    return root


def _key(match: dict) -> tuple[str, int]:
    return match["path"], match["line"]


# ── host_grep:两种引擎同一个答案 ────────────────────────────────


@pytest.mark.skipif(not HAS_RG, reason="这台机器没有 rg")
@pytest.mark.parametrize("glob", ["", "*.py", "src/deep/*"])
@pytest.mark.parametrize("context", [0, 2])
def test_both_engines_give_the_same_matches(tree: Path, glob: str, context: int) -> None:
    rg = host_grep.search(tree, r"alpha", glob=glob, context=context, engine="rg")
    py = host_grep.search(tree, r"alpha", glob=glob, context=context, engine="python")
    assert rg["matches"] == py["matches"]
    assert rg["matches"], "这组参数应该搜得到东西 —— 空对空等于什么都没验"


@pytest.mark.skipif(not HAS_RG, reason="这台机器没有 rg")
def test_truncation_keeps_the_same_first_matches(tree: Path) -> None:
    rg = host_grep.search(tree, r"alpha", max_results=2, engine="rg")
    py = host_grep.search(tree, r"alpha", max_results=2, engine="python")
    assert rg["truncated"] and py["truncated"]
    assert rg["matches"] == py["matches"]


@pytest.mark.parametrize("engine", ["python", pytest.param("rg", marks=pytest.mark.skipif(not HAS_RG, reason="无 rg"))])
def test_hidden_binary_and_symlinked_files_are_skipped(tree: Path, engine) -> None:
    found = {Path(m["path"]).name for m in host_grep.search(tree, "alpha", engine=engine)["matches"]}
    assert found == {"app.py", "util.py", "notes.md"}
    assert {"link.py", ".hidden.py", "config", "blob.bin"}.isdisjoint(found)


def test_context_lines_and_relative_paths(tree: Path) -> None:
    result = host_grep.search(tree, r"def beta", context=1, engine="python")
    [match] = result["matches"]
    assert match["relative_path"] == os.path.join("src", "app.py") and match["line"] == 6
    assert match["before"] == [""] and match["after"] == ["    return alpha()"]


def test_python_fallback_is_used_without_rg(tree: Path, monkeypatch) -> None:
    monkeypatch.setattr(host_grep.shutil, "which", lambda _name: None)
    assert host_grep.search(tree, "alpha")["engine"] == "python"


@pytest.mark.parametrize(
    ("pattern", "kwargs", "key"),
    [
        ("", {}, "hostGrepErr_emptyPattern"),
        ("(", {}, "hostGrepErr_badPattern"),
        ("a", {"context": 9}, "hostGrepErr_contextRange"),
    ],
)
def test_bad_searches_say_why(tree: Path, pattern: str, kwargs: dict, key: str) -> None:
    with pytest.raises(host_grep.HostGrepError) as caught:
        host_grep.search(tree, pattern, **kwargs)
    assert caught.value.key == key


# ── host_edit_file:全成或一个字都不写 ─────────────────────────────


def test_edits_apply_in_order_on_the_text_left_by_the_previous_one(tmp_path: Path) -> None:
    target = tmp_path / "a.py"
    target.write_text("x = 1\ny = 2\n")
    target.chmod(0o640)
    edits = host_edits.parse_edits([{"old": "x = 1", "new": "x = 10"}, {"old": "x = 10\ny", "new": "x = 10\nz"}])
    result = host_edits.edit_file(target, edits)
    assert target.read_text() == "x = 10\nz = 2\n"
    assert result == {"path": str(target), "edits": 2, "bytes": len("x = 10\nz = 2\n")}
    assert target.stat().st_mode & 0o777 == 0o640, "权限位照原文件"
    assert [p.name for p in tmp_path.iterdir()] == ["a.py"], "临时文件不留下"


@pytest.mark.parametrize(
    ("edits", "key"),
    [
        ([{"old": "x = 1", "new": "x = 2"}, {"old": "nowhere", "new": "?"}], "hostEditErr_notFound"),
        ([{"old": "x = 1", "new": "x = 2"}, {"old": "same", "new": "?"}], "hostEditErr_ambiguous"),
    ],
)
def test_one_bad_edit_writes_nothing(tmp_path: Path, edits: list, key: str) -> None:
    target = tmp_path / "a.py"
    original = "x = 1\nsame\nsame\n"
    target.write_text(original)
    with pytest.raises(host_edits.HostEditError) as caught:
        host_edits.edit_file(target, host_edits.parse_edits(edits))
    assert caught.value.key == key and caught.value.params["index"] == 2
    assert target.read_text() == original


@pytest.mark.parametrize(
    ("raw", "key"),
    [
        ([], "hostEditErr_noEdits"),
        ([{"old": "", "new": "a"}], "hostEditErr_emptyOld"),
        ([{"old": "a", "new": "a"}], "hostEditErr_noop"),
        ([{"old": "a"}], "hostEditErr_shape"),
        ([{"old": "a", "new": "b"}] * (host_edits.MAX_EDITS + 1), "hostEditErr_tooMany"),
    ],
)
def test_malformed_edits_are_refused_before_reading(raw: list, key: str) -> None:
    with pytest.raises(host_edits.HostEditError) as caught:
        host_edits.parse_edits(raw)
    assert caught.value.key == key


def test_non_utf8_and_binary_files_are_refused(tmp_path: Path) -> None:
    latin = tmp_path / "latin.txt"
    latin.write_bytes("café".encode("latin-1"))
    binary = tmp_path / "b.bin"
    binary.write_bytes(b"a\0b")
    edits = host_edits.parse_edits([{"old": "a", "new": "b"}])
    for path, key in ((latin, "hostEditErr_notUtf8"), (binary, "hostEditErr_binary")):
        with pytest.raises(host_edits.HostEditError) as caught:
            host_edits.edit_file(path, edits)
        assert caught.value.key == key


# ── 经工具调用:信任目录、对外清单 ──────────────────────────────


@pytest.fixture
def trusted_home(tmp_path: Path, monkeypatch) -> Path:
    """部署管理员的默认信任目录在家目录下:把家目录换成临时目录。"""
    monkeypatch.setenv("HOME", str(tmp_path))
    folder = (tmp_path / "Documents" / "Mosael").resolve()
    folder.mkdir(parents=True)
    return folder


def _agent_client():
    client = fresh_client()
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    session = client.post(
        "/api/agent/sessions", json={"home": {"kind": "studio"}, "workspace_id": workspace, "title": "T"}
    ).json()["id"]
    with SessionLocal() as db:
        user = db.query(User).filter(User.username == "tester").one()
        client.headers["Authorization"] = f"Bearer {mint_service_session(db, user.id, agent_session_id=session)}"
    return client


def _call(client, name: str, **arguments) -> dict:
    response = client.post(f"/api/agent/tools/{name}", json={"arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()


def test_the_tools_work_inside_a_trusted_folder_and_refuse_outside(trusted_home: Path, tmp_path: Path) -> None:
    client = _agent_client()
    source = trusted_home / "main.py"
    source.write_text("print('hi')\n")
    outside = tmp_path / "secret.py"
    outside.write_text("print('hi')\n")

    found = _call(client, "host_grep", path=str(trusted_home), pattern="print")["result"]
    assert [m["relative_path"] for m in found["matches"]] == ["main.py"]
    edited = _call(client, "host_edit_file", path=str(source), edits=[{"old": "'hi'", "new": "'bye'"}])["result"]
    assert edited["edits"] == 1 and source.read_text() == "print('bye')\n"

    assert "error" in _call(client, "host_grep", path=str(outside), pattern="print")
    assert "error" in _call(client, "host_edit_file", path=str(outside), edits=[{"old": "'hi'", "new": "'x'"}])
    assert outside.read_text() == "print('hi')\n"


def test_both_tools_are_declared_like_the_rest_of_the_family() -> None:
    grep, edit, write = catalog.get("host_grep"), catalog.get("host_edit_file"), catalog.get("host_write_file")
    assert grep is not None and edit is not None and write is not None
    assert grep.effect == "reads" and grep.audience == "in_app"
    assert (edit.effect, edit.permission, edit.authorized_by, edit.audience) == (
        write.effect, write.permission, write.authorized_by, write.audience,
    ) == ("writes", "external", ("gate:trusted-paths",), "in_app")
