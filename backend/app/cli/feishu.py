"""`feishu-worker <bot_id>`:一条飞书长连接(内部使用:后端为每个机器人起一个)。

**打包后的后端里没有 `app` 这个包可 import**(它是冻结二进制),所以长连接子进程不能走 `python -m app.integrations.feishu.worker`:
那条命令在打包版里是 `ModuleNotFoundError: app.integrations`,进程秒退、设置页写着「长连接进程退出(code 2)」(2026-10-23 真机)。
改成用同一个二进制 + 这条命令起,开发版和打包版走同一条路。
"""

from __future__ import annotations

import argparse


def register(sub: argparse._SubParsersAction) -> None:
    worker = sub.add_parser(
        "feishu-worker",
        help="跑一条飞书长连接(内部使用:后端为每个机器人起一个) / run one Feishu long connection (internal)",
        description="由后端按机器人拉起的长连接子进程入口;凭据从 stdin 读,不经过命令行。",
    )
    worker.add_argument("bot_id", help="机器人 id / the bot id")
    worker.set_defaults(handler=_feishu_worker)


def _feishu_worker(args: argparse.Namespace) -> int:
    """跑一条长连接,直到 stdin 关掉(主进程退出)或进程被杀。"""
    from app.integrations.feishu.worker import main as run_worker

    run_worker(args.bot_id)
    return 0
