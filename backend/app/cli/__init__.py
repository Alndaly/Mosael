"""后端的命令行(ADR 0125 决定 5)。一个二进制、几条子命令,开发版和打包版走同一条路。

| 子命令 | 模块 | 是什么 |
| --- | --- | --- |
| `agent run "<任务>"` | `agent_run` | 把一件事交给 Mosael 的智能体,在终端里看它做;退出码就是结局 |
| `mcp` | `mcp_bridge` | MCP 的 stdio 入口:把 stdio 转发到后端的 `/mcp` |
| `reset-password <用户名>` | `admin` | 唯一的管理员忘了密码时兜底(直接改数据目录) |
| `feishu-worker <bot_id>` | `feishu` | 一条飞书长连接(内部:后端为每个机器人起一个) |
| `check-film` | `film` | 画一帧,看这一份 Mosael 画不画得了成片(安装包的冒烟测试跑它) |

前两条是**客户端**:经 HTTP 和正在跑的后端说话,钥匙是外部应用的令牌(`MOSAEL_TOKEN`,见 `connection`);
`reset-password`、`feishu-worker` 直接碰这台机器上的数据目录;`check-film` 什么都不碰。

用法:
  开发环境      cd backend && uv run python -m app.cli agent run "整理一下素材"
  打包后的应用  桌面版「设置 → 外部应用 → 安装命令行工具」放一个 `mosael` 到 PATH,它就是 `mosael-backend`:
               mosael agent run "整理一下素材"
               (也可以直接跑 <安装目录>/…/backend/mosael-backend/mosael-backend agent run …)

**碰数据目录的东西(数据库、智能体、飞书)在处理函数里才 import**:打包版每跑一次命令都要从头起一个进程,
`agent run` / `mcp` 用不着它们。
"""

from __future__ import annotations

import argparse
import os

from app.cli import admin, agent_run, feishu, film, mcp_bridge
from app.cli.connection import CliError
from app.core.i18n import normalize_locale, set_current_locale

#: 打包版的入口(run_backend)据它判断「这是一条命令,不是起服务」。
COMMANDS = frozenset({"agent", "mcp", "reset-password", "feishu-worker", "check-film"})


def main(argv: list[str] | None = None) -> int:
    set_current_locale(terminal_locale())
    parser = argparse.ArgumentParser(prog="mosael", description="Mosael 的命令行 / Mosael command line")
    sub = parser.add_subparsers(dest="command", required=True)
    for module in (agent_run, mcp_bridge, admin, feishu, film):
        module.register(sub)
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except CliError as exc:
        parser.exit(exc.exit_code, f"mosael: {exc}\n")


def terminal_locale() -> str:
    """终端的语言:`LC_ALL` / `LC_MESSAGES` / `LANG`(`zh_CN.UTF-8` 这种写法)归一成我们支持的那几种。"""
    raw = os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or ""
    return normalize_locale(raw.split(".", 1)[0].replace("_", "-"))
