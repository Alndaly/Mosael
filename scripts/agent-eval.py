#!/usr/bin/env python3
"""智能体评测:用真模型把 `backend/evals/cases/` 里的用例跑一遍,出一份报告(ADR 0126 决定 3)。

**要花钱、不进 CI**,本机手动或发版前跑。数据目录里要有一个部署管理员和要测的那个连接 —— 一般就用
kimi-test 那份(`.claude/kimi-test/data`,里面有维护者授权过的 Kimi Code 登录)。

用法:
    python3 scripts/agent-eval.py --data-dir .claude/kimi-test/data --model "Kimi Code(实测):k3"
    python3 scripts/agent-eval.py ... --cases organize-assets coding     # 只跑这几条(id 或标签)
    python3 scripts/agent-eval.py ... --keep                              # 跑完不删工作区,进界面看它做了什么

`--model` 是「连接名或连接 id : 模型」。报告写到 `backend/evals/reports/<时间>-<模型>.md`(和同名 .json),
不进仓库。全部通过退出码 0,有没过的 1,没跑起来 2。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"


def _in_backend_venv() -> bool:
    return Path(sys.prefix).resolve() == (BACKEND / ".venv").resolve()


if not _in_backend_venv():
    #: 评测要用后端的代码和依赖(pydantic、Pillow、app 本身):换到后端的环境里重跑自己。
    #: 用 `--project` 而不是 `--directory`:后者会换当前目录,命令行上的相对路径(`--data-dir`)就指错了地方。
    os.execvp("uv", ["uv", "run", "--frozen", "--project", str(BACKEND), "python", str(Path(__file__).resolve()), *sys.argv[1:]])

sys.path.insert(0, str(BACKEND))

from evals.case import load_cases  # noqa: E402 —— 要先换到后端的环境
from evals.launch import LaunchError, isolated_backend, snapshot_data_dir  # noqa: E402
from evals.report import RunReport, render_json, render_markdown  # noqa: E402
from evals.runner import EvalRunner, Model  # noqa: E402

REPORTS = BACKEND / "evals" / "reports"


def main() -> int:
    args = _parse()
    cases = load_cases(args.cases or None)
    started = datetime.now()
    stamp = f"{started:%Y%m%d-%H%M%S}"
    slug = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in args.model.split(":")[-1])
    try:
        source = Path(args.data_dir)
        snapshot = snapshot_data_dir(source) if args.snapshot else nullcontext(source)
        with snapshot as data_dir, isolated_backend(
            data_dir, user=args.user, port=args.port, build_sidecar=not args.no_build,
            log_path=REPORTS / f"{stamp}-{slug}.backend.log",
        ) as backend, backend.client() as client:
            model = _resolve_model(client, args.model)
            runner = EvalRunner(client, model, run_id=stamp, keep=args.keep)
            results = []
            for case in cases:
                print(f"▶ {case.id} {case.title}", flush=True)
                result = runner.run(case)
                print(f"  {'✅ 通过' if result.passed else '❌ 没过'} · {result.wall_seconds:.0f}s", flush=True)
                results.append(result)
    except LaunchError as exc:
        print(f"没跑起来:{exc}", file=sys.stderr)
        return 2
    report = RunReport(
        model=args.model, commit=_commit(), started_at=started, results=results, auth_type=model.auth_type
    )
    markdown = REPORTS / f"{stamp}-{slug}.md"
    markdown.write_text(render_markdown(report), encoding="utf-8")
    markdown.with_suffix(".json").write_text(render_json(report), encoding="utf-8")
    print(f"\n通过 {report.passed} / {len(results)} · 报告:{markdown}")
    return 0 if report.passed == len(results) else 1


def _parse() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="用真模型跑智能体评测用例")
    parser.add_argument("--model", required=True, help="连接名或连接 id : 模型,例如 \"Kimi Code(实测):k3\"")
    parser.add_argument("--data-dir", required=True, help="隔离后端用的数据目录(要有部署管理员和那个连接)")
    parser.add_argument("--snapshot", action="store_true", help="把 --data-dir 做成一次性一致性快照再跑(数据目录正在被应用使用时推荐)")
    parser.add_argument("--cases", nargs="*", help="只跑这些用例(id 或标签)")
    parser.add_argument("--user", help="扮演哪个用户;缺省是数据目录里唯一的部署管理员")
    parser.add_argument("--port", type=int, help="后端端口;缺省挑一个空闲的")
    parser.add_argument("--keep", action="store_true", help="跑完不删工作区和临时目录")
    parser.add_argument("--no-build", action="store_true", help="不先构建 sidecar")
    return parser.parse_args()


def _resolve_model(client, spec: str) -> Model:
    """「连接:模型」—— 连接名里也可能有冒号,所以从左往右试每一个冒号,前半截对得上某个连接(名或 id)就是它。"""
    connections = client.get("/api/settings/providers").json()
    for index, char in enumerate(spec):
        if char != ":":
            continue
        head, model = spec[:index], spec[index + 1:]
        for connection in connections:
            if head in (connection["id"], connection["name"]) and model:
                return Model(
                    provider_profile_id=connection["id"], name=model,
                    auth_type=str(connection.get("auth_type") or "api_key"),
                )
    names = ", ".join(connection["name"] for connection in connections) or "(没有)"
    raise LaunchError(f"--model {spec!r} 对不上任何连接;这个数据目录里的连接:{names}")


def _commit() -> str:
    done = subprocess.run(["git", "-C", str(REPO), "describe", "--always", "--dirty"], capture_output=True, text=True, check=False)
    return done.stdout.strip() or "unknown"


if __name__ == "__main__":
    sys.exit(main())
