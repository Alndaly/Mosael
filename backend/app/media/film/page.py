"""开着的那张导出页(frontend/film-export.html):起浏览器、给它取素材的地址、跟它说话。

一张页只能在开它的那条线程里用(Playwright 的同步接口就是这样);几条线程同时画就各开各的。
"""

from __future__ import annotations

import base64
import functools
import http.server
import re
import socketserver
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import asdict
from http import HTTPStatus
from pathlib import Path
from typing import IO, Any

from app.core.config import settings
from app.core.text import blame_line
from app.core.i18n import LocalizedError
from app.media import looks, text_looks
from app.media.film.footage import BROWSER_CODECS, Footage
from app.media.film.work import RenderExecutionError
from app.media.render_plan import OutputSettings, PictureSource, RenderPlan

#: 前端构建出的导出页(vite.config.ts 的一个入口)。
FILM_PAGE = "film-export.html"
#: 画文字用 HTML-in-canvas;解码、画布走显卡,没有显卡就退到软件;画面不等显示器的 60 赫兹。
_BROWSER_FLAGS = (
    "--force-color-profile=srgb", "--enable-features=CanvasDrawElement", "--enable-gpu", "--ignore-gpu-blocklist",
    "--enable-unsafe-swiftshader", "--disable-frame-rate-limit", "--disable-gpu-vsync", "--disable-lcd-text",
    "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
)
_FILES = "/film/files/"
_SINK = "/film/frames"
_READ_CHUNK = 1 << 22

#: 页面发回来的一批画面:字节,和到这一批为止一共画了几帧。
type Sink = Callable[[IO[bytes], int, int], None]


def find_frontend_dist() -> Path | None:
    """构建好的前端在哪儿(要有导出页)。MOSAEL_FRONTEND_DIST 说了算 —— 安装包由 Electron 那一侧给;否则是仓库里的构建产物。"""
    told = settings.frontend_dist
    candidates = [Path(told)] if told else []
    candidates.append(Path(__file__).resolve().parents[4] / "frontend" / "dist")
    return next((one for one in candidates if (one / FILM_PAGE).is_file()), None)


def ensure_film_can_be_drawn() -> None:
    """画不了成片(前端没构建、Chromium 没装)在建任务之前就说,别等跑起来才失败。"""
    if find_frontend_dist() is None:
        raise RenderExecutionError("renderErr_noFilmPage")
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        _launch(playwright).close()


def check_film_page() -> str:
    """真画一帧,说出是哪个浏览器画的。画不了就抛。"""
    empty = PictureSource(
        sequence={"width": 64, "height": 36, "reframe": {}, "subtitle_style": {}, "tracks": []}, assets={}, luts={}, fonts={},
    )
    plan = RenderPlan(
        sequence_id="check", sequence_revision=0, timeline_duration=1.0, output=OutputSettings(width=64, height=36, fps=25.0),
        picture=empty, sounds=(), ai_labels=(),
    )
    with open_film_page() as page:
        page.load(plan, {}, Path)
        page.still(0.0, "image/png")
        return page.browser


def _launch(playwright: Any) -> Any:
    from playwright.sync_api import Error

    try:
        return playwright.chromium.launch(args=list(_BROWSER_FLAGS))
    except Error as error:
        raise RenderExecutionError("renderErr_noBrowser", stderr_tail=error.message) from error


class FilmPage:
    """一张开着的导出页。"""

    def __init__(self, page: Any, files: list[Path], receive: list[Sink]) -> None:
        self._page = page
        self._files = files
        self._receive = receive

    @property
    def browser(self) -> str:
        return f"Chromium {self._page.context.browser.version}"

    def load(self, plan: RenderPlan, footage: dict[str, Footage], resolve: Callable[[str], Path]) -> None:
        """把这条时间线装进去。"""
        picture = plan.picture
        shared: dict[Path, str] = {}

        def address(file: Path) -> str:
            if file not in shared:
                self._files.append(file)
                shared[file] = f"{_FILES}{len(self._files) - 1}"
            return shared[file]

        self._ask("film => window.mosaelFilm.load(film)", {
            "sequence": picture.sequence,
            "assets": [{"id": asset_id, "kind": asset.kind} for asset_id, asset in picture.assets.items()],
            "looks": looks.catalog().view(), "text": text_looks.catalog_view(),
            "output": _film_size(plan),
            "aiLabels": [asdict(label) for label in plan.ai_labels],
            "footage": {clip: {"url": address(one.file), "startsAt": one.starts_at, "matted": one.matted} for clip, one in footage.items()},
            "luts": {lut: address(resolve(key)) for lut, key in picture.luts.items()},
            "fonts": [{"family": family, "url": address(resolve(key))} for family, key in picture.fonts.items()],
        })

    def decodable(self, codecs: list[str]) -> list[str]:
        return self._ask("codecs => window.mosaelFilm.decodable(codecs)", codecs)

    def frame_format(self, quantizer: int | None) -> str:
        """协商并锁定这一段的传输方式。有 QP 时要求可直接封装的 H.264,否则传中间码流或像素。"""
        return self._ask("qp => window.mosaelFilm.frameFormat(qp)", quantizer)

    def render(self, first: int, last: int, sink: Sink) -> None:
        """画 [first, last) 这些帧,一批批交给 `sink`。"""
        self._receive.append(sink)
        try:
            self._ask("([first, last, address]) => window.mosaelFilm.render(first, last, address)", [first, last, _SINK])
        finally:
            self._receive.pop()

    def still(self, at: float, mime_type: str) -> bytes:
        return picture_bytes(self._ask("([at, type]) => window.mosaelFilm.still(at, type)", [at, mime_type]))

    def measure(self, times: list[float], sizes: dict[str, tuple[int, int]]) -> dict[str, Any]:
        """这几个时刻画面上的每一块落在哪儿(前端 filmMeasure 的 FilmLayout)。`sizes` 是素材 id → 看上去多大。"""
        return self._ask("([times, sizes]) => window.mosaelFilm.measure(times, sizes)", [times, sizes])

    def _ask(self, script: str, argument: Any) -> Any:
        from playwright.sync_api import Error

        try:
            return self._page.evaluate(script, argument)
        except Error as error:
            raise RenderExecutionError("renderErr_drawingFailed", reason=blame_line(error.message, fallback=error.message), stderr_tail=error.message) from error


