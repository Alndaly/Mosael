from __future__ import annotations

import io

import pytest

from tests.font_files import triangle_font
from tests.util import fresh_client, second_client


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "W"}).json()["id"]


def test_upload_reads_family_from_the_font_not_the_filename() -> None:
    client = fresh_client()
    ws = _workspace(client)

    res = client.post(
        "/api/fonts",
        data={"workspace_id": ws},
        files={"file": ("some-download-name.ttf", triangle_font("Studio Display"), "font/ttf")},
    )
    assert res.status_code == 200, res.text
    font = res.json()
    # The filename is deliberately unrelated: the family in the name table is what the text asks for.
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
    """存下来的必须是解包后的普通字体,族名、字形和原来一样。"""
    from fontTools.ttLib import TTFont

    client = fresh_client()
    ws = _workspace(client)
    res = client.post("/api/fonts", data={"workspace_id": ws},
                      files={"file": (f"Studio.{flavor}", _as_web_font(triangle_font("Studio Web"), flavor), f"font/{flavor}")})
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
                      files={"file": ("Big.woff2", _as_web_font(triangle_font("Big"), "woff2"), "font/woff2")})
    assert res.status_code == 422


def test_font_is_scoped_to_its_workspace() -> None:
    client = fresh_client()
    ws = _workspace(client)
    font_id = client.post(
        "/api/fonts",
        data={"workspace_id": ws},
        files={"file": ("f.ttf", triangle_font("Private Face"), "font/ttf")},
    ).json()["id"]

    other = second_client()
    assert other.get(f"/api/fonts/{font_id}/file").status_code in (403, 404)


def test_the_export_takes_along_the_fonts_the_text_uses() -> None:
    from app.core.db import SessionLocal
    from app.domain.render import build_plan_for_sequence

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
        files={"file": ("f.ttf", triangle_font("Burned In"), "font/ttf")},
    ).json()

    saved = client.put(
        f"/api/sequences/{sequence['id']}/subtitle-style",
        json={"style": {"font_id": font["id"], "font_family": '"Burned In", sans-serif'}},
    )
    assert saved.status_code == 200, saved.text
    track = next(one for one in client.post(f"/api/sequences/{sequence['id']}/tracks", json={"kind": "subtitle"}).json()["tracks"] if one["kind"] == "subtitle")
    client.post(f"/api/sequences/{sequence['id']}/text-clips", json={"track_id": track["id"], "text": "A", "timeline_start": 0, "duration": 1})

    with SessionLocal() as db:
        plan = build_plan_for_sequence(db, sequence["id"])
    assert list(plan.picture.fonts) == ["Burned In"]


def _upload(client, ws: str, family: str) -> str:
    files = {"file": ("f.ttf", triangle_font(family), "font/ttf")}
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
