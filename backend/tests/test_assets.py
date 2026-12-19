from __future__ import annotations

import io

from PIL import Image

from tests.media_fixtures import TINY_HEIC
from tests.util import board_revision, make_video_asset
from tests.util import fresh_client


def test_get_single_asset_returns_metadata() -> None:
    # 单资产详情路由:前端 MediaPreview / 工具卡靠它拉元数据。缺它会 404 →「素材不可用」。
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    asset = make_video_asset(client, ws["id"])

    got = client.get(f"/api/assets/{asset['id']}")
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["id"] == asset["id"]
    assert body["name"] == "成片A"
    assert body["kind"] == "video"


def test_get_single_asset_missing_is_404() -> None:
    client = fresh_client()
    missing = client.get("/api/assets/does-not-exist")
    assert missing.status_code == 404


def test_heic_has_a_browser_compatible_full_size_preview() -> None:
    """原件可以保留 HEIC,但 `<img>` 与视觉模型拿到的必须是浏览器通用格式。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    imported = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"]},
        files={"file": ("photo.heic", TINY_HEIC, "image/heic")},
    )
    assert imported.status_code == 200, imported.text
    asset = imported.json()
    assert asset["kind"] == "image"

    preview = client.get(f"/api/assets/{asset['id']}/preview")
    assert preview.status_code == 200, preview.text
    assert preview.headers["content-type"].startswith("image/jpeg")
    assert preview.content.startswith(b"\xff\xd8")

    # 下载仍拿原件:兼容预览是派生物,不是有损替换用户文件。
    original = client.get(f"/api/assets/{asset['id']}/file")
    assert original.status_code == 200
    assert original.headers["content-type"].startswith("image/heic")
    assert original.content == TINY_HEIC


def test_the_large_thumbnail_is_made_on_first_request() -> None:
    """列表用 320 宽那一档;单独摆着看的那张要 960 的,老素材没有就当场补一份。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    buffer = io.BytesIO()
    Image.new("RGB", (2560, 1440), (10, 20, 30)).save(buffer, "PNG")
    asset = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"]},
        files={"file": ("still.png", buffer.getvalue(), "image/png")},
    ).json()

    def width(query: str) -> int:
        got = client.get(f"/api/assets/{asset['id']}/thumbnail{query}")
        assert got.status_code == 200, got.text
        assert got.headers["content-type"] == "image/webp"
        return Image.open(io.BytesIO(got.content)).width

    assert [width(""), width("?size=large"), width("")] == [320, 960, 320]
    assert client.get(f"/api/assets/{asset['id']}/thumbnail?size=huge").status_code == 422


def test_heic_preview_does_not_depend_on_the_installed_ffmpeg_codec_matrix(monkeypatch) -> None:
    """Linux 发行版的 ffmpeg 常有二进制却没有 HEIC demuxer；预览不能把两件事当成一件事。"""
    from app.media import image_preview

    def unexpected_ffmpeg(*_args, **_kwargs):
        raise AssertionError("HEIC 应由随应用打包的解码器处理，不能依赖系统 ffmpeg 的可选 codec")

    monkeypatch.setattr(image_preview, "run_logged", unexpected_ffmpeg)
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    asset = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"]},
        files={"file": ("photo.heic", TINY_HEIC, "image/heic")},
    ).json()

    preview = client.get(f"/api/assets/{asset['id']}/preview")
    assert preview.status_code == 200, preview.text
    assert preview.content.startswith(b"\xff\xd8")


def test_update_asset_moves_it_between_projects() -> None:
    """智能体的 update_asset 靠这个字段归档素材。

    工作流的素材整理节点一直能改归属,而 PATCH 接口收不了 project_id —— 于是同一个能力
    在两个界面上不一样。空串是「移出项目」,不是「别动」。
    """
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    project = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "第一期"}).json()
    asset = make_video_asset(client, ws["id"])

    moved = client.patch(f"/api/assets/{asset['id']}", json={"project_id": project["id"]})
    assert moved.status_code == 200, moved.text
    assert moved.json()["project_id"] == project["id"]

    # 不带 project_id 的更新不该把它顺手清空
    renamed = client.patch(f"/api/assets/{asset['id']}", json={"name": "成片B"})
    assert renamed.json()["project_id"] == project["id"]

    out = client.patch(f"/api/assets/{asset['id']}", json={"project_id": ""})
    assert out.json()["project_id"] is None


