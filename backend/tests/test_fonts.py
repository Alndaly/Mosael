from __future__ import annotations

import io

import pytest

from app.media.render_executor import _resolve_font_stack
from tests.util import fresh_client, second_client


def _build_font(family: str) -> bytes:
    """A minimal but genuinely parseable TTF carrying `family` in its name table."""
    fontTools = pytest.importorskip("fontTools")
    assert fontTools
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "A"])
    builder.setupCharacterMap({ord("A"): "A"})
    pen = TTGlyphPen(None)
    pen.moveTo((0, 0))
    pen.lineTo((0, 700))
    pen.lineTo((500, 700))
    pen.closePath()
    glyph = pen.glyph()
    builder.setupGlyf({".notdef": glyph, "A": glyph})
    builder.setupHorizontalMetrics({".notdef": (500, 0), "A": (500, 0)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": family, "styleName": "Regular", "psName": family.replace(" ", "")})
    builder.setupOS2()
    builder.setupPost()
    buffer = io.BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "W"}).json()["id"]


def test_upload_reads_family_from_the_font_not_the_filename() -> None:
    client = fresh_client()
    ws = _workspace(client)

    res = client.post(
        "/api/fonts",
        data={"workspace_id": ws},
        files={"file": ("some-download-name.ttf", _build_font("Studio Display"), "font/ttf")},
    )
    assert res.status_code == 200, res.text
    font = res.json()
    # The filename is deliberately unrelated: libass matches on the family in the name table,
    # so storing the filename would make export miss a font the preview rendered.
    assert font["family"] == "Studio Display"
    assert font["original_filename"] == "some-download-name.ttf"

    listing = client.get("/api/fonts", params={"workspace_id": ws}).json()
    assert [f["id"] for f in listing] == [font["id"]]

    assert client.get(f"/api/fonts/{font['id']}/file").status_code == 200
    assert client.delete(f"/api/fonts/{font['id']}").status_code == 204
    assert client.get("/api/fonts", params={"workspace_id": ws}).json() == []


def test_upload_rejects_non_font_and_wrong_extension() -> None:
    client = fresh_client()
    ws = _workspace(client)

    for name in ("x.svg", "fake.ttf", "fake.woff", "fake.woff2"):
        junk = client.post("/api/fonts", data={"workspace_id": ws}, files={"file": (name, b"not a font at all", "font/ttf")})
        assert junk.status_code == 422, name
    assert client.get("/api/fonts", params={"workspace_id": ws}).json() == []


def _as_web_font(plain: bytes, flavor: str) -> bytes:
    from fontTools.ttLib import TTFont

    font, out = TTFont(io.BytesIO(plain)), io.BytesIO()
    font.flavor = flavor
    font.save(out)
    return out.getvalue()


@pytest.mark.parametrize("flavor", ["woff", "woff2"])
def test_a_web_font_is_unwrapped_so_export_can_open_it(flavor: str) -> None:
    """libass 打不开 woff / woff2:存下来的必须是解包后的普通字体,族名、字形和原来一样。"""
    from fontTools.ttLib import TTFont

    client = fresh_client()
    ws = _workspace(client)
    res = client.post("/api/fonts", data={"workspace_id": ws},
                      files={"file": (f"Studio.{flavor}", _as_web_font(_build_font("Studio Web"), flavor), f"font/{flavor}")})
    assert res.status_code == 200, res.text
    font = res.json()
    assert (font["family"], font["original_filename"]) == ("Studio Web", f"Studio.{flavor}")
    served = client.get(f"/api/fonts/{font['id']}/file")
    assert served.headers["content-type"] == "font/ttf"
    stored = TTFont(io.BytesIO(served.content))
    assert stored.flavor is None and stored.getGlyphOrder() == [".notdef", "A"]


def test_a_web_font_that_unpacks_to_something_huge_is_refused(monkeypatch) -> None:
    monkeypatch.setattr("app.domain.fonts.MAX_UNWRAPPED_BYTES", 100)
    client = fresh_client()
    res = client.post("/api/fonts", data={"workspace_id": _workspace(client)},
                      files={"file": ("Big.woff2", _as_web_font(_build_font("Big"), "woff2"), "font/woff2")})
    assert res.status_code == 422


def test_font_is_scoped_to_its_workspace() -> None:
    client = fresh_client()
    ws = _workspace(client)
    font_id = client.post(
        "/api/fonts",
        data={"workspace_id": ws},
        files={"file": ("f.ttf", _build_font("Private Face"), "font/ttf")},
    ).json()["id"]

    other = second_client()
    assert other.get(f"/api/fonts/{font_id}/file").status_code in (403, 404)


