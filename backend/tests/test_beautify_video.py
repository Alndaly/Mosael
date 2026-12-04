"""人像局部美颜(ADR 0117 §6 第 7 步)钉住这几条:

1. 蒙版只落在**额头和两颊的肤色**上,眼睛和嘴一定不碰 —— 用合成脸框量几何,不依赖真脸;
2. 档位只认 light / medium / strong,排队之前就判掉;
3. 只有视频能排这个任务,产出是一份**新**素材;
4. 没有人脸也照样产出(原样副本),`applied=False`、`faces=0` —— 行为可预期;
5. ffmpeg 那条链真能跑通(合成画面 + 注入脸框),原文件逐字节不变。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from app.media import beautify
from app.media.probe import probe_has_audio, probe_media

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg required")

SKIN_BGR = (144, 176, 224)  # RGB(224, 176, 144) 的 BGR 写法


def test_人脸检测模型随包可用() -> None:
    assert beautify._YUNET_MODEL.is_file(), "YuNet 模型没随包带;OpenCV 5 已经没有 Haar 级联了"
    assert beautify._detector() is not None


def _workspace(client) -> str:
    return client.post("/api/workspaces", json={"name": "美颜"}).json()["id"]


def _import(client, workspace_id: str, name: str, data: bytes, mime: str) -> dict:
    return client.post(
        "/api/assets/import",
        data={"workspace_id": workspace_id},
        files={"file": (name, data, mime)},
    ).json()


def _skin_video(path: Path, width: int = 320, height: int = 240) -> None:
    """1.2 秒的纯肤色画面 + 正弦音轨:人脸由注入的检测器"找到"。"""
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c=0xE0B090:s={width}x{height}:r=25:d=1.2",
            "-f", "lavfi", "-i", "sine=f=440:d=1.2",
            "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
        ],
        check=True,
    )


def _fake_faces(frame: np.ndarray, cascade=None) -> list[tuple[int, int, int, int]]:
    height, width = frame.shape[:2]
    return [(int(width * 0.25), int(height * 0.15), int(width * 0.5), int(height * 0.6))]


class Test档位:
    def test_只认三个词_空串按默认(self) -> None:
        for level in beautify.STRENGTHS:
            assert beautify.checked_strength(level) == level
        assert beautify.checked_strength("") == beautify.DEFAULT_STRENGTH
        assert beautify.checked_strength(None) == beautify.DEFAULT_STRENGTH

    def test_不认得的档位说清楚(self) -> None:
        from app.media.beautify import BeautifyError

        with pytest.raises(BeautifyError) as caught:
            beautify.checked_strength("extreme")
        assert caught.value.key == "beautifyErr_badStrength"

    def test_接口不认得的档位是_422(self) -> None:
        from tests.util import fresh_client

        client = fresh_client()
        ws = _workspace(client)
        video = _import(client, ws, "face.mp4", b"video", "video/mp4")
        response = client.post(f"/api/assets/{video['id']}/beautify", json={"strength": "extreme"})
        assert response.status_code == 422


class Test蒙版几何:
    def test_只落在额头和两颊_眼睛嘴不碰(self) -> None:
        x, y, w, h = 60, 40, 120, 120
        mask = beautify.elliptical_face_mask((240, 240), [(x, y, w, h)])
        cx = x + w // 2
        # 额头、左右脸颊
        assert mask[y + int(h * 0.10), cx] > 0
        assert mask[y + int(h * 0.58), cx - int(w * 0.24)] > 0
        assert mask[y + int(h * 0.58), cx + int(w * 0.24)] > 0
        # 眼睛带整条挖掉、嘴挖掉、脸框外全黑
        assert mask[y + int(h * 0.40), cx] == 0
        assert mask[y + int(h * 0.76), cx] == 0
        assert mask[5, 5] == 0

    def test_和肤色范围相交_不是肤色的地方不着色(self) -> None:
        skin = np.full((240, 240, 3), SKIN_BGR, np.uint8)
        boxes = [(60, 40, 120, 120)]
        assert beautify.build_face_mask(skin, boxes, blur=1).any()

        blue = np.full((240, 240, 3), (255, 0, 0), np.uint8)
        assert not beautify.build_face_mask(blue, boxes, blur=1).any()

    def test_没有脸框就是全黑(self) -> None:
        assert not beautify.elliptical_face_mask((120, 160), []).any()


class Test接口与任务:
    def test_只给视频排任务_原素材不动(self) -> None:
        from tests.util import fresh_client

        client = fresh_client()
        ws = _workspace(client)
        video = _import(client, ws, "face.mp4", b"video", "video/mp4")

        # 后台线程不在 API 契约用例里读假视频;编码链有下面的真 ffmpeg 用例。
        with patch("app.domain.jobs.threading.Thread") as thread:
            response = client.post(f"/api/assets/{video['id']}/beautify", json={"strength": "strong"})
        assert response.status_code == 200, response.text
        job = response.json()
        assert job["kind"] == "beautify_video"
        assert job["payload"]["asset_id"] == video["id"]
        assert job["payload"]["strength"] == "strong"
        assert thread.called

        items = client.get(f"/api/assets?workspace_id={ws}").json()["items"]
        assert len(items) == 1 and items[0]["id"] == video["id"]

        image = _import(client, ws, "still.png", b"\x89PNG\r\n\x1a\n", "image/png")
        rejected = client.post(f"/api/assets/{image['id']}/beautify", json={})
        assert rejected.status_code == 422

    def test_智能体工具先确认再排同类任务(self) -> None:
        from tests.util import fresh_client

        client = fresh_client()
        ws = _workspace(client)
        video = _import(client, ws, "face.mp4", b"video", "video/mp4")
        card = client.post(
            "/api/confirmations",
            json={
                "workspace_id": ws,
                "tool": "beautify_video",
                "payload": {"asset_id": video["id"], "strength": "light"},
            },
        )
        assert card.status_code == 200, card.text
        pending = card.json()
        assert pending["permission"] == "render-cost"
        assert "原视频不变" in pending["summary"]

        with patch("app.domain.jobs.threading.Thread") as thread:
            approved = client.post(f"/api/confirmations/{pending['id']}/approve").json()
        assert approved["status"] == "executed", approved.get("error")
        assert approved["result"]["source_asset_id"] == video["id"]
        assert thread.called

    def test_非视频的美颜卡在开卡之前拒(self) -> None:
        from tests.util import fresh_client

        client = fresh_client()
        ws = _workspace(client)
        image = _import(client, ws, "still.png", b"\x89PNG\r\n\x1a\n", "image/png")
        card = client.post(
            "/api/confirmations",
            json={"workspace_id": ws, "tool": "beautify_video", "payload": {"asset_id": image["id"]}},
        )
        assert card.status_code == 422


class Test真的处理:
    @needs_ffmpeg
    def test_注入脸框后端到端产出可播放的新视频_原文件不动(self, tmp_path: Path, monkeypatch) -> None:
        source = tmp_path / "source.mp4"
        _skin_video(source)
        before = source.read_bytes()
        output = tmp_path / "out.mp4"
        monkeypatch.setattr(beautify, "detect_faces", _fake_faces)

        result = beautify.beautify_video(source, output, strength="medium")

        assert result.faces >= 1
        assert result.applied is True
        assert output.is_file() and output.stat().st_size > 0
        assert source.read_bytes() == before, "美颜不应改原视频"
        info = probe_media(output)
        assert 1.0 < float(info.get("duration") or 0) < 1.6
        assert probe_has_audio(output), "原音轨要留着"

    @needs_ffmpeg
    def test_没有人脸也产出原样副本(self, tmp_path: Path, monkeypatch) -> None:
        source = tmp_path / "source.mp4"
        _skin_video(source)
        monkeypatch.setattr(beautify, "detect_faces", lambda frame, cascade=None: [])

        result = beautify.beautify_video(source, tmp_path / "out.mp4")

        assert result.faces == 0
        assert result.applied is False
        assert (tmp_path / "out.mp4").is_file()
        assert probe_has_audio(tmp_path / "out.mp4")


    @needs_ffmpeg
    def test_高分辨率源把蒙版拉到成片尺寸再合成(self, tmp_path: Path, monkeypatch) -> None:
        source = tmp_path / "hd.mp4"
        _skin_video(source, width=1280, height=720)
        output = tmp_path / "hd-out.mp4"
        monkeypatch.setattr(beautify, "detect_faces", _fake_faces)

        result = beautify.beautify_video(source, output, strength="strong")
        assert result.applied is True
        width, height = probe_media(output).get("width"), probe_media(output).get("height")
        assert (width, height) == (1280, 720)
