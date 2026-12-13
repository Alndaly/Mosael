"""命令行连哪台后端、拿哪把钥匙(ADR 0125 决定 5)。

- **后端在哪**:`--url`,否则 `MOSAEL_BACKEND_URL`,否则 `http://127.0.0.1:${MOSAEL_BACKEND_PORT:-8800}` —— 和桌面壳
  (electron/main.cjs)同一套变量,桌面版起的后端不用另配;
- **钥匙**:`MOSAEL_TOKEN`,一个外部应用的令牌(设置 → 外部应用)。**只从环境变量取**,不收命令行参数:参数会出现在
  进程列表和 shell 历史里。

命令行是后端的**客户端**:它不碰数据目录、不起智能体,只经 HTTP 和正在跑的那个后端说话 —— 对话在 Mosael 里看得见、
确认卡照 Mosael 的规矩开,和外部宿主经 MCP 调是同一回事。
"""

from __future__ import annotations

import os
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from app.core.i18n import tr

TOKEN_ENV = "MOSAEL_TOKEN"
URL_ENV = "MOSAEL_BACKEND_URL"
PORT_ENV = "MOSAEL_BACKEND_PORT"
DEFAULT_PORT = "8800"
#: 一次普通请求等多久(事件流不受它限:流要开多久就开多久)。
REQUEST_TIMEOUT = 30.0


class CliError(Exception):
    """命令行该停下、给人一句话的情况(连不上、钥匙不认、作用域不够……)。`exit_code` 是进程的退出码。"""

    def __init__(self, message: str, exit_code: int = 1) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class Connection:
    base_url: str
    token: str

    @classmethod
    def from_env(cls, url: str | None = None) -> Connection:
        token = os.environ.get(TOKEN_ENV, "").strip()
        if not token:
            raise CliError(tr("cliErr_noToken", env=TOKEN_ENV), exit_code=2)
        base = url or os.environ.get(URL_ENV) or f"http://127.0.0.1:{os.environ.get(PORT_ENV) or DEFAULT_PORT}"
        return cls(base_url=base.rstrip("/"), token=token)

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def get(self, path: str, **params: Any) -> Any:
        return self._call("GET", path, params=params or None)

    def post(self, path: str, body: dict[str, Any] | None = None) -> Any:
        return self._call("POST", path, json=body)

    @contextmanager
    def stream(self, path: str) -> Generator[Iterator[str]]:
        """开一条 SSE,逐行给出。读不设超时:一轮要等出图、出视频,中间可能很久没有新的一帧。"""
        timeout = httpx.Timeout(REQUEST_TIMEOUT, read=None)
        try:
            with httpx.stream("GET", self.base_url + path, headers=self.headers, timeout=timeout, trust_env=False) as response:
                _raise_for(response, read=True)
                yield response.iter_lines()
        except httpx.TransportError as exc:
            raise CliError(tr("cliErr_unreachable", url=self.base_url, error=str(exc))) from exc

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = httpx.request(
                method, self.base_url + path, headers=self.headers, timeout=REQUEST_TIMEOUT, trust_env=False, **kwargs
            )
        except httpx.TransportError as exc:
            raise CliError(tr("cliErr_unreachable", url=self.base_url, error=str(exc))) from exc
        _raise_for(response)
        return response.json() if response.content else None


class RefusedError(CliError):
    """后端拒了这一下(403 / 409 / 422):话是后端说的,原样转给人。"""


def _raise_for(response: httpx.Response, *, read: bool = False) -> None:
    if response.status_code < 400:
        return
    if read:
        response.read()
    if response.status_code == 401:
        raise CliError(tr("cliErr_tokenRefused", env=TOKEN_ENV), exit_code=2)
    raise RefusedError(_detail(response) or f"HTTP {response.status_code}")


def _detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:300]
    detail = body.get("detail") if isinstance(body, dict) else None
    return detail if isinstance(detail, str) else str(detail or "")
