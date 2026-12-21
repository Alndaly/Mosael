"""`check-film`:这一份 Mosael 画不画得了成片。真的起浏览器、画一帧,画得出来退出码是 0。

安装包的冒烟测试跑它(test/bundle.smoke.mjs):浏览器、导出页、Playwright 的驱动随包带齐了没有、签名之后还起不起得来,
只有真画一帧才知道。用户那头导不出片时也能用它看原因。
"""

from __future__ import annotations

import argparse
from typing import Any

from app.cli.connection import CliError


def register(sub: Any) -> None:
    parser = sub.add_parser("check-film", help="画一帧,看成片画不画得了 / draw one frame to see whether films can be exported")
    parser.set_defaults(handler=_check_film)


def _check_film(_args: argparse.Namespace) -> int:
    from app.media.film.page import check_film_page
    from app.media.film.work import RenderExecutionError

    try:
        print(f"film ok: {check_film_page()}")
    except RenderExecutionError as error:
        raise CliError(str(error)) from error
    return 0
