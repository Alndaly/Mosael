"""字幕/花字的「按预览渲染成透明 PNG」烧字方案。

libass 和浏览器对同一字体的字号/排版解释不同(见 render_executor._ASS_FONTSIZE_SCALE 的历史),
字幕背景框的圆角、内边距、投影、花字的渐变 ASS 也画不出来——导出永远和预览对不齐。这里改用无头 Chromium
(Playwright)打开前端构建出的 `text-raster.html`,把每条文字渲染成透明 PNG,再由 ffmpeg 叠加。

**花字用的是监视器里同一个 `TextLook` 组件**(ADR 0117 §2):这里只把计划里的样式(`TextStyleSpec.view()`)交过去,
外观在前端 `features/editor/textStyle.ts` 里只写一次。动画(缩放/位移/旋转/透明度)不在 PNG 里,由
render_executor 的元素变换管线施加,PNG 只承载「静态外观」。字幕与 AI 标识还是这里给一段 CSS(字幕到 0117 第 3 步也换成 TextLook)。

字体:渲染页和主窗口引同一套 @font-face(Inter Variable + 霞鹜文楷),字体环境与预览完全相同。
"""

from __future__ import annotations

import functools
import http.server
import socketserver
import threading
from pathlib import Path

from app.core.config import settings

#: 前端构建出的渲染页(vite.config.ts 的第三个入口)。
RASTER_PAGE = "text-raster.html"
# 字幕默认字体栈(前端 subtitleStyle.ts 的 SYSTEM_FONT_STACK):空 font_family 的字幕用系统黑体,
# 和花字继承的 --font-sans(楷体)不同——不能混用,否则字幕字体和预览对不上。
_SUBTITLE_FONT_STACK = (
    'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif'
)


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


def _subtitle_style_css(style, frame_w: int) -> str:
    """字幕盒子的内联样式(前端固定 className + subtitleCss 的合并结果)。"""
    if style.bg_opacity > 0:
        h = style.bg_color.lstrip("#")
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        bg = f"rgba({r},{g},{b},{style.bg_opacity:g})"
    else:
        bg = "transparent"
    # 背景框的内边距/圆角/投影用 em(随字号等比),和前端 Monitor 的字幕框保持一致——固定 px
    # 会因为预览缩放而两边对不上。见 Monitor.tsx 同款注释。
    parts = [
        "display:inline-block", f"max-width:{int(frame_w * 0.86)}px", "white-space:pre-wrap",
        "border-radius:0.33em", "padding:0.16em 0.55em", "text-align:center", "line-height:1.45",
        f"font-size:{float(style.font_size):g}px",
        f"color:{style.color}",
        f"font-weight:{700 if style.bold else 400}",
        f"font-family:{style.font_family or _SUBTITLE_FONT_STACK}",
        f"background:{bg}",
        "text-shadow:0 0.055em 0.11em rgba(0,0,0,0.7)",
    ]
    return ";".join(parts)


def _label_css(font_size: float) -> str:
    """「AI 生成」标识:半透明深色底框 + 白字。和 render_executor 里 ASS 那条路的 Label 样式是同一个样子
    (底框 0.55 不透明的黑、四周多出 0.25 个字号)。

    **不用描边**:浏览器的 -webkit-text-stroke 是骑在字形轮廓上画的,一半压进字里 —— 小字号下黑边把
    白芯吃掉大半,标识压在深色画面上几乎看不见(审查实测)。底框在纯黑、纯白、花哨的画面上都读得出。"""
    return ";".join([
        "position:absolute", "left:0", "top:0", "display:inline-block", "white-space:pre",
        f"font-size:{float(font_size):g}px", "line-height:1.2", "padding:0.12em 0.25em",
        "border-radius:0.25em", "background:rgba(0,0,0,0.55)", "color:#ffffff", "font-weight:700",
        f"font-family:{_SUBTITLE_FONT_STACK}",
    ])


class TextRasterizer:
    """一次导出复用一个 Chromium + dist 静态服务:把每条字幕/花字渲染成透明 PNG。

    用法(在渲染 worker 线程里,非 asyncio):
        with TextRasterizer(frame_w, frame_h) as tr:
            png_bytes = tr.render_huazi(text, style)
    """

    def __init__(self, frame_w: int, frame_h: int) -> None:
        self.frame_w = frame_w
        self.frame_h = frame_h
        self._dist = find_frontend_dist()
        self._httpd: socketserver.TCPServer | None = None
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
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(self._dist))
        handler.log_message = lambda *a, **k: None  # 静音
        self._httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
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

    def render_huazi(self, text: str, style, shown: int | None = None) -> bytes:
        """花字:交给前端 TextLook 画(`style` 是 TextStyleSpec,`shown` 是打字机这一步画几个字)。"""
        self._page.evaluate(
            "spec => window.mosaelText.render(spec)",
            {"text": text, "style": style.view(), "shown": shown, "frameWidth": self.frame_w},
        )
        return self._capture()

    def _render_css(self, css: str, text: str) -> bytes:
        self._page.evaluate("([text, css]) => window.mosaelText.renderCss(text, css)", [text, css])
        return self._capture()

    def render_label(self, text: str, font_size: float) -> bytes:
        return self._render_css(_label_css(font_size), text)

    def render_subtitle(self, text: str, style) -> bytes:
        return self._render_css(_subtitle_style_css(style, self.frame_w), text)
