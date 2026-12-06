from __future__ import annotations

import pytest

from app.ai.providers import get_generation_adapter
from app.ai.providers.contracts.generation import FIRST_FRAME, LAST_FRAME, REFERENCE_AUDIO, REFERENCE_IMAGE, REFERENCE_VIDEO, SOURCE_VIDEO, SourceAsset
import httpx

from app.ai.providers.contracts.generation import (
    GenerationRequest,
    GenerationAdapterContext,
    GenerationAdapterError,
    metering_from_request,
    sanitize_adapter_error,
    source_values,
)
from app.ai.providers.adapters.shared.errors import adapter_http_error
from app.ai.media_transfer import DownloadedBytes
from app.ai.providers.adapters.kuaishou.kling.video import build_submit_payload as kling_payload, extract_video_url as extract_kling_video_url
from app.ai.providers.adapters.openai.image import (
    OpenAIImageAdapter,
    build_edit_fields as openai_edit_fields,
    build_submit_payload as openai_payload,
    extract_image_bytes,
)
from app.ai.providers.adapters.alibaba.dashscope.connection import DASHSCOPE_BASE, task_api_base
from app.ai.providers.adapters.alibaba.dashscope.image import (
    MULTIMODAL_PATH,
    QwenImageAdapter,
    build_multimodal_payload as qwen_multimodal_payload,
    build_submit_payload as qwen_payload,
    download_results,
    extract_result_urls,
    resolve_multimodal_base,
)
from app.ai.providers.adapters.bytedance.ark.video import (
    build_submit_payload as seedance_payload,
    extract_video_url,
)
from app.ai.providers.adapters.google import omni
from app.ai.providers.adapters.evolink.generation import (
    _upload as evolink_upload,
    build_image_payload as evolink_image_payload,
    build_video_payload as evolink_video_payload,
    collect_media_urls as evolink_collect_media_urls,
    download_results as evolink_download_results,
    extract_result_urls as extract_evolink_result_urls,
)


def make_request(kind: str, **params) -> GenerationRequest:
    return GenerationRequest(kind=kind, model="m", prompt="a calm mountain lake", parameters=params)


def test_registry_resolves_providers() -> None:
    assert get_generation_adapter("alibaba", "image") is not None
    assert get_generation_adapter("bytedance", "video") is not None
    assert get_generation_adapter("google", "video") is not None
    assert get_generation_adapter("kuaishou", "video") is not None
    assert get_generation_adapter("openai", "image") is not None
    assert get_generation_adapter("openai-compatible", "image") is not None
    assert get_generation_adapter("evolink", "image") is not None
    assert get_generation_adapter("evolink", "video") is not None
    assert get_generation_adapter("mock", "image") is None
    assert get_generation_adapter("mock", "video") is None
    assert get_generation_adapter("nope", "image") is None


def test_guardrails_reject_out_of_bounds() -> None:
    # 按「是哪一种」断言(文案 key),不按措辞:措辞随界面语言变。
    provider = get_generation_adapter("alibaba", "image")
    with pytest.raises(GenerationAdapterError) as err:
        provider.validate_request(make_request("image", num_images=9))
    assert err.value.key == "providerErr_numImagesRange"
    video = get_generation_adapter("bytedance", "video")
    with pytest.raises(GenerationAdapterError) as err:
        video.validate_request(make_request("video", duration_seconds=0))
    assert err.value.key == "providerErr_durationInvalid"
    with pytest.raises(GenerationAdapterError) as err:
        video.validate_request(make_request("video", resolution=""))
    assert err.value.key == "providerErr_resolutionEmpty"
    # 提示词要不要写不归契约层的形状校验管:模型在描述符里说(`prompt`),提交前的漏斗统一判 ——
    # 这里再按种类拦一次,就会把声明了不收提示词的模型(放大工作流)挡在门外。
    video.validate_request(GenerationRequest(kind="video", model="m", prompt="  "))


def test_openai_image_advanced_parameters_are_sent_by_generation_and_edit() -> None:
    parameters = {
        "quality": "high",
        "background": "transparent",
        "output_format": "webp",
        "moderation": "low",
        "complexity": "medium",
    }
    request = GenerationRequest(kind="image", model="gpt-image-2.6-flare", prompt="x", parameters=parameters)
    for payload in (openai_payload(request), openai_edit_fields(request)):
        for key, value in parameters.items():
            assert payload[key] == value


def test_evolink_uses_gateway_parameter_names_and_wider_video_limits() -> None:
    request = GenerationRequest(
        kind="video",
        model="seedance-1.5-pro",
        prompt="a runner in a park",
        parameters={
            "duration_seconds": 12,
            "resolution": "1080p",
            "aspect_ratio": "9:16",
            "generate_audio": True,
            "first_frame_url": "https://files.example/first.jpg",
            "last_frame_url": "https://files.example/last.jpg",
        },
    )
    assert evolink_video_payload(request) == {
        "model": "seedance-1.5-pro",
        "prompt": "a runner in a park",
        "duration": 12,
        "quality": "1080p",
        "aspect_ratio": "9:16",
        "generate_audio": True,
        "image_urls": ["https://files.example/first.jpg", "https://files.example/last.jpg"],
    }
    provider = get_generation_adapter("evolink", "video")
    provider.validate_request(make_request("video", duration_seconds=30, resolution="4k"))
    with pytest.raises(GenerationAdapterError) as err:
        provider.validate_request(make_request("video", duration_seconds=31))
    assert err.value.key == "providerErr_durationRange" and err.value.params == {"min": 2, "max": 30}
    # 万相 3.0 / 2.6 的 2 秒、Gemini Omni 的 360p、MiniMax 的 768p / 2k 都在网关协议范围里。
    provider.validate_request(make_request("video", duration_seconds=2, resolution="360p"))
    provider.validate_request(make_request("video", duration_seconds=4, resolution="2k"))


