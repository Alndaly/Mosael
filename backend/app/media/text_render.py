"""字幕/花字的「按预览渲染成透明 PNG」烧字方案。

libass 和浏览器对同一字体的字号/排版解释不同(见 render_executor._ASS_FONTSIZE_SCALE 的历史),
字幕背景框的圆角、内边距、投影、花字的渐变 ASS 也画不出来——导出永远和预览对不齐。这里改用无头 Chromium
(Playwright)打开前端构建出的 `text-raster.html`,把每条文字渲染成透明 PNG,再由 ffmpeg 叠加。

**花字用的是监视器里同一个 `TextLook` 组件**(ADR 0117 §2):这里只把计划里的样式(`TextStyleSpec.view()`)交过去,
外观在前端 `features/editor/textStyle.ts` 里只写一次。动画(缩放/位移/旋转/透明度)不在 PNG 里,由
render_executor 的元素变换管线施加,PNG 只承载「静态外观」。字幕也是 TextLook(加上字幕自己的排版:最宽 86%、
行高 1.45,会折行);只有「AI 生成」标识是这里给的一段固定 CSS。

字体:渲染页和主窗口引同一套 @font-face(Inter Variable + 霞鹜文楷)。**上传的字体**主窗口是从后端接口取的
(FontFaces),渲染页没有登录态、也不连后端,所以由这里的静态服务把字体文件一并端出去、开渲之前登记好。
"""

from __future__ import annotations

import functools
import http.server
import json
import socketserver
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Iterable, NamedTuple

from app.core.config import settings
from app.media.render_plan import SUBTITLE_LINE_HEIGHT, SUBTITLE_MAX_WIDTH_RATIO, TextStyleSpec
from app.media.text_looks import WHOLE_TEXT, GlyphPhase

#: 前端构建出的渲染页(vite.config.ts 的第三个入口)。
RASTER_PAGE = "text-raster.html"
# 「AI 生成」标识的字体:系统黑体(和字幕默认同一串)。
_LABEL_FONT_STACK = 'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif'


def find_frontend_dist() -> Path | None:
    """定位构建好的前端 dist(要有 `text-raster.html` 那张页)。

    MOSAEL_FRONTEND_DIST 覆盖;否则从后端相对仓库结构里找。打包版由 Electron 侧注入该路径。"""
    override = getattr(settings, "frontend_dist", "") or ""
    candidates = [Path(override)] if override else []
    here = Path(__file__).resolve()
    # backend/app/media/text_render.py → 仓库根/frontend/dist
    candidates.append(here.parents[3] / "frontend" / "dist")
    for cand in candidates:
        if cand and (cand / RASTER_PAGE).is_file():
            return cand
    return None


def _label_css(font_size: float) -> str:
    """「AI 生成」标识:半透明深色底框 + 白字。和 render_executor 里 ASS 那条路的 Label 样式是同一个样子
    (底框 0.55 不透明的黑、四周多出 0.25 个字号)。

    **不用描边**:浏览器的 -webkit-text-stroke 是骑在字形轮廓上画的,一半压进字里 —— 小字号下黑边把
    白芯吃掉大半,标识压在深色画面上几乎看不见(审查实测)。底框在纯黑、纯白、花哨的画面上都读得出。"""
    return ";".join([
        "position:absolute", "left:0", "top:0", "display:inline-block", "white-space:pre",
        f"font-size:{float(font_size):g}px", "line-height:1.2", "padding:0.12em 0.25em",
        "border-radius:0.25em", "background:rgba(0,0,0,0.55)", "color:#ffffff", "font-weight:700",
        f"font-family:{_LABEL_FONT_STACK}",
    ])


def uploaded_fonts(styles: Iterable[TextStyleSpec]) -> dict[str, Path]:
    """这几种样式用到的上传字体:字族名 → 字体文件(字体存在 `{工作区字体根}/{font_id}/` 底下,一个目录一个文件)。"""
    found: dict[str, Path] = {}
    for style in styles:
        if not style.font_id or not style.font_dir or style.font_family in found:
            continue
        file = next((one for one in sorted((Path(style.font_dir) / style.font_id).glob("*")) if one.is_file()), None)
        if file is not None:
            found[style.font_family] = file
    return found


#: 渲染页上取上传字体的路径前缀。
_FONT_ROUTE = "/uploaded-fonts/"


class _PageHandler(http.server.SimpleHTTPRequestHandler):
    """前端构建产物 + 这次渲染用到的上传字体。"""

    def __init__(self, *args, font_files: tuple[Path, ...] = (), **kwargs) -> None:
        self._font_files = font_files
        super().__init__(*args, **kwargs)

    def translate_path(self, path: str) -> str:
        if path.startswith(_FONT_ROUTE):
            index = path[len(_FONT_ROUTE):]
            if index.isdigit() and int(index) < len(self._font_files):
                return str(self._font_files[int(index)])
        return super().translate_path(path)

    def log_message(self, *args: object) -> None:
        """不往后端日志里写每一次取文件。"""


class _PageServer(socketserver.ThreadingTCPServer):
    """一条连接一个线程:Chromium 会先开几条空闲连接备着,单线程的服务接到它就一直等它说话,页面 30 秒加载不出来,
    导出悄悄回落到 ASS 烧字 —— 字体、描边、底框都变了样。"""

    daemon_threads = True
    #: 默认只让 5 条连接排队,Chromium 一下开 6 条:挤掉的那条是哪个脚本,页面就缺哪个(实测五次里坏一次)。
    request_queue_size = 128
    #: 收场时不等空闲连接的线程(它们可能永远不说话)。
    block_on_close = False