def test_export_resolves_an_uploaded_font_to_its_family_and_directory() -> None:
    from app.core.db import SessionLocal
    from app.db.models import Sequence
    from app.domain.render import _resolve_subtitle_font

    client = fresh_client()
    ws = _workspace(client)
    project = client.post("/api/projects", json={"workspace_id": ws, "name": "P"}).json()
    sequence = client.post(
        "/api/sequences",
        json={"workspace_id": ws, "project_id": project["id"], "name": "S"},
    ).json()
    font = client.post(
        "/api/fonts",
        data={"workspace_id": ws},
        files={"file": ("f.ttf", _build_font("Burned In"), "font/ttf")},
    ).json()

    saved = client.put(
        f"/api/sequences/{sequence['id']}/subtitle-style",
        json={"style": {"font_id": font["id"], "font_family": '"Burned In", sans-serif'}},
    )
    assert saved.status_code == 200, saved.text

    with SessionLocal() as db:
        resolved = _resolve_subtitle_font(db, db.get(Sequence, sequence["id"]))
    assert resolved["font_family"] == "Burned In"
    assert resolved["font_dir"], "libass needs a directory or it silently falls back"


@pytest.mark.parametrize(
    ("stack", "expected"),
    [
        # Leading generics must be skipped: system-ui resolves to a Latin-only face with no
        # CJK glyphs, so taking the first entry would break Chinese subtitles on export.
        ('system-ui, -apple-system, "PingFang SC", sans-serif', "PingFang SC"),
        ('"Xingkai SC", "STXingkai", "KaiTi", cursive', "Xingkai SC"),
        ("sans-serif", "Sans"),
        ("", "Sans"),
        (None, "Sans"),
        # A newline in a family name would otherwise inject extra ASS Style:/Dialogue: lines.
        ("Evil\nStyle: Injected", "Evil Style: Injected"),
    ],
)
def test_font_stack_resolves_to_one_libass_family(stack, expected) -> None:
    assert _resolve_font_stack(stack) == expected


def _upload(client, ws: str, family: str) -> str:
    files = {"file": ("f.ttf", _build_font(family), "font/ttf")}
    return client.post("/api/fonts", data={"workspace_id": ws}, files=files).json()["id"]


def test_choosing_an_uploaded_font_by_id_also_stores_its_family() -> None:
    """智能体的 insert_title / set_subtitle_style 只给 font_id;监视器按 font_family 取字体 —— 落库时要补上。"""
    from app.core.db import SessionLocal
    from app.db.models import Clip
    from app.domain.sequences.operations import apply_edit_operations

    client = fresh_client()
    ws = _workspace(client)
    font_id = _upload(client, ws, "Studio Display")
    project = client.post("/api/projects", json={"workspace_id": ws, "name": "P"}).json()["id"]
    sequence = client.post("/api/sequences", json={"workspace_id": ws, "project_id": project, "name": "S"}).json()
    track = next(one["id"] for one in sequence["tracks"] if one["kind"] == "video")
    with SessionLocal() as db:
        apply_edit_operations(db, sequence["id"], [{
            "kind": "insert_title", "track_id": track, "text": "A", "timeline_start": 0, "duration": 1, "style": {"font_id": font_id},
        }])
        db.commit()
        title = db.query(Clip).filter(Clip.sequence_id == sequence["id"]).one()
        assert title.effects["text_style"]["font_family"] == '"Studio Display", sans-serif'


def test_choosing_an_uploaded_font_keeps_its_own_weight() -> None:
    """上传的字体只有一种字重:换上它默认不加粗(模板带的粗体也不算数),明写 `bold` 的照写的来;内置字体不受影响。"""
    from app.domain.sequences.op_args import _text_style_patch

    assert _text_style_patch(None, {"font_id": "f1"})["bold"] is False
    assert _text_style_patch("plain", {"font_id": "f1", "bold": None})["bold"] is False
    assert _text_style_patch("plain", {"font_id": "f1", "bold": True})["bold"] is True
    assert _text_style_patch("plain", {"font_size": 90})["bold"] is True
    assert "bold" not in _text_style_patch(None, {"font_size": 90})


