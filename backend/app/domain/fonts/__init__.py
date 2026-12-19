"""Font upload.

A font is stored per workspace and identified by the family name read out of its own `name`
table — not by its filename. The libass fallback matches on a different name from the same file;
see `app.media.font_names`.

A web font (woff / woff2) is the same font in a compressed wrapper that libass/fontconfig cannot
open. It is unwrapped to a plain .ttf / .otf on upload, so everything downstream — preview, export,
the libass fallback — reads one kind of file and has no idea it ever was a web font."""

from __future__ import annotations

import io
import shutil
from pathlib import Path

from app.core.uploads import UploadedFile
from sqlalchemy.orm import Session

from app.core.i18n import LocalizedError
from app.db.models import Font, new_id
from app.media.font_names import display_family
from app.media.paths import font_dir, font_key, resolve_key

MAX_FONT_BYTES = 32 * 1024 * 1024
#: 网页字体解包之后最大多少:压得很小、解开却巨大的文件不收。
MAX_UNWRAPPED_BYTES = 4 * MAX_FONT_BYTES
PLAIN_FONT_SUFFIXES = (".ttf", ".otf", ".ttc", ".otc")
WEB_FONT_SUFFIXES = (".woff", ".woff2")


class FontError(LocalizedError, ValueError):
    """Raised when an uploaded file is not a usable font. 带文案 key(`fontErr_*`)。"""


def unwrap_web_font(raw: bytes) -> tuple[bytes, str]:
    """woff / woff2 → (解包后的字体, 后缀)。字形、字距、可变轴都原样留着,只去掉那层压缩。"""
    from fontTools.ttLib import TTFont

    #: 两种格式的文件头在同一个位置写着解开之后多大(totalSfntSize)。
    if int.from_bytes(raw[16:20], "big") > MAX_UNWRAPPED_BYTES:
        raise FontError("fontErr_tooLarge")
    plain = io.BytesIO()
    try:
        with TTFont(io.BytesIO(raw)) as font:
            suffix = ".otf" if font.sfntVersion == "OTTO" else ".ttf"
            font.flavor = None
            font.save(plain)
    except Exception as exc:  # noqa: BLE001 — 坏文件在 fontTools 里什么错都可能抛
        raise FontError("fontErr_unreadable") from exc
    return plain.getvalue(), suffix


def import_uploaded_font(db: Session, *, workspace_id: str, upload: UploadedFile) -> Font:
    original = Path(upload.filename or "font.ttf").name
    if not original.lower().endswith(PLAIN_FONT_SUFFIXES + WEB_FONT_SUFFIXES):
        raise FontError("fontErr_badType")
    # Bounded read: reading the whole body and THEN checking the cap means an oversized
    # upload exhausts memory before the limit meant to prevent that ever runs. One byte
    # over is enough to know it is over.
    raw = upload.file.read(MAX_FONT_BYTES + 1)
    if len(raw) > MAX_FONT_BYTES:
        raise FontError("fontErr_tooLarge")
    if not raw:
        raise FontError("fontErr_empty")
    stored = original
    if original.lower().endswith(WEB_FONT_SUFFIXES):
        raw, suffix = unwrap_web_font(raw)
        stored = Path(original).stem + suffix

    font_id = new_id()
    target_dir = font_dir(workspace_id, font_id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / stored
    target.write_bytes(raw)

    family = display_family(target) or Path(original).stem or "Custom Font"
    if not _is_readable_font(target):
        shutil.rmtree(target_dir, ignore_errors=True)
        raise FontError("fontErr_unreadable")

    font = Font(
        id=font_id,
        workspace_id=workspace_id,
        family=family,
        original_filename=original,
        file_key=font_key(workspace_id, font_id, stored),
        size=len(raw),
    )
    db.add(font)
    db.flush()
    db.refresh(font)
    return font


def _is_readable_font(path: Path) -> bool:
    """Reject a file that only *looks* like a font. Without this the upload succeeds and the
    failure surfaces much later, as a silently wrong typeface in an exported video."""
    try:
        from fontTools.ttLib import TTFont

        with open(path, "rb") as fh:
            TTFont(fh, fontNumber=0, lazy=True).close()
        return True
    except ImportError:
        return True  # no fontTools available: accept and let the renderer decide
    except Exception:  # noqa: BLE001
        return False


def delete_font_files(font: Font) -> None:

    if font.file_key:
        directory = resolve_key(font.file_key).parent
        if directory.is_dir():
            shutil.rmtree(directory, ignore_errors=True)