def test_update_asset_rejects_a_project_from_another_workspace() -> None:
    """跨工作区归档会让素材从原工作区的列表里消失 —— 拒绝,而不是静默照做。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    other_ws = client.post("/api/workspaces", json={"name": "别处"}).json()
    elsewhere = client.post("/api/projects", json={"workspace_id": other_ws["id"], "name": "别处的"}).json()
    asset = make_video_asset(client, ws["id"])

    denied = client.patch(f"/api/assets/{asset['id']}", json={"project_id": elsewhere["id"]})
    assert denied.status_code == 422, denied.text
    assert client.get(f"/api/assets/{asset['id']}").json()["project_id"] is None


def test_导入时挂到别的工作区的项目_同样拒绝() -> None:
    """改归档那条路拦着跨工作区的项目,导入这条路没拦:`POST /assets/import` 带上别的工作区的
    project_id,素材就挂在了一个别人的项目下 —— 在自己工作区的项目列表里看不见,在别人的
    项目里却能按 project_id 查到。入库有一个唯一的实现(importer._import_stream),在那里
    拦一次,所有入口(上传、按路径注册、渲染 / 配音 / 生成的产出)都跟着拦住。"""
    import pytest

    from app.core.db import SessionLocal
    from app.db.models import Asset
    from app.domain.assets.importer import import_binary_asset
    from app.domain.assets.project_scope import AssetProjectError

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    other_ws = client.post("/api/workspaces", json={"name": "别处"}).json()
    elsewhere = client.post("/api/projects", json={"workspace_id": other_ws["id"], "name": "别处的"}).json()
    mine = client.post("/api/projects", json={"workspace_id": ws["id"], "name": "自己的"}).json()

    denied = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"], "project_id": elsewhere["id"]},
        files={"file": ("photo.heic", TINY_HEIC, "image/heic")},
    )
    assert denied.status_code == 422, denied.text
    with SessionLocal() as db:
        with pytest.raises(AssetProjectError):
            import_binary_asset(db, workspace_id=ws["id"], project_id=elsewhere["id"], data=TINY_HEIC, original="a.heic")
        assert db.query(Asset).filter_by(workspace_id=ws["id"]).count() == 0

    kept = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"], "project_id": mine["id"]},
        files={"file": ("photo.heic", TINY_HEIC, "image/heic")},
    )
    assert kept.status_code == 200, kept.text
    assert kept.json()["project_id"] == mine["id"]


def test_上传超过上限_拒收且不落库不落盘(monkeypatch) -> None:
    """浏览器上传也必须有硬上限：这不是截图 / 下载那两条专用入口才需要的。"""
    from app.core.config import settings
    from app.domain.assets import importer

    monkeypatch.setattr(importer, "MAX_UPLOAD_BYTES", 8)
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    too_big = client.post(
        "/api/assets/import",
        data={"workspace_id": ws["id"]},
        files={"file": ("large.png", b"x" * 9, "image/png")},
    )
    assert too_big.status_code == 413, too_big.text
    listed = client.get(f"/api/assets?workspace_id={ws['id']}").json()
    assert listed["items"] == [] and listed["total"] == 0
    leftovers = [p for p in (settings.media_dir / "assets" / ws["id"]).rglob("*") if p.is_file()] if (settings.media_dir / "assets" / ws["id"]).exists() else []
    assert leftovers == []


def test_同内容重新导入_继承AI标记与克隆音色_不继承中间产物身份(tmp_path) -> None:
    """同内容继承内容级出处(AI 标记 / 克隆音色),但 `intermediate` 是这一次登记的用途,由调用方决定。"""
    from app.core.db import SessionLocal
    from app.db.models import Asset
    from app.domain.assets.importer import register_file_asset

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    source = tmp_path / "same.heic"
    source.write_bytes(TINY_HEIC)
    with SessionLocal() as db:
        first = register_file_asset(
            db, workspace_id=ws, project_id=None, source_path=source, name="AI 配音",
            source="generated", ai_generated=True, voices=["voice-1"], intermediate="dub_line",
        )
        second = register_file_asset(
            db, workspace_id=ws, project_id=None, source_path=source, name="重新导入",
            source="imported",
        )
        assert second.file_key == first.file_key
        row = db.get(Asset, second.id)
        assert row is not None
        assert row.ai_generated is True
        assert row.voices == ["voice-1"]
        assert row.intermediate == "", "没声明成零件的正常登记,不能因为字节同旧行就变成中间产物"


def test_素材使用位置_列出画板格() -> None:
    """删除素材前看得见它用在哪:画板格、工作流节点、时间线片段。"""
    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    asset = client.post(
        "/api/assets/import", data={"workspace_id": ws},
        files={"file": ("used.heic", TINY_HEIC, "image/heic")},
    ).json()
    board = client.post("/api/boards", json={"workspace_id": ws, "name": "用到了"}).json()
    canvas = {
        "items": [{"id": "img", "kind": "image", "x": 0, "y": 0, "asset_id": asset["id"]}],
        "edges": [],
    }
    saved = client.patch(
        f"/api/boards/{board['id']}",
        json={"workspace_id": ws, "base_revision": board_revision(client, board["id"], ws), "canvas": canvas},
    )
    assert saved.status_code == 200, saved.text
    usage = client.get(f"/api/assets/{asset['id']}/usage")
    assert usage.status_code == 200, usage.text
    body = usage.json()
    assert [one["name"] for one in body["boards"]] == ["用到了"]
    assert body["workflows"] == [] and body["sequences"] == [] and body["clip_count"] == 0


def test_同内容导入复用文件_删到最后一份才清目录() -> None:
    """同工作区的两份相同字节只存一份文件；删掉其中一份不能让另一份变成缺文件。"""
    from app.media.paths import resolve_key
    from app.core.db import SessionLocal
    from app.db.models import Asset

    client = fresh_client()
    ws = client.post("/api/workspaces", json={"name": "W"}).json()
    first = client.post(
        "/api/assets/import", data={"workspace_id": ws["id"]},
        files={"file": ("first.heic", TINY_HEIC, "image/heic")},
    ).json()
    second = client.post(
        "/api/assets/import", data={"workspace_id": ws["id"]},
        files={"file": ("second.heic", TINY_HEIC, "image/heic")},
    ).json()
    assert first["file_key"] == second["file_key"]
    path = resolve_key(first["file_key"])
    assert path.is_file()
    with SessionLocal() as db:
        rows = db.query(Asset).filter(Asset.workspace_id == ws["id"]).all()
        assert len(rows) == 2
        assert all(row.content_sha256 for row in rows)

    assert client.delete(f"/api/assets/{first['id']}").status_code == 204
    assert path.is_file(), "还有一份素材在用，文件不能被删"
    assert client.get(f"/api/assets/{second['id']}/file").status_code == 200
    assert client.delete(f"/api/assets/{second['id']}").status_code == 204
    assert not path.exists(), "最后一份删掉后目录清掉"