def test_evolink_start_end_frame_models_send_image_start_and_image_end() -> None:
    """描述符说 `frame_fields: start_end` 的型号(可灵 4、万相 3.0 …):首尾帧走两个单独字段，参考图仍是 image_urls。"""
    from app.ai.providers.contracts.generation import FRAME_FIELDS_START_END

    request = GenerationRequest(
        kind="video",
        model="kling-v4-image-to-video",
        prompt="p",
        parameters={"first_frame_url": "https://files.example/first.jpg",
                    "last_frame_url": "https://files.example/last.jpg"},
        frame_fields=FRAME_FIELDS_START_END,
    )
    payload = evolink_video_payload(request)
    assert payload["image_start"] == "https://files.example/first.jpg"
    assert payload["image_end"] == "https://files.example/last.jpg"
    assert "image_urls" not in payload
    # 同一个模型名、缺省形状:仍按位置进 image_urls —— 形状由描述符说，不由模型名猜。
    default = evolink_video_payload(GenerationRequest(kind="video", model="kling-v4-image-to-video", prompt="p",
                                                      parameters=dict(request.parameters)))
    assert default["image_urls"] == ["https://files.example/first.jpg", "https://files.example/last.jpg"]


def test_evolink_image_payload_preserves_all_reference_urls() -> None:
    request = GenerationRequest(
        kind="image",
        model="gpt-image-1.5",
        prompt="edit the coat",
        parameters={
            "size": "1024*1536",
            "num_images": 2,
            "reference_image_url": ["https://files.example/a.png", "https://files.example/b.png"],
        },
    )
    assert evolink_image_payload(request) == {
        "model": "gpt-image-1.5",
        "prompt": "edit the coat",
        "size": "1024x1536",
        "n": 2,
        "image_urls": ["https://files.example/a.png", "https://files.example/b.png"],
    }


def test_qwen_prompt_extension_is_sent_explicitly_on_both_endpoints() -> None:
    text = GenerationRequest(
        kind="image", model="wan2.2-t2i-plus", prompt="draw", parameters={"prompt_extend": False}
    )
    assert qwen_payload(text)["parameters"]["prompt_extend"] is False

    pro = GenerationRequest(
        kind="image",
        model="qwen-image-2.0-pro",
        prompt="edit",
        parameters={"prompt_extend": False, "reference_image_url": "https://x/a.png"},
    )
    assert qwen_multimodal_payload(pro)["parameters"]["prompt_extend"] is False


def test_qwen_image_2x_text_to_image_takes_the_multimodal_endpoint() -> None:
    """Qwen-Image 2.x 一个 id 文生图、编辑两用(接口原话 `0 images = T2I mode`),
    文生图也走同步多模态接口;别的模型不挂参考图仍走异步文生图。"""
    from app.ai.providers.adapters.alibaba.dashscope.image import uses_multimodal_endpoint

    assert uses_multimodal_endpoint(GenerationRequest(kind="image", model="qwen-image-2.0-pro", prompt="p"))
    assert not uses_multimodal_endpoint(GenerationRequest(kind="image", model="wan2.2-t2i-plus", prompt="p"))
    assert uses_multimodal_endpoint(GenerationRequest(
        kind="image", model="wan2.2-t2i-plus", prompt="p", parameters={"reference_image_url": "https://x/a.png"},
    ))
    payload = qwen_multimodal_payload(GenerationRequest(kind="image", model="qwen-image-2.0-pro", prompt="海边",
                                                        parameters={"size": "1024x1024"}))
    assert payload["input"]["messages"][0]["content"] == [{"text": "海边"}]
    assert payload["parameters"]["size"] == "1024*1024"


