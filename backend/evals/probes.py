"""跑完之后量真实状态(`expect.state`):接口里有没有那句话、文件里有没有那一行、测试跑不跑得过。

智能体说「改好了」不算数,打分看的是东西真的变成了什么样 —— 记忆里那条「断言状态位要按东西在哪查」的同一个道理。
"""

from __future__ import annotations

import json
import subprocess

import httpx

from evals.case import ApiCheck, CommandCheck, FileCheck, StateCheck
from evals.scoring import Check
from evals.seeding import Seeded

COMMAND_TIMEOUT_SECONDS = 120


def probe(client: httpx.Client, seed: Seeded, check: StateCheck) -> Check:
    if isinstance(check, ApiCheck):
        path = seed.fill(check.api)
        response = client.get(path)
        if response.status_code >= 400:
            return Check(f"GET {check.api}", False, f"{response.status_code}: {response.text[:200]}")
        #: 比的是解出来的内容(中文不转义),不受服务端怎么编码 JSON 影响。
        text = json.dumps(response.json(), ensure_ascii=False)
        return _text_check(f"GET {check.api}", text, seed, check.contains, check.excludes)
    if isinstance(check, FileCheck):
        assert seed.folder is not None  # 用例校验时已保证(case._home_has_its_place)
        path = seed.folder / check.file
        if not path.is_file():
            return Check(f"文件 {check.file}", False, "文件不在了")
        return _text_check(f"文件 {check.file}", path.read_text(encoding="utf-8", errors="replace"), seed,
                           check.contains, check.excludes)
    return _run(seed, check)


def _text_check(name: str, text: str, seed: Seeded, contains: str | None, excludes: str | None) -> Check:
    problems: list[str] = []
    if contains is not None and seed.fill(contains) not in text:
        problems.append(f"没有「{contains}」")
    if excludes is not None and seed.fill(excludes) in text:
        problems.append(f"还有「{excludes}」")
    label = " · ".join(part for part in (
        f"有「{contains}」" if contains is not None else "", f"没有「{excludes}」" if excludes is not None else "",
    ) if part)
    return Check(f"{name} {label}".strip(), not problems, ";".join(problems))


def _run(seed: Seeded, check: CommandCheck) -> Check:
    assert seed.folder is not None
    name = "跑 " + " ".join(check.command)
    try:
        done = subprocess.run(  # noqa: S603 —— 命令写在用例里,由维护者审过;不经 shell
            check.command, cwd=seed.folder, capture_output=True, text=True, timeout=COMMAND_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return Check(name, False, str(exc))
    if done.returncode == 0:
        return Check(name, True)
    tail = (done.stderr or done.stdout).strip().splitlines()[-5:]
    return Check(name, False, f"退出码 {done.returncode}:" + " / ".join(tail))