def test_a_number_out_of_range_is_refused_with_its_unit() -> None:
    """字距按字号的倍数算。写成 2(当成像素)此前被悄悄钳到 0.5,成片里每个字隔开半个字宽。"""
    from app.domain.sequences.errors import SequenceDomainError
    from app.domain.sequences.op_args import _text_style_patch

    with pytest.raises(SequenceDomainError) as refused:
        _text_style_patch(None, {"letter_spacing": 2})
    assert "字号的倍数" in str(refused.value) or "multiple of the font size" in str(refused.value)
    assert _text_style_patch(None, {"letter_spacing": 0.08, "font_size": 120}) == {"letter_spacing": 0.08, "font_size": 120}


def test_the_export_page_draws_text_in_the_uploaded_font(tmp_path, monkeypatch) -> None:
    """真起导出用的那一页:上传的字体(里面只有一个三角形的 A)画出来的 A,和同一套样式不带这个字体时不是一张图。"""
    from app.media.render_plan import TextStyleSpec
    from app.media.text_render import TextRasterizer
    from tests.render_text_paths import use_browser

    use_browser(monkeypatch)
    file = tmp_path / "f.ttf"
    file.write_bytes(_build_font("Studio Display"))
    style = TextStyleSpec(font_size=120, font_family="Studio Display")
    with TextRasterizer(400, 300, fonts={"Studio Display": file}) as uploaded:
        triangle = uploaded.render_huazi("A", style).png
    with TextRasterizer(400, 300) as plain:
        assert plain.render_huazi("A", style).png != triangle


def _block_font(family: str, subfamily: str) -> bytes:
    """只有一个实心方块「A」的字体。一家字体的一种粗细:1 号名带粗细,16 号名不带。"""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    builder = FontBuilder(1000, isTTF=True)
    builder.setupGlyphOrder([".notdef", "A"])
    builder.setupCharacterMap({ord("A"): "A"})
    pen = TTGlyphPen(None)
    for step, corner in enumerate(((0, 0), (0, 700), (600, 700), (600, 0))):
        (pen.lineTo if step else pen.moveTo)(corner)
    pen.closePath()
    glyph = pen.glyph()
    builder.setupGlyf({".notdef": glyph, "A": glyph})
    builder.setupHorizontalMetrics({".notdef": (600, 0), "A": (600, 0)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": f"{family} {subfamily}", "styleName": "Regular", "typographicFamily": family,
                            "typographicSubfamily": subfamily, "psName": f"{family}-{subfamily}"})
    builder.setupOS2()
    builder.setupPost()
    buffer = io.BytesIO()
    builder.save(buffer)
    return buffer.getvalue()


def test_the_fallback_burn_finds_an_uploaded_weight(monkeypatch, tmp_path) -> None:
    """没有 Chromium 时由 libass 烧字:界面上的族名是「Studio」,libass 只认「Studio Oblique」。给错名字它不报错,悄悄换系统字体。"""
    import subprocess

    import numpy as np
    from PIL import Image

    from app.core.config import settings
    from app.media.render_executor import execute_render
    from app.media.render_plan import build_render_plan
    from tests.render_text_paths import use_libass

    use_libass(monkeypatch)
    home = tmp_path / "fonts" / "f1"
    home.mkdir(parents=True)
    (home / "any.ttf").write_bytes(_block_font("Studio", "Oblique"))
    Image.new("RGB", (320, 180), "black").save(tmp_path / "bg.png")
    plan = build_render_plan(
        sequence_id="s", revision=1, width=320, height=180, fps=10,
        clips=[{"id": "c", "asset_id": "a", "timeline_start": 0, "src_in": 0, "src_out": 1}], assets={"a": {"file_key": "bg.png"}},
        text_overlays=[{"id": "t", "timeline_start": 0, "src_in": 0, "src_out": 1, "text_override": "AAA", "transform": {},
                        "effects": {"text_style": {"font_family": '"Studio", sans-serif', "font_id": "f1", "font_dir": str(home.parent),
                                                   "font_size": 80, "color": "#ffffff", "bold": False}}}],
    )
    execute_render(plan, lambda key: tmp_path / key, tmp_path / "out.mp4")
    raw = subprocess.run([settings.ffmpeg, "-v", "error", "-i", str(tmp_path / "out.mp4"), "-frames:v", "1", "-f", "rawvideo",
                          "-pix_fmt", "gray", "-"], capture_output=True, check=True, timeout=60).stdout
    ink = np.frombuffer(raw, np.uint8).reshape(180, 320) > 128
    rows, columns = np.where(ink.any(1))[0], np.where(ink.any(0))[0]
    assert ink[rows[0]: rows[-1] + 1, columns[0]: columns[-1] + 1].mean() > 0.95, "烧出来的不是上传的那款字体(该是一整块实心方块)"