@contextmanager
def open_film_page() -> Generator[FilmPage]:
    """起浏览器、打开导出页。出来时全收掉。"""
    from playwright.sync_api import sync_playwright

    dist = find_frontend_dist()
    if dist is None:
        raise RenderExecutionError("renderErr_noFilmPage")
    files: list[Path] = []
    receive: list[Sink] = []
    with serve_film(dist, files, receive) as address, sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            page = browser.new_page(device_scale_factor=1)
            page.goto(f"{address}/{FILM_PAGE}", wait_until="load")
            page.wait_for_function("() => window.mosaelFilm !== undefined")
            yield FilmPage(page, files, receive)
        finally:
            browser.close()


@contextmanager
def serve_film(dist: Path, files: list[Path], receive: list[Sink]) -> Generator[str]:
    """给导出页开的本机服务,交出它的地址。`files`、`receive` 可以边用边加。"""
    handler = functools.partial(_FilmHandler, directory=str(dist), files=files, receive=receive)
    with _FilmServer(("127.0.0.1", 0), handler) as server:
        # 浏览器关闭后尽快结束服务,避免每一段都要等默认的半秒轮询。
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}"
        finally:
            server.shutdown()


@functools.lru_cache(maxsize=1)
def decodable_codecs() -> frozenset[str]:
    """这个浏览器解得开哪几种画面(BROWSER_CODECS 的键)。一次运行里不会变,问一次就够。"""
    with open_film_page() as page:
        found = page.decodable(list(BROWSER_CODECS.values()))
    return frozenset(name for name, codec in BROWSER_CODECS.items() if codec in found)


def _film_size(plan: RenderPlan) -> dict[str, float]:
    return {"width": plan.output.width, "height": plan.output.height, "fps": plan.output.fps}


def picture_bytes(data_url: str) -> bytes:
    return base64.b64decode(data_url.partition(",")[2])


class _FilmServer(socketserver.ThreadingTCPServer):
    """一条连接一个线程:Chromium 会先开几条空闲连接备着,单线程的服务接到它就一直等它说话,页面永远加载不完。"""

    daemon_threads = True
    #: 默认只让 5 条连接排队,Chromium 一下开 6 条:挤掉的那条是哪个脚本,页面就缺哪个。
    request_queue_size = 128
    #: 收场时不等空闲连接的线程(它们可能永远不说话)。
    block_on_close = False


class _FilmHandler(http.server.SimpleHTTPRequestHandler):
    """前端构建产物;这次用到的素材、字体、LUT(认 Range);`POST` 收画面。"""

    protocol_version = "HTTP/1.1"

    def __init__(self, *args: Any, files: list[Path], receive: list[Sink], **kwargs: Any) -> None:
        self._files = files
        self._receive = receive
        super().__init__(*args, **kwargs)

    def handle(self) -> None:
        # 跳剪或关页会断开正在取素材、或等待下一次 Range 的连接。
        with suppress(BrokenPipeError, ConnectionResetError):
            super().handle()

    def do_POST(self) -> None:
        try:
            self._receive[-1](self.rfile, int(self.headers["Content-Length"]), int(self.headers["X-Frames"]))
        except (OSError, IndexError, LocalizedError):
            #: 那一头不收了(取消、编码器退了):告诉页面别再画。没读完的字节还在连接里,这条连接不能再用。
            self.close_connection = True
            return self._answer(HTTPStatus.GONE, {"Connection": "close", "Content-Length": "0"})
        self._answer(HTTPStatus.NO_CONTENT, {})

    def do_GET(self) -> None:
        if not self.path.startswith(_FILES):
            return super().do_GET()
        file = self._files[int(self.path.removeprefix(_FILES))]
        size = file.stat().st_size
        asked = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        first = int(asked[1]) if asked else 0
        last = min(int(asked[2]), size - 1) if asked and asked[2] else size - 1
        if asked and first > last:
            return self._answer(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, {"Content-Length": "0"})
        ranged = {"Content-Range": f"bytes {first}-{last}/{size}"} if asked else {}
        self._answer(HTTPStatus.PARTIAL_CONTENT if asked else HTTPStatus.OK, {
            "Content-Type": self.guess_type(str(file)), "Content-Length": str(last - first + 1), **ranged,
        })
        with file.open("rb") as handle:
            handle.seek(first)
            left = last - first + 1
            while left > 0 and (piece := handle.read(min(left, _READ_CHUNK))):
                self.wfile.write(piece)
                left -= len(piece)

    def _answer(self, status: HTTPStatus, headers: dict[str, str]) -> None:
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        """不往后端日志里写每一次取文件。"""