def test_evolink_uploads_local_inputs_in_semantic_role_order(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    first = tmp_path / "first.png"
    last = tmp_path / "last.png"
    reference = tmp_path / "reference.png"
    for path in (first, last, reference):
        path.write_bytes(path.stem.encode())
    request = GenerationRequest(
        kind="video",
        model="seedance-1.5-pro",
        prompt="move",
        sources=(
            SourceAsset(role=REFERENCE_IMAGE, path=reference),
            SourceAsset(role=LAST_FRAME, path=last),
            SourceAsset(role=FIRST_FRAME, path=first),
        ),
    )
    monkeypatch.setattr(
        "app.ai.providers.adapters.evolink.generation._upload",
        lambda path, _context, **_kwargs: f"https://files.example/{path.name}",
    )
    urls = evolink_collect_media_urls(request, GenerationAdapterContext("p", "evolink", "key"))["image_urls"]
    assert urls == [
        "https://files.example/first.png",
        "https://files.example/last.png",
        "https://files.example/reference.png",
    ]


def test_evolink_collects_video_and_audio_urls_with_edit_target_first(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """视频编辑/续写的 video_urls **第一位必须是被处理的那段**(文档原文:the first video is
    the video being edited)。按"先收集到的在前"排的话,参考视频一多,被编辑的就可能不在首位 ——
    不报错,只是编辑了错的那段。"""
    target = tmp_path / "target.mp4"
    extra = tmp_path / "extra.mp4"
    bgm = tmp_path / "bgm.mp3"
    for path in (target, extra, bgm):
        path.write_bytes(path.stem.encode())
    request = GenerationRequest(
        kind="video",
        model="seedance-2.5-video-edit",
        prompt="edit",
        sources=(
            SourceAsset(role=REFERENCE_VIDEO, path=extra),
            SourceAsset(role=SOURCE_VIDEO, path=target),
            SourceAsset(role=REFERENCE_AUDIO, path=bgm),
        ),
    )
    monkeypatch.setattr(
        "app.ai.providers.adapters.evolink.generation._upload",
        lambda path, _context, **_kwargs: f"https://files.example/{path.name}",
    )
    media = evolink_collect_media_urls(request, GenerationAdapterContext("p", "evolink", "key"))
    assert media["video_urls"] == ["https://files.example/target.mp4", "https://files.example/extra.mp4"]
    assert media["audio_urls"] == ["https://files.example/bgm.mp3"]

    payload = evolink_video_payload(request, [], media["video_urls"], media["audio_urls"])
    assert payload["video_urls"] == ["https://files.example/target.mp4", "https://files.example/extra.mp4"]
    assert payload["audio_urls"] == ["https://files.example/bgm.mp3"]
    assert "image_urls" not in payload


def test_evolink_mixed_external_and_local_sources_keep_role_order(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """不能先收完全部外链再收本地文件；那会把远端参考片段排到本地待编辑视频之前。"""
    target = tmp_path / "target.mp4"
    first = tmp_path / "first.png"
    target.write_bytes(b"target")
    first.write_bytes(b"first")
    request = GenerationRequest(
        kind="video",
        model="seedance-2.5-video-edit",
        prompt="edit",
        parameters={
            "reference_video_url": "https://remote.example/reference.mp4",
            "last_frame_url": "https://remote.example/last.png",
        },
        sources=(
            SourceAsset(role=SOURCE_VIDEO, path=target),
            SourceAsset(role=FIRST_FRAME, path=first),
        ),
    )
    monkeypatch.setattr(
        "app.ai.providers.adapters.evolink.generation._upload",
        lambda path, _context, **_kwargs: f"https://upload.example/{path.name}",
    )

    media = evolink_collect_media_urls(request, GenerationAdapterContext("p", "evolink", "key"))

    assert media["video_urls"] == [
        "https://upload.example/target.mp4",
        "https://remote.example/reference.mp4",
    ]
    assert media["image_urls"] == [
        "https://upload.example/first.png",
        "https://remote.example/last.png",
    ]


def test_shared_source_values_combine_external_and_local_inputs(tmp_path) -> None:
    """所有使用共享 source_values 的引擎都必须同时收到 URL 与素材库输入。"""
    local = tmp_path / "local.png"
    local.write_bytes(b"local")
    request = GenerationRequest(
        kind="image",
        model="m",
        prompt="edit",
        parameters={"reference_image_url": "https://remote.example/reference.png"},
        sources=(SourceAsset(role=REFERENCE_IMAGE, path=local),),
    )

    assert source_values(request, REFERENCE_IMAGE) == (
        "https://remote.example/reference.png",
        "data:image/png;base64,bG9jYWw=",
    )


def test_evolink_non_image_uploads_skip_browser_normalization(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """参考视频/音频原样上传:它们不是图片,浏览器归一化既不适用也会失败。"""
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"mp4")

    def fail_normalization(_path, _directory):
        raise AssertionError("视频走了图片归一化")

    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {"success": True, "data": {"file_url": "https://files.example/clip.mp4"}}

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def post(self, path: str, **kwargs):
            captured["files"] = kwargs["files"]
            return FakeResponse()

    monkeypatch.setattr("app.ai.providers.adapters.evolink.generation.browser_compatible_image", fail_normalization)
    monkeypatch.setattr("app.ai.providers.adapters.evolink.generation.RetryingClient", FakeClient)

    url = evolink_upload(clip, GenerationAdapterContext("p", "evolink", "secret"), image=False)
    assert url == "https://files.example/clip.mp4"
    assert captured["files"]["file"][2] == "video/mp4"


def test_evolink_upload_reuses_browser_image_normalization(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "source.heic"
    preview = tmp_path / "browser-preview.jpg"
    source.write_bytes(b"heic")
    preview.write_bytes(b"jpeg")
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {"success": True, "data": {"file_url": "https://files.example/preview.jpg"}}

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            captured["client"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def post(self, path: str, **kwargs):
            captured["path"] = path
            captured["files"] = kwargs["files"]
            return FakeResponse()

    monkeypatch.setattr(
        "app.ai.providers.adapters.evolink.generation.browser_compatible_image",
        lambda path, directory: (preview, "image/jpeg"),
    )
    monkeypatch.setattr("app.ai.providers.adapters.evolink.generation.RetryingClient", FakeClient)

    url = evolink_upload(source, GenerationAdapterContext("p", "evolink", "secret"))

    assert url == "https://files.example/preview.jpg"
    assert captured["path"] == "/api/v1/files/upload/stream"
    assert captured["files"] == {"file": ("browser-preview.jpg", b"jpeg", "image/jpeg")}


def test_evolink_task_terminal_states() -> None:
    assert extract_evolink_result_urls({"status": "processing", "progress": 40}) is None
    assert extract_evolink_result_urls(
        {
            "status": "completed",
            "results": ["https://cdn.example/a.mp4"],
            "result_data": [{"video_url": "https://cdn.example/b.mp4"}],
        }
    ) == ["https://cdn.example/a.mp4", "https://cdn.example/b.mp4"]
    with pytest.raises(GenerationAdapterError, match="policy rejected"):
        extract_evolink_result_urls(
            {"status": "failed", "error": {"code": "content_policy", "message": "policy rejected"}}
        )


def test_evolink_results_use_shared_atomic_transfer_and_content_type_suffix(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, str]] = []

    def fake_download(url, target, **_kwargs):
        calls.append((url, target.name))
        target.write_bytes(b"image")
        return "image/webp"

    monkeypatch.setattr("app.ai.providers.adapters.evolink.generation.download_to_path", fake_download)
    targets = evolink_download_results(["https://cdn.example/no-extension"], tmp_path, "image")

    assert calls == [("https://cdn.example/no-extension", "generated-1.download")]
    assert targets == [tmp_path / "generated-1.webp"]
    assert targets[0].read_bytes() == b"image"


def test_generation_metering_estimates_prompt_tokens() -> None:
    units = metering_from_request(
        GenerationRequest(
            kind="image",
            model="qwen-image-2.0-pro",
            prompt="海边散步的女孩",
            negative_prompt="low quality",
            parameters={"num_images": 2, "size": "1024x1024"},
        )
    )
    assert units["images"] == 2
    assert units["input_characters"] > 0
    assert units["input_tokens"] > 0
    assert units["total_tokens"] == units["input_tokens"]
    assert units["token_estimate"] is True


def test_qwen_payload_shape() -> None:
    request = GenerationRequest(
        kind="image", model="wan2.2-t2i-plus", prompt="p", negative_prompt="n",
        parameters={"size": "1024x576", "num_images": 2, "seed": 7},
    )
    payload = qwen_payload(request)
    assert payload["model"] == "wan2.2-t2i-plus"
    assert payload["input"] == {"prompt": "p", "negative_prompt": "n"}
    assert payload["parameters"] == {"size": "1024*576", "n": 2, "seed": 7}


def test_qwen_edit_payload_uses_uploaded_reference_image(tmp_path) -> None:
    source = tmp_path / "source.png"
    source.write_bytes(b"image-bytes")
    request = GenerationRequest(
        kind="image",
        model="qwen-image-2.0-pro",
        prompt="把女孩变成男孩",
        negative_prompt="low quality",
        parameters={"num_images": 1, "size": "1024x1024", "seed": 9},
        sources=tuple(SourceAsset(role=REFERENCE_IMAGE, path=p) for p in (source,)),
    )
    payload = qwen_multimodal_payload(request)
    content = payload["input"]["messages"][0]["content"]
    assert payload["model"] == "qwen-image-2.0-pro"
    assert content == [
        {"image": "data:image/png;base64,aW1hZ2UtYnl0ZXM="},
        {"text": "把女孩变成男孩"},
    ]
    assert payload["parameters"] == {
        "n": 1, "watermark": False, "negative_prompt": "low quality", "seed": 9,
        "size": "1024*1024", "prompt_extend": True,
    }


def test_qwen_image_async_tasks_follow_the_connection_base_url_normalized_to_the_native_root() -> None:
    """异步任务(文生图、万相视频)跟着连接里填的地址走,compatible-mode 剥成原生根 —— 和语音、音频同一个归一(UC-07)。"""
    context = GenerationAdapterContext(
        connection_id="p1",
        vendor_id="alibaba",
        api_key="sk-test",
        base_url="https://llm-example.cn-beijing.maas.aliyuncs.com/compatible-mode/v1",
    )
    assert task_api_base(context) == "https://llm-example.cn-beijing.maas.aliyuncs.com"
    unset = GenerationAdapterContext(connection_id="p1", vendor_id="alibaba", api_key="sk-test")
    assert task_api_base(unset) == DASHSCOPE_BASE, "没填地址时还是百炼的中国站"
    assert resolve_multimodal_base(context) == "https://llm-example.cn-beijing.maas.aliyuncs.com"

    custom = GenerationAdapterContext(
        connection_id="p1",
        vendor_id="alibaba",
        api_key="sk-test",
        options={"dashscope_base_url": "https://dashscope.example.com/"},
    )
    assert task_api_base(custom) == "https://dashscope.example.com"


def test_qwen_poll_parsing() -> None:
    assert extract_result_urls({"output": {"task_status": "RUNNING"}}) is None
    assert extract_result_urls({"output": {"task_status": "SUCCEEDED", "results": [{"url": "https://x/y.png"}]}}) == [
        "https://x/y.png"
    ]
    assert extract_result_urls(
        {"output": {"choices": [{"message": {"content": [{"image": "https://x/edit.png"}], "role": "assistant"}}]}}
    ) == ["https://x/edit.png"]
    with pytest.raises(GenerationAdapterError):
        extract_result_urls({"output": {"task_status": "FAILED"}})


def test_qwen_多张产出一张都不能少() -> None:
    """`n` 选了几就回几条,**每一条都要取**。

    此前这里 return 第一条就走 —— 用户选了 4 张、按 4 张计了费,拿回来一张,而且没有任何
    地方会报错:界面上就是安安静静地只多出一张图。
    """
    assert extract_result_urls(
        {"output": {"task_status": "SUCCEEDED", "results": [{"url": "https://x/1.png"}, {"url": "https://x/2.png"}]}}
    ) == ["https://x/1.png", "https://x/2.png"]
    assert extract_result_urls(
        {
            "output": {
                "choices": [
                    {"message": {"content": [{"image": "https://x/a.png"}, {"image": "https://x/b.png"}]}},
                ]
            }
        }
    ) == ["https://x/a.png", "https://x/b.png"]


def test_qwen_download_result_url_does_not_reuse_dashscope_headers(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_download(url: str, target, **kwargs) -> None:
        captured.update(url=url, kwargs=kwargs)
        target.write_bytes(b"png-bytes")

    monkeypatch.setattr("app.ai.providers.adapters.alibaba.dashscope.image.download_to_path", fake_download)
    signed_url = "https://dashscope-oss.example.com/out.png?Signature=abc"

    [target] = download_results([signed_url], tmp_path)

    assert captured["url"] == signed_url
    assert "trusted_headers" not in captured["kwargs"]
    assert target.read_bytes() == b"png-bytes"


def test_qwen_url_only_reference_uses_edit_endpoint(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """URL 参考图与素材库参考图是同一个领域角色，不能因为没有本地 Path 就走文生图。"""
    posted: list[tuple[str, dict[str, object]]] = []

    class FakeResponse:
        content = b"result"

        def __init__(self, payload: dict[str, object] | None = None) -> None:
            self._payload = payload or {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return self._payload

    class FakeClient:
        def __init__(self, **_kwargs) -> None:
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def post(self, path: str, **kwargs) -> FakeResponse:
            posted.append((path, kwargs))
            return FakeResponse(
                {"output": {"choices": [{"message": {"content": [{"image": "https://result.example/out.png"}]}}]}}
            )

        def get(self, _url: str) -> FakeResponse:
            return FakeResponse()

    monkeypatch.setattr("app.ai.providers.adapters.alibaba.dashscope.image.RetryingClient", FakeClient)
    monkeypatch.setattr(
        "app.ai.providers.adapters.alibaba.dashscope.image.download_to_path",
        lambda _url, target, **_kwargs: target.write_bytes(b"result"),
    )
    request = GenerationRequest(
        kind="image",
        model="qwen-image-2.0-pro",
        prompt="edit",
        parameters={"reference_image_url": "https://assets.example/reference.png"},
    )

    QwenImageAdapter().generate(request, GenerationAdapterContext("p", "alibaba", "secret"), tmp_path)

    assert posted[0][0] == MULTIMODAL_PATH
    content = posted[0][1]["json"]["input"]["messages"][0]["content"]
    assert content[0] == {"image": "https://assets.example/reference.png"}


def test_seedance_payload_shape() -> None:
    request = GenerationRequest(
        kind="video",
        model="doubao-seedance-2-0-260128",
        prompt="waves",
        parameters={
            "duration_seconds": 5,
            "resolution": "720p",
            "aspect_ratio": "16:9",
            "first_frame_url": "https://x/f.png",
            "generate_audio": True,
        },
    )
    payload = seedance_payload(request)
    assert payload["model"] == "doubao-seedance-2-0-260128"
    assert payload["content"][0]["text"] == "waves"
    assert payload["content"][1]["image_url"]["url"] == "https://x/f.png"
    assert payload["content"][1]["role"] == "first_frame"
    assert payload["duration"] == 5
    assert payload["resolution"] == "720p"
    assert "ratio" not in payload
    assert payload["generate_audio"] is True


def test_seedance_drops_parameters_no_2x_model_takes() -> None:
    """seed / camera_fixed 只有已关停的 1.x 认;2.x 的文档里没有这两项,发了也不生效。"""
    request = GenerationRequest(
        kind="video",
        model="doubao-seedance-2-5-260628",
        prompt="waves",
        parameters={"seed": 0, "camera_fixed": False},
    )
    payload = seedance_payload(request)
    assert "seed" not in payload
    assert "camera_fixed" not in payload


def test_seedance_payload_accepts_uploaded_first_frame(tmp_path) -> None:
    first_frame = tmp_path / "first.png"
    first_frame.write_bytes(b"image-bytes")
    request = GenerationRequest(
        kind="video",
        model="doubao-seedance-2-0-260128",
        prompt="waves",
        parameters={"duration_seconds": 5, "resolution": "720p", "aspect_ratio": "16:9"},
        sources=tuple(SourceAsset(role=FIRST_FRAME, path=p) for p in (first_frame,)),
    )
    payload = seedance_payload(request)
    assert payload["content"][1]["image_url"]["url"] == "data:image/png;base64,aW1hZ2UtYnl0ZXM="
    assert payload["content"][1]["role"] == "first_frame"
    assert "ratio" not in payload


def test_seedance_text_to_video_keeps_ratio_as_a_json_parameter() -> None:
    request = GenerationRequest(
        kind="video",
        model="doubao-seedance-2-5-260628",
        prompt="waves",
        parameters={"duration_seconds": 5, "resolution": "720p", "aspect_ratio": "16:9"},
    )
    payload = seedance_payload(request)
    assert payload["content"] == [{"type": "text", "text": "waves"}]
    assert payload["ratio"] == "16:9"


def test_seedance_参考素材每一份都发得出去() -> None:
    """挂九张参考图就该发九张。此前走单数的 source_value,只发得出第一张 ——
    不报错,只是效果不对,而且界面上看不出少了八张。"""
    request = GenerationRequest(
        kind="video",
        model="doubao-seedance-2-0-260128",
        prompt="waves",
        parameters={
            "reference_image_url": ["https://x/a.png", "https://x/b.png", "https://x/c.png"],
            "reference_video_url": "https://x/v.mp4",
            "reference_audio_url": "https://x/a.mp3",
        },
    )
    content = seedance_payload(request)["content"]
    images = [one for one in content if one.get("role") == "reference_image"]
    assert [one["image_url"]["url"] for one in images] == ["https://x/a.png", "https://x/b.png", "https://x/c.png"]
    # 类型要跟着角色走 —— 接口会校验这一对配不配(`role=... invalid for type=...`)。
    assert [one["type"] for one in content if one.get("role") == "reference_video"] == ["video_url"]
    assert [one["type"] for one in content if one.get("role") == "reference_audio"] == ["audio_url"]


def test_seedance_poll_parsing() -> None:
    assert extract_video_url({"status": "running"}) is None
    assert extract_video_url({"status": "succeeded", "content": {"video_url": "https://x/v.mp4"}}) == "https://x/v.mp4"
    assert extract_video_url({"status": "succeeded", "output": {"video_url": "https://x/out.mp4"}}) == "https://x/out.mp4"
    with pytest.raises(GenerationAdapterError):
        extract_video_url({"status": "failed"})


def test_openai_image_payload_and_parsing() -> None:
    request = GenerationRequest(
        kind="image",
        model="gpt-image-2",
        prompt="p",
        parameters={"size": "1024*576", "num_images": 2, "quality": "high"},
    )
    payload = openai_payload(request)
    assert payload == {"model": "gpt-image-2", "prompt": "p", "n": 2, "size": "1024x576", "quality": "high"}
    assert extract_image_bytes({"data": [{"b64_json": "aGk="}]}) == [b"hi"]
    # n 是几就有几条 —— 只读 data[0] 的话,多出来的那几张连同它们的钱一起消失。
    assert extract_image_bytes({"data": [{"b64_json": "aGk="}, {"b64_json": "eW8="}]}) == [b"hi", b"yo"]
    with pytest.raises(GenerationAdapterError):
        extract_image_bytes({"data": []})


def test_openai_image_edit_fields_only_forward_declared_parameters() -> None:
    request = GenerationRequest(
        kind="image",
        model="gpt-image-2",
        prompt="edit it",
        # input_fidelity is deliberately not part of the shared model descriptor yet: it is edit-only,
        # while this contract currently describes parameters at model level rather than operation level.
        parameters={"size": "1024*1024", "num_images": 2, "quality": "high", "input_fidelity": "high"},
    )
    assert openai_edit_fields(request) == {
        "model": "gpt-image-2",
        "prompt": "edit it",
        "n": "2",
        "size": "1024x1024",
        "quality": "high",
    }


def test_openai_url_only_reference_uses_edit_endpoint_without_forwarding_api_key(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Canonical reference_image URLs must behave like local references and be fetched cleanly."""
    captured: dict[str, object] = {}

    def fake_fetch(url: str, **kwargs) -> DownloadedBytes:
        captured["source_fetch"] = (url, kwargs)
        return DownloadedBytes(b"reference", "image/png")

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self):
            return {"data": [{"b64_json": "cmVzdWx0"}]}

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            captured["api_client"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def post(self, path: str, **kwargs):
            captured["post"] = (path, kwargs)
            return FakeResponse()

    monkeypatch.setattr("app.ai.providers.adapters.openai.image.fetch_bytes", fake_fetch)
    monkeypatch.setattr("app.ai.providers.adapters.openai.image.RetryingClient", FakeClient)
    request = GenerationRequest(
        kind="image",
        model="gpt-image-2",
        prompt="edit",
        parameters={"reference_image_url": "https://assets.example/ref.png"},
    )

    result = OpenAIImageAdapter().generate(
        request, GenerationAdapterContext("p", "openai", "secret-openai-key"), tmp_path
    )

    assert captured["source_fetch"] == ("https://assets.example/ref.png", {})
    assert captured["post"][0] == "/images/edits"
    assert captured["post"][1]["files"][0][1][1] == b"reference"
    assert result.output_paths[0].read_bytes() == b"result"


def test_omni_text_only_sends_the_prompt_as_input_and_the_shape_in_response_format() -> None:
    request = GenerationRequest(
        kind="video", model="gemini-omni-1.2-flash", prompt="p",
        parameters={"aspect_ratio": "9:16", "duration_seconds": 12, "resolution": "1080p"},
    )
    assert omni.build_interaction_payload(request, []) == {
        "model": "gemini-omni-1.2-flash",
        "input": "p",
        "response_format": {"type": "video", "delivery": "uri", "aspect_ratio": "9:16", "resolution": "1080p",
                            "duration": "12s"},
        "store": True,
    }


def test_omni_images_go_first_frame_last_frame_then_references_and_references_declare_the_task(tmp_path) -> None:
    """首尾帧没有字段，只靠先后;参考图也是一串图片 —— 有参考图时声明 reference_to_video,否则一张参考图会被当成首帧。"""
    first, last = tmp_path / "first.jpg", tmp_path / "last.png"
    first.write_bytes(b"first")
    last.write_bytes(b"last")
    keyframes = GenerationRequest(
        kind="video", model="gemini-omni-1.2-flash", prompt="p",
        sources=(SourceAsset(role=LAST_FRAME, path=last), SourceAsset(role=FIRST_FRAME, path=first)),
    )
    payload = omni.build_interaction_payload(keyframes, omni._image_parts(keyframes, "sk"))
    assert payload["input"] == [
        {"type": "image", "data": "Zmlyc3Q=", "mime_type": "image/jpeg"},
        {"type": "image", "data": "bGFzdA==", "mime_type": "image/png"},
        {"type": "text", "text": "p"},
    ]
    assert "generation_config" not in payload, "首尾帧照文档的建议交给模型推断，不设 task"

    references = GenerationRequest(
        kind="video", model="gemini-omni-1.2-flash", prompt="p",
        sources=(SourceAsset(role=REFERENCE_IMAGE, path=first), SourceAsset(role=REFERENCE_IMAGE, path=last)),
    )
    payload = omni.build_interaction_payload(references, omni._image_parts(references, "sk"))
    assert len(payload["input"]) == 3
    assert payload["generation_config"] == {"video_config": {"task": "reference_to_video"}}


def test_omni_fetching_an_external_image_never_leaks_the_google_key(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_fetch(url: str, **kwargs) -> DownloadedBytes:
        captured.update(url=url, kwargs=kwargs)
        return DownloadedBytes(b"image", "image/png")

    monkeypatch.setattr(omni, "fetch_bytes", fake_fetch)
    request = GenerationRequest(
        kind="video", model="gemini-omni-1.2-flash", prompt="p",
        parameters={"first_frame_url": "https://assets.example/frame.png"},
    )
    assert omni._image_parts(request, "secret-google-key") == [
        (FIRST_FRAME, {"type": "image", "data": "aW1hZ2U=", "mime_type": "image/png"}),
    ]
    assert captured["url"] == "https://assets.example/frame.png"
    assert "trusted_headers" not in captured["kwargs"]


def test_omni_reads_the_video_from_the_model_output_step() -> None:
    video = {"type": "video", "mime_type": "video/mp4", "uri": "https://g/v1beta/files/abc-1:download?alt=media"}
    interaction = {"status": "completed", "steps": [
        {"type": "user_input", "content": [{"type": "text", "text": "p"}]},
        {"type": "thought", "content": [{"type": "thought", "text": "..."}]},
        {"type": "model_output", "content": [video]},
    ]}
    assert omni.generated_video(interaction) == video
    assert omni.file_poll_path(video["uri"]) == "/files/abc-1"
    with pytest.raises(GenerationAdapterError):
        omni.generated_video({"status": "failed", "errors": [{"code": "RESOURCE_EXHAUSTED", "message": "quota"}]})
    with pytest.raises(GenerationAdapterError):
        omni.generated_video({"status": "completed", "steps": [{"type": "model_output", "content": []}]})
    assert omni.file_ready({"state": "PROCESSING"}) is None
    assert omni.file_ready({"state": "ACTIVE"}) is True
    with pytest.raises(GenerationAdapterError):
        omni.file_ready({"state": "FAILED"})


def test_omni_generate_waits_for_the_hosted_file_then_downloads_it_with_the_key(monkeypatch, tmp_path) -> None:
    from tests.util import stub_client

    posted: list[tuple[str, dict]] = []
    polled: list[str] = []
    downloads: list[tuple[str, dict]] = []

    def fake_post(url, **kwargs):
        posted.append((url, kwargs["json"]))
        return httpx.Response(200, json={"status": "completed", "steps": [{"type": "model_output", "content": [
            {"type": "video", "uri": "https://generativelanguage.googleapis.com/v1beta/files/f1:download?alt=media"},
        ]}]}, request=httpx.Request("POST", url))

    states = iter(["PROCESSING", "ACTIVE"])

    def fake_get(url, **kwargs):
        polled.append(url)
        return httpx.Response(200, json={"state": next(states)}, request=httpx.Request("GET", url))

    def fake_download(url, target, **kwargs):
        downloads.append((url, kwargs))
        target.write_bytes(b"mp4")
        return url

    monkeypatch.setattr(omni, "RetryingClient", stub_client(get=fake_get, post=fake_post))
    monkeypatch.setattr(omni, "download_to_path", fake_download)
    monkeypatch.setattr("app.ai.providers.adapters.shared.polling.time.sleep", lambda _s: None)
    request = GenerationRequest(kind="video", model="gemini-omni-1.2-flash", prompt="p")
    context = GenerationAdapterContext("p", "google", "gk", base_url="https://generativelanguage.googleapis.com/v1beta")

    result = omni.OmniVideoAdapter().generate(request, context, tmp_path)

    assert posted[0][0] == "/interactions" and posted[0][1]["store"] is True
    assert polled == ["/files/f1", "/files/f1"]
    assert downloads[0][0] == "https://generativelanguage.googleapis.com/v1beta/files/f1:download?alt=media"
    assert downloads[0][1]["trusted_headers"] == {"x-goog-api-key": "gk"}
    assert result.output_paths[0].read_bytes() == b"mp4"


def test_omni_generate_writes_inline_video_data(monkeypatch, tmp_path) -> None:
    from tests.util import stub_client

    def fake_post(url, **kwargs):
        return httpx.Response(200, json={"status": "completed", "steps": [{"type": "model_output", "content": [
            {"type": "video", "data": "bXA0"},
        ]}]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(omni, "RetryingClient", stub_client(post=fake_post))
    request = GenerationRequest(kind="video", model="gemini-omni-1.2-flash", prompt="p")
    result = omni.OmniVideoAdapter().generate(request, GenerationAdapterContext("p", "google", "gk"), tmp_path)
    assert result.output_paths[0].read_bytes() == b"mp4"


def test_kling_payload_and_parsing() -> None:
    request = GenerationRequest(
        kind="video",
        model="kling",
        prompt="p",
        negative_prompt="n",
        parameters={"duration_seconds": 5, "resolution": "1080p", "aspect_ratio": "9:16", "first_frame_url": "https://x/i.png"},
    )
    payload = kling_payload(
        request,
        GenerationAdapterContext(None, "kuaishou", "ak", configured_model_id="kling-v3"),
    )
    assert payload == {
        "model_name": "kling-v3",
        "prompt": "p",
        "mode": "pro",
        "aspect_ratio": "9:16",
        "duration": "5",
        "negative_prompt": "n",
        "image": "https://x/i.png",
    }
    assert extract_kling_video_url({"data": {"task_status": "processing"}}) is None
    assert (
        extract_kling_video_url({"code": 0, "data": {"task_status": "succeed", "task_result": {"videos": [{"url": "https://x/v.mp4"}]}}})
        == "https://x/v.mp4"
    )
    with pytest.raises(GenerationAdapterError):
        extract_kling_video_url({"code": 1100, "message": "bad request"})


def test_kling_payload_accepts_uploaded_first_frame(tmp_path) -> None:
    first_frame = tmp_path / "first.png"
    first_frame.write_bytes(b"image-bytes")
    request = GenerationRequest(
        kind="video",
        model="kling",
        prompt="p",
        parameters={"duration_seconds": 5, "resolution": "720p", "aspect_ratio": "9:16"},
        sources=tuple(SourceAsset(role=FIRST_FRAME, path=p) for p in (first_frame,)),
    )
    payload = kling_payload(
        request,
        GenerationAdapterContext(None, "kuaishou", "ak", configured_model_id="kling-v3"),
    )
    assert payload["image"] == "data:image/png;base64,aW1hZ2UtYnl0ZXM="


def test_error_sanitization_strips_secrets() -> None:
    message = "401 for url?api_key=sk-abc123 Bearer sk-abc123 body"
    cleaned = sanitize_adapter_error(message, "sk-abc123")
    assert "sk-abc123" not in cleaned


def test_provider_http_error_includes_safe_response_body() -> None:
    request = httpx.Request("POST", "https://example.test")
    response = httpx.Response(400, request=request, text='{"error":"model sk-abc123 unsupported"}')
    exc = httpx.HTTPStatusError("bad", request=request, response=response)
    message = str(adapter_http_error("Provider", exc, "sk-abc123"))
    assert "body:" in message
    assert "unsupported" in message
    assert "sk-abc123" not in message


def test_seedream_registry_and_payload_shape(tmp_path) -> None:
    from app.ai.providers.adapters.bytedance.ark.image import build_image_payload, extract_image_url

    assert get_generation_adapter("bytedance", "image") is not None

    # 5.x:参考图走 image 数组;尺寸统一成 x 分隔
    ref = tmp_path / "ref.png"
    ref.write_bytes(b"\x89PNG\r\n\x1a\n0000")
    payload = build_image_payload(
        GenerationRequest(
            kind="image",
            model="doubao-seedream-5-5-261028",
            prompt="蓝调海边",
            parameters={"size": "2048*2048"},
            sources=tuple(SourceAsset(role=REFERENCE_IMAGE, path=p) for p in (ref,)),
        )
    )
    assert payload["model"] == "doubao-seedream-5-5-261028"
    assert payload["size"] == "2048x2048"
    assert payload["watermark"] is False
    assert isinstance(payload["image"], list) and payload["image"][0].startswith("data:image/png;base64,")
    assert "seed" not in payload

    # 不挂参考图就是文生图:不发 image;seed 不在 5.x 的参数里，给了也不发
    text_only = build_image_payload(
        GenerationRequest(kind="image", model="doubao-seedream-5-5-261028", prompt="蓝调海边",
                          parameters={"size": "1280x720", "seed": 42})
    )
    assert "image" not in text_only
    assert "seed" not in text_only

    assert extract_image_url({"data": [{"url": "https://cdn/x.png"}]}) == "https://cdn/x.png"
    with pytest.raises(GenerationAdapterError):
        extract_image_url({"data": []})
