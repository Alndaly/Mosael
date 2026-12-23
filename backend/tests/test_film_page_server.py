"""给导出页开的本机服务(media/film/page.serve_film):浏览器怎么连它都不能卡住、不能缺文件。"""

from __future__ import annotations

import http.client
import socket
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from app.media.film.page import _FILES, serve_film
from app.media.film.work import RenderExecutionError

PAGE = b"<!doctype html>"
FOOTAGE = bytes(range(256)) * 40


class _Served:
    def __init__(self, address: str, receive: list) -> None:
        self.host = urlsplit(address).netloc
        self.receive = receive

    def ask(self, method: str, path: str, body: bytes | None = None, **headers: str) -> tuple[int, bytes, dict[str, str]]:
        connection = http.client.HTTPConnection(self.host, timeout=5)
        try:
            connection.request(method, path, body, headers)
            answer = connection.getresponse()
            return answer.status, answer.read(), dict(answer.getheaders())
        finally:
            connection.close()


@pytest.fixture
def served(tmp_path: Path) -> Iterator[_Served]:
    (tmp_path / "page.html").write_bytes(PAGE)
    (tmp_path / "footage.mp4").write_bytes(FOOTAGE)
    receive: list = []
    with serve_film(tmp_path, [tmp_path / "footage.mp4"], receive) as address:
        yield _Served(address, receive)


def _file(number: int) -> str:
    return f"{_FILES}{number}"


def test_connections_that_say_nothing_do_not_hold_up_the_page(served: _Served) -> None:
    """Chromium 会先开几条连接备着不说话。单线程的服务接到它就一直等,页面永远加载不完。"""
    host, port = served.host.split(":")
    idle = [socket.create_connection((host, int(port))) for _ in range(12)]
    try:
        assert served.ask("GET", "/page.html")[:2] == (200, PAGE)
    finally:
        for one in idle:
            one.close()


def test_many_requests_at_once_all_get_their_file(served: _Served) -> None:
    with ThreadPoolExecutor(64) as pool:
        answers = list(pool.map(lambda _: served.ask("GET", "/page.html")[:2], range(200)))
    assert answers == [(200, PAGE)] * 200


def test_footage_is_read_in_ranges(served: _Served) -> None:
    status, body, headers = served.ask("GET", _file(0), Range="bytes=100-299")
    assert (status, body) == (206, FOOTAGE[100:300])
    assert headers["Content-Range"] == f"bytes 100-299/{len(FOOTAGE)}"
    assert served.ask("GET", _file(0), Range=f"bytes=10200-{10**9}")[:2] == (206, FOOTAGE[10200:]), "要过头就给到末尾"
    assert served.ask("GET", _file(0), Range=f"bytes={len(FOOTAGE)}-{len(FOOTAGE) + 9}")[0] == 416
    assert served.ask("GET", _file(0))[:2] == (200, FOOTAGE)


def test_pictures_go_to_whoever_is_receiving_now(served: _Served) -> None:
    got: list[tuple[bytes, int]] = []
    served.receive.append(lambda stream, length, frames: got.append((stream.read(length), frames)))
    assert served.ask("POST", "/", b"picture", **{"X-Frames": "12"})[0] == 204
    assert got == [(b"picture", 12)]


def test_the_page_is_told_when_nobody_wants_pictures_any_more(served: _Served) -> None:
    """取消了、编码器退了:答 410,页面就不再画。"""
    assert served.ask("POST", "/", b"picture", **{"X-Frames": "1"})[0] == 410

    def gone(*_: object) -> None:
        raise RenderExecutionError("renderErr_drawingFailed", reason="")

    served.receive.append(gone)
    assert served.ask("POST", "/", b"picture", **{"X-Frames": "1"})[0] == 410


def test_browser_can_seek_to_an_open_ended_range(served: _Served) -> None:
    """原生 video 在拖拽时会只给出起点。"""
    status, body, headers = served.ask("GET", _file(0), Range="bytes=10000-")
    assert (status, body) == (206, FOOTAGE[10000:])
    assert headers["Content-Range"] == f"bytes 10000-{len(FOOTAGE)-1}/{len(FOOTAGE)}"
    assert served.ask("GET", _file(0), Range="bytes=200-100")[:2] == (416, b"")
