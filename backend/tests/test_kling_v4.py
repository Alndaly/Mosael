"""可灵 4.0 / 4.0 Flash 的原生请求形状(官方 API 参考,2026-12-06)。

钉的是和 3.0 **不一样**、照抄 3.0 就会安静做错的地方:文生的提示词在顶层、参考图直接进 contents(不建主体)、
首帧排第一尾帧排最后、有首帧时不发画幅、提交后在 `/tasks` 查。**没有可灵密钥可核**,对着的是文档形状。
"""

from __future__ import annotations

from pathlib import Path

import httpx

from app.ai.providers.adapters.kuaishou.kling import v4
from app.ai.providers.adapters.kuaishou.kling import video as kling
from app.ai.providers.contracts.generation import GenerationAdapterContext, GenerationRequest
from app.domain.generation_catalog import CAPABILITY_PROFILES, known_capabilities_for

FIRST = "https://x/first.png"
LAST = "https://x/last.png"


def _request(model: str = v4.V4_MODEL, **parameters: object) -> GenerationRequest:
    return GenerationRequest(kind="video", model=model, prompt="海边奔跑", parameters=parameters)


class Test分路:
    def test_文生_图生_参考各走各的路径_型号写在路径里(self) -> None:
        assert v4.v4_endpoint(_request(), v4.V4_MODEL) == "/text-to-video/kling-4.0"
        assert v4.v4_endpoint(_request(first_frame_url=FIRST), v4.V4_MODEL) == "/image-to-video/kling-4.0"
        refs = _request(v4.V4_FLASH_MODEL, first_frame_url=FIRST, reference_image_url=["https://x/r.png"])
        assert v4.v4_endpoint(refs, v4.V4_FLASH_MODEL) == "/omni-video/kling-4.0-flash"

    def test_4_0_不走_3_0_的_contents_那条路_但同样在_tasks_查(self) -> None:
        assert v4.is_v4("kling-4.0") and v4.is_v4("Kling-4.0-Flash")
        assert not kling.uses_contents_array("kling-4.0")
        assert kling.queries_unified_tasks("kling-4.0") and kling.queries_unified_tasks("kling-v3")
        assert not kling.queries_unified_tasks("kling-v2-6")


class Test请求体:
    def test_文生的提示词在顶层(self) -> None:
        payload = v4.build_v4_payload(
            _request(duration_seconds=20, resolution="4K", aspect_ratio="21:9"), v4.V4_MODEL,
        )
        assert payload == {
            "prompt": "海边奔跑",
            "settings": {"duration": 20, "resolution": "4k", "aspect_ratio": "21:9"},
        }

    def test_图生是_contents_首帧在前尾帧在后_不发画幅(self) -> None:
        payload = v4.build_v4_payload(
            _request(first_frame_url=FIRST, last_frame_url=LAST, aspect_ratio="16:9", duration_seconds=8),
            v4.V4_MODEL,
        )
        assert payload["contents"] == [
            {"type": "prompt", "text": "海边奔跑"},
            {"type": "first_frame", "url": FIRST},
            {"type": "last_frame", "url": LAST},
        ]
        assert payload["settings"] == {"duration": 8}

    def test_参考图直接进_contents_带可点名的_id_尾帧排最后(self) -> None:
        payload = v4.build_v4_payload(
            _request(first_frame_url=FIRST, last_frame_url=LAST, reference_image_url=["https://x/a.png", "https://x/b.png"]),
            v4.V4_MODEL,
        )
        assert [(one["type"], one.get("id")) for one in payload["contents"]] == [
            ("prompt", None), ("first_frame", None), ("refer_image", "image_1"), ("refer_image", "image_2"),
            ("last_frame", None),
        ]

    def test_只有参考图时_画幅照发(self) -> None:
        payload = v4.build_v4_payload(_request(reference_image_url="https://x/a.png", aspect_ratio="9:16"), v4.V4_MODEL)
        assert payload["settings"] == {"aspect_ratio": "9:16"}

    def test_只给尾帧不成立_不发(self) -> None:
        payload = v4.build_v4_payload(_request(last_frame_url=LAST), v4.V4_MODEL)
        assert "contents" not in payload and payload["prompt"] == "海边奔跑"

    def test_不发声音开关(self) -> None:
        """4.0 没有「不出声」:文生 / 图生没有这个字段,Omni 缺省 native。"""
        payload = v4.build_v4_payload(_request(reference_image_url="https://x/a.png"), v4.V4_MODEL)
        assert "audio" not in payload["settings"]


class Test描述符:
    def test_两个型号都在内置目录里_各认各的档案(self) -> None:
        assert known_capabilities_for("kuaishou", "kling-4.0", "video") == CAPABILITY_PROFILES["kling-v4-video"]
        assert known_capabilities_for("kuaishou", "kling-4.0-flash", "video") == CAPABILITY_PROFILES["kling-v4-flash-video"]

    def test_图片合计不超过十张(self) -> None:
        for profile in ("kling-v4-video", "kling-v4-flash-video"):
            assert sum(CAPABILITY_PROFILES[profile]["source_limits"].values()) <= 10, profile

    def test_flash_只有_720p_最长_20_秒_不收尾帧(self) -> None:
        flash = CAPABILITY_PROFILES["kling-v4-flash-video"]
        assert flash["resolutions"] == ["720p"] and flash["max_duration_seconds"] == 20
        assert "last_frame" not in flash["parameter_keys"]


def test_提交后在_tasks_查到成片再下载(tmp_path: Path, monkeypatch) -> None:
    seen: list[tuple[str, str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.content))
        if request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {"id": "t1", "status": "submitted"}})
        return httpx.Response(200, json={"code": 0, "data": [
            {"id": "t1", "status": "succeeded", "outputs": [{"type": "video", "url": "https://cdn/v.mp4"}]},
        ]})

    from app.ai.providers.adapters.kuaishou.kling import connection
    from app.core.http_retry import RetryingClient

    monkeypatch.setattr(
        connection, "client",
        lambda context: RetryingClient(base_url="https://kling.test", transport=httpx.MockTransport(handler)),
    )
    downloaded: list[str] = []
    monkeypatch.setattr(kling, "download_to_path", lambda url, target: (downloaded.append(url), target.write_bytes(b"v")))
    monkeypatch.setattr("app.ai.providers.adapters.shared.polling.time.sleep", lambda _seconds: None)

    result = kling.KlingVideoAdapter().generate(
        _request(duration_seconds=10), GenerationAdapterContext(None, "kuaishou", "k"), tmp_path,
    )
    assert [(method, path) for method, path, _ in seen] == [("POST", "/text-to-video/kling-4.0"), ("GET", "/tasks")]
    assert downloaded == ["https://cdn/v.mp4"] and result.output_paths[0].read_bytes() == b"v"
