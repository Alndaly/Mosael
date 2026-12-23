#!/usr/bin/env python3
"""用监视器暂停在原片上的截图,抽帧对比 render.py 的基准成片。

    backend/.venv/bin/python scripts/bench/preview.py --layers
    backend/.venv/bin/python scripts/bench/preview.py --jump-cuts --source source.mp4 --output before.mp4 --reference refs/jump

在 frontend 装好依赖、构建导出页后运行。默认临时生成素材和成片,传入路径则直接读取。
对比改动前后请重复第二条命令,只改 --output。每组素材、场景、尺寸、帧率使用独立的 --reference 目录。
每段比较首帧、中间帧和末帧。默认按产品的 FFmpeg 抽帧规则解码成片,加 --browser-playback 则在
同一 Chromium 上直接显示成片。指标是全通道 RGB RMSE (0–255) 和 BT.709 亮度的局部 SSIM (8×8)。
建议用默认 1080p。未标色的标清视频在 Chromium 可能按 BT.601 显示,与产品的 BT.709 缺省值不同。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image
from playwright.sync_api import Page, sync_playwright

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[2] / "backend")]

from app.media.film.page import serve_film
from app.media.picture_color import SCALER_FLAGS, frame_filter
from app.media.render_plan import OutputSettings, RenderPlan
from render import ROOT, _plan, _scene_options, _source, render_film, settings


def _build_monitor(dist: Path, address: str) -> None:
    """仅打包监视器和它的依赖。素材经本机服务按需读,不连接用户的编辑项目。"""
    build = """
        import {build} from "vite";
        const [outDir, address] = process.argv.slice(1);
        await build({
          logLevel: "error",
          define: {"import.meta.env.VITE_MOSAEL_API_URL": JSON.stringify(address)},
          resolve: {dedupe: ["@tanstack/react-query", "react", "react-dom", "@fontsource-variable/inter"]},
          build: {
            outDir, copyPublicDir: false, cssCodeSplit: false,
            rollupOptions: {input: "../scripts/bench/preview.tsx", output: {entryFileNames: "monitor.js"}},
          },
        });
    """
    subprocess.run(["node", "--input-type=module", "-e", build, dist, address], cwd=ROOT / "frontend", check=True)
    css, = (dist / "assets").glob("*.css")
    (dist / "index.html").write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        f'<link rel="stylesheet" href="/assets/{css.name}">'
        '<style>#monitor{position:relative;overflow:hidden;container-type:inline-size}</style>'
        '<div id="monitor"></div><script type="module" src="/monitor.js"></script></html>'
    )


@contextmanager
def _page(output: OutputSettings, source: Path, *, monitor: bool) -> Iterator[Page]:
    with tempfile.TemporaryDirectory() as tmp, serve_film(Path(tmp), [source], []) as address:
        if monitor:
            _build_monitor(Path(tmp), address)
        else:
            (Path(tmp) / "index.html").write_text(
                '<!doctype html><style>body{margin:0}video{display:block}</style><video muted playsinline></video>'
            )
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(args=["--force-color-profile=srgb", "--disable-lcd-text"])
            page = browser.new_page(viewport={"width": output.width, "height": output.height}, device_scale_factor=1)
            page.on("pageerror", lambda error: print(error, file=sys.stderr))

            if monitor:
                page.route("**/api/assets/a/*", lambda route: route.continue_(url=f"{address}/film/files/0"))
            page.goto(address)
            try:
                yield page
            finally:
                browser.close()


def _capture(plan: RenderPlan, source: Path, frames: list[int], directory: Path) -> None:
    output = plan.output
    with _page(output, source, monitor=True) as page:
        for index in frames:
            page.evaluate("sample => window.preview(sample)", {
                "width": output.width, "height": output.height, "fps": output.fps,
                "tracks": plan.picture.sequence["tracks"], "index": index,
            })
            page.screenshot(path=directory / f"{index}.png")


def _frames(plan: RenderPlan) -> list[int]:
    """每段的第一帧、中间帧和最后一帧,含所有剪口的左右两帧。"""
    chosen = set()
    for sound in plan.sounds:
        first = round(sound.start * plan.output.fps)
        end = round((sound.start + sound.duration) * plan.output.fps)
        chosen.update([first, (first + end) // 2, end - 1])
    return sorted(chosen)


def _references(plan: RenderPlan, source: Path, frames: list[int], directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    manifest = directory / "manifest.json"
    with source.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    expected = {
        "source_sha256": digest, "sequence": plan.picture.sequence, "fps": plan.output.fps, "frames": frames,
    }
    if manifest.exists():
        if json.loads(manifest.read_text()) != expected:
            raise ValueError("预览基准的素材、时间线或帧号不匹配,请使用独立的 --reference 目录")
        return
    if any(directory.iterdir()):
        raise ValueError("预览基准目录非空且无完整清单,请指定新目录")
    _capture(plan, source, frames, directory)
    manifest.write_text(json.dumps(expected, ensure_ascii=False, indent=2))


def _check_timing(plan: RenderPlan, movie: Path) -> None:
    """逐帧比对以恒帧率 MP4 为前提。用显示时间戳核对帧序,编码器可能重排 B 帧。"""
    data = json.loads(subprocess.check_output([
        settings.ffprobe, "-v", "error", "-select_streams", "V:0",
        "-show_entries", "stream=width,height:packet=pts_time", "-of", "json", movie,
    ]))
    output = plan.output
    stream = data["streams"][0]
    if (stream["width"], stream["height"]) != (output.width, output.height):
        raise ValueError(f"{movie} 画面尺寸与预览不一致")
    pts = sorted(float(p["pts_time"]) for p in data["packets"])
    if len(pts) != round(plan.timeline_duration * output.fps) or any(
        abs(t * output.fps - i) > 0.01 for i, t in enumerate(pts)
    ):
        raise ValueError(f"{movie} 帧数或显示时间戳与时间线不符")


def _luma_blocks(rgb: np.ndarray) -> np.ndarray:
    """BT.709 亮度,分成不重叠的 8x8 块。不足一块的边缘按最外侧像素补齐。"""
    y = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    height, width = y.shape
    if height % 8 or width % 8:
        y = np.pad(y, ((0, -height % 8), (0, -width % 8)), mode="edge")
    return y.reshape(y.shape[0] // 8, 8, -1, 8).transpose(0, 2, 1, 3).reshape(-1, 64)


def _metrics(preview: np.ndarray, exported: np.ndarray) -> dict[str, float]:
    """RGB 所有通道的 RMSE(0–255)和逐块亮度 SSIM 的均值。先升为浮点,避免无符号减法回绕。"""
    left, right = preview.astype(np.float32), exported.astype(np.float32)
    rmse = np.sqrt(np.mean((left - right) ** 2))
    a, b = _luma_blocks(left), _luma_blocks(right)
    ma, mb = a.mean(axis=1), b.mean(axis=1)
    a -= ma[:, None]
    b -= mb[:, None]
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    brightness = (2 * ma * mb + c1) / (ma**2 + mb**2 + c1)
    contrast_structure = (2 * (a * b).mean(axis=1) + c2) / ((a**2 + b**2).mean(axis=1) + c2)
    return {"rmse_rgb": float(rmse), "ssim_y": float(np.mean(brightness * contrast_structure))}


def _browser_frames(movie: Path, output: OutputSettings, frames: list[int]) -> Iterator[np.ndarray]:
    """直接截取浏览器里的原生视频,以提交给显示器的帧时间戳判定就绪。"""
    with _page(output, movie, monitor=False) as page:
        page.evaluate("""fps => {
            const video = document.querySelector("video");
            const observe = (_, {mediaTime}) => {
                window.presented = Math.round(mediaTime * fps);
                video.requestVideoFrameCallback(observe);
            };
            video.requestVideoFrameCallback(observe);
            video.src = "/film/files/0";
        }""", output.fps)
        page.wait_for_function("document.querySelector('video').readyState >= 1")
        for index in frames:
            page.evaluate("t => document.querySelector('video').currentTime = t", (index + 0.75) / output.fps)
            page.wait_for_function(
                "i => !document.querySelector('video').seeking && window.presented === i", arg=index, timeout=10_000,
            )
            with Image.open(io.BytesIO(page.screenshot())) as image:
                yield np.asarray(image.convert("RGB"))


def _ffmpeg_frames(movie: Path, output: OutputSettings, frames: list[int]) -> Iterator[np.ndarray]:
    height, width = output.height, output.width
    select = "+".join(f"eq(n,{index})" for index in frames)
    filters = frame_filter(movie, Path("frame.png"), f"select='{select}'", f"scale=flags={SCALER_FLAGS}")
    command = [
        settings.ffmpeg, "-v", "error", "-i", movie, "-map", "0:V:0", "-vf", filters,
        "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1",
    ]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as decoder:
        assert decoder.stdout
        for _ in frames:
            data = decoder.stdout.read(height * width * 3)
            yield np.frombuffer(data, dtype=np.uint8).reshape(height, width, 3)
    if decoder.returncode:
        raise subprocess.CalledProcessError(decoder.returncode, command)


def _compare(plan: RenderPlan, movie: Path, frames: list[int], directory: Path, *, browser_playback: bool = False) -> dict:
    _check_timing(plan, movie)
    decode = _browser_frames if browser_playback else _ffmpeg_frames
    rows = []
    for index, exported in zip(frames, decode(movie, plan.output, frames), strict=True):
        with Image.open(directory / f"{index}.png") as image:
            preview = np.asarray(image.convert("RGB"))
        if preview.shape != (plan.output.height, plan.output.width, 3) or exported.shape != preview.shape:
            raise ValueError(f"第 {index} 帧尺寸不符")
        rows.append({"frame": index, **_metrics(preview, exported)})
    rmse = [r["rmse_rgb"] for r in rows]
    ssim = [r["ssim_y"] for r in rows]
    return {
        "playback": "chromium" if browser_playback else "ffmpeg",
        "rmse_rgb_mean": sum(rmse) / len(rows), "rmse_rgb_max": max(rmse),
        "ssim_y_mean": sum(ssim) / len(rows), "ssim_y_min": min(ssim), "samples": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    _scene_options(parser)
    parser.add_argument("--output", type=Path, help="已存在的 MP4 成片,省略则现场导出")
    parser.add_argument("--reference", type=Path, help="保存或复用预览 PNG 的目录")
    parser.add_argument("--browser-playback", action="store_true", help="用 Chromium 原生视频显示成片")
    args = parser.parse_args()
    if args.output and not args.source:
        parser.error("--output 需要提供同一份 --source")
    if min(args.width, args.height, args.seconds, args.fps) <= 0 or not (args.seconds * args.fps).is_integer():
        parser.error("尺寸、时长和帧率须为正,时长须整帧")
    output = OutputSettings(width=args.width, height=args.height, fps=args.fps)
    plan = _plan(seconds=args.seconds, output=output, layers=args.layers, jump_cuts=args.jump_cuts)
    frames = _frames(plan)
    with tempfile.TemporaryDirectory() as tmp:
        source = args.source or Path(tmp) / "source.mp4"
        movie = args.output or Path(tmp) / "out.mp4"
        directory = args.reference or Path(tmp) / "reference"
        if not args.source:
            _source(source, width=args.width, height=args.height, fps=args.fps, seconds=args.seconds)
        if not args.output:
            render_film(plan, lambda _: source, movie)
        _references(plan, source, frames, directory)
        result = _compare(plan, movie, frames, directory, browser_playback=args.browser_playback)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
