"""缩略图留住透明。

JPEG 没有透明通道:带透明的 PNG(图标、抠图)转成 JPEG 缩略图时,四角一块黑、边缘一圈白色
毛刺 —— 而原图和大图预览明明是透明的。
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app.media.thumbnails import THUMBNAIL_WIDTHS, generate_thumbnail, migrate_jpeg_thumbnail, thumbnail_path

THUMBNAIL_WIDTH = THUMBNAIL_WIDTHS["card"]


def _transparent_icon(path: Path) -> None:
    image = Image.new("RGBA", (800, 600), (0, 0, 0, 0))
    for x in range(200, 600):
        for y in range(150, 450):
            image.putpixel((x, y), (120, 80, 240, 255))
    image.save(path)


def test_a_transparent_png_keeps_its_transparency(tmp_path: Path) -> None:
    source = tmp_path / "icon.png"
    _transparent_icon(source)
    thumb = generate_thumbnail(source, "image", tmp_path)
    assert thumb == thumbnail_path(tmp_path)
    with Image.open(thumb) as image:
        assert image.format == "WEBP"
        assert image.width == THUMBNAIL_WIDTH
        rgba = image.convert("RGBA")
        assert rgba.getpixel((0, 0))[3] == 0  # 角上仍是透明,不是黑的
        assert rgba.getpixel((THUMBNAIL_WIDTH // 2, rgba.height // 2))[3] == 255


def test_a_small_image_is_not_upscaled(tmp_path: Path) -> None:
    source = tmp_path / "small.png"
    Image.new("RGB", (100, 50), (10, 20, 30)).save(source)
    with Image.open(generate_thumbnail(source, "image", tmp_path)) as image:
        assert image.size == (100, 50)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_a_video_thumbnail_is_webp_too(tmp_path: Path) -> None:
    source = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=1",
                    "-pix_fmt", "yuv420p", str(source)], check=True, timeout=60)
    with Image.open(generate_thumbnail(source, "video", tmp_path)) as image:
        assert image.format == "WEBP" and image.size == (THUMBNAIL_WIDTH, 180)


def test_the_large_size_is_its_own_file_and_leaves_the_card_alone(tmp_path: Path) -> None:
    source = tmp_path / "still.png"
    Image.new("RGB", (2560, 1440), (10, 20, 30)).save(source)
    card = generate_thumbnail(source, "image", tmp_path)
    large = generate_thumbnail(source, "image", tmp_path, "large")
    assert card == thumbnail_path(tmp_path) and large == thumbnail_path(tmp_path, "large")
    with Image.open(card) as small, Image.open(large) as big:
        assert small.size == (320, 180) and big.size == (960, 540)
    # 先写临时文件再换上去,不留垃圾
    assert sorted(path.name for path in tmp_path.iterdir()) == ["still.png", "thumbnail-large.webp", "thumbnail.webp"]


def test_old_jpeg_thumbnails_are_replaced(tmp_path: Path) -> None:
    # 图片:旧 JPEG 里透明已经丢了,从原图重做。
    image_dir = tmp_path / "img"
    image_dir.mkdir()
    source = image_dir / "icon.png"
    _transparent_icon(source)
    Image.new("RGB", (320, 240), (0, 0, 0)).save(image_dir / "thumbnail.jpg")
    migrate_jpeg_thumbnail(source, "image", image_dir)
    assert not (image_dir / "thumbnail.jpg").exists()
    with Image.open(thumbnail_path(image_dir)) as image:
        assert image.convert("RGBA").getpixel((0, 0))[3] == 0

    # 视频:直接转那张 JPEG,不再取一次帧(原视频这里根本不存在)。
    video_dir = tmp_path / "vid"
    video_dir.mkdir()
    Image.new("RGB", (320, 180), (200, 10, 10)).save(video_dir / "thumbnail.jpg")
    migrate_jpeg_thumbnail(video_dir / "missing.mp4", "video", video_dir)
    assert not (video_dir / "thumbnail.jpg").exists()
    with Image.open(thumbnail_path(video_dir)) as image:
        assert image.format == "WEBP" and image.size == (320, 180)