class Raster(NamedTuple):
    """渲好的一张字:PNG,和四周留给描边 / 投影的那圈边有多宽(像素,四边相等;按框定位的字幕要减掉它)。"""

    png: bytes
    pad: int


class TextRasterizer:
    """一次导出复用一个 Chromium + dist 静态服务:把每条字幕/花字渲染成透明 PNG。

    用法(在渲染 worker 线程里,非 asyncio):
        with TextRasterizer(frame_w, frame_h) as tr:
            png_bytes = tr.render_huazi(text, style)
    """

    def __init__(self, frame_w: int, frame_h: int, *, fonts: dict[str, Path] | None = None) -> None:
        self.frame_w = frame_w
        self.frame_h = frame_h
        self._fonts = fonts or {}
        self._dist = find_frontend_dist()
        self._httpd: _PageServer | None = None
        self._thread: threading.Thread | None = None
        self._pw = None
        self._browser = None
        self._page = None

    def available(self) -> bool:
        return self._dist is not None

    def __enter__(self) -> "TextRasterizer":
        """起静态服务和 Chromium。**中途失败要把已经起来的收掉**:`with` 的 `__enter__` 抛异常时 `__exit__` 不会被调用 ——
        此前 Chromium 起不来(没装、装坏了)时,调用方照常回落到 ASS 烧字,可每次导出 / 取帧都留下一个 Playwright 驱动进程、
        一条 HTTP 服务线程和一个监听端口(MED-9)。"""
        if self._dist is None:
            raise RuntimeError("frontend dist not found; cannot rasterize text")
        try:
            return self._start()
        except BaseException:
            self.__exit__(None, None, None)
            raise

    def _start(self) -> "TextRasterizer":
        # 静态服务 dist,让 @font-face 的相对 URL(assets/*.woff2)解析得到
        handler = functools.partial(_PageHandler, directory=str(self._dist), font_files=tuple(self._fonts.values()))
        self._httpd = _PageServer(("127.0.0.1", 0), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        port = self._httpd.server_address[1]

        from playwright.sync_api import sync_playwright

        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(args=["--force-color-profile=srgb"])
        self._page = self._browser.new_page(
            viewport={"width": self.frame_w, "height": self.frame_h}, device_scale_factor=1
        )
        self._page.goto(f"http://127.0.0.1:{port}/{RASTER_PAGE}", wait_until="load")
        self._page.wait_for_function("() => window.mosaelText !== undefined")
        if self._fonts:
            self._page.evaluate(
                "fonts => window.mosaelText.loadFonts(fonts)",
                [{"family": family, "url": f"{_FONT_ROUTE}{index}"} for index, family in enumerate(self._fonts)],
            )
        return self

    def __exit__(self, *exc) -> None:
        browser, pw, httpd, thread = self._browser, self._pw, self._httpd, self._thread
        self._browser = self._pw = self._page = self._httpd = self._thread = None
        try:
            if browser:
                browser.close()
        finally:
            try:
                if pw:
                    pw.stop()
            finally:
                if httpd:
                    #: shutdown 等 serve_forever 的循环退出 —— 线程没起来就别等(会一直等下去)。
                    if thread is not None and thread.is_alive():
                        httpd.shutdown()
                    #: shutdown 只停循环;监听的套接字要 server_close 才还回去。
                    httpd.server_close()

    def _capture(self) -> bytes:
        return self._page.query_selector("#el").screenshot(omit_background=True)

    def render_huazi(self, text: str, style: TextStyleSpec, glyphs: GlyphPhase = WHOLE_TEXT) -> Raster:
        """花字:交给前端 TextLook 画(`glyphs` 是逐字入场这一步哪几个字在场、各是什么姿势)。"""
        return self._render_look(text, style, glyphs, layout=None)

    def render_subtitle(self, text: str, style, glyphs: GlyphPhase = WHOLE_TEXT) -> Raster:
        """一框字幕:同一个 TextLook,带上字幕的排版(最宽占画面的 86%、行高 1.45,会折行)。`style` 是 SubtitleStyleSpec。"""
        layout = {"maxWidth": self.frame_w * SUBTITLE_MAX_WIDTH_RATIO, "lineHeight": SUBTITLE_LINE_HEIGHT}
        return self._render_look(text, style.look, glyphs, layout=layout)

    def _render_look(self, text: str, style: TextStyleSpec, glyphs: GlyphPhase, layout: dict | None) -> Raster:
        view = style.view()
        if style.font_family in self._fonts:
            view["font_family"] = f"{json.dumps(style.font_family, ensure_ascii=False)}, sans-serif"
        pad = self._page.evaluate(
            "spec => window.mosaelText.render(spec)",
            {
                "text": text, "style": view, "frameWidth": self.frame_w, "layout": layout,
                "glyphs": {"shown": glyphs.shown, "settling": [asdict(pose) for pose in glyphs.settling]},
            },
        )
        return Raster(self._capture(), int(pad))

    def render_label(self, text: str, font_size: float) -> Raster:
        self._page.evaluate("([text, css]) => window.mosaelText.renderCss(text, css)", [text, _label_css(font_size)])
        return Raster(self._capture(), 0)
