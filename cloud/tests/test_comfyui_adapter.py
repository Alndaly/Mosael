"""ComfyUI 适配器的真实 HTTP 形状、产物收集与失败边界。"""

from __future__ import annotations

import base64
import json

import httpx2
import pytest

from cloud.generation.adapters import JobContext
from cloud.generation.comfyui import ADAPTER, ComfyUIAdapter


def _config(*, prompt_binding: str | None = "6.inputs.text", seconds: int | None = None) -> dict:
    bindings: dict[str, object] = {
        "n": "5.inputs.batch_size",
        "aspect_ratio": "3.inputs.options.ratio",
        "first_frame": "10.inputs.image",
        "reference_images": {"paths": ["11.inputs.image", "12.inputs.image"]},
    }
    if prompt_binding is not None:
        bindings["prompt"] = prompt_binding
    return {
        "workflows": {
            "portrait": {
                "prompt": {
                    "3": {"inputs": {"options": {"ratio": "1:1"}}},
                    "5": {"inputs": {"batch_size": 1}},
                    "6": {"inputs": {"text": "original"}},
                    "10": {"inputs": {"image": "first.png"}},
                    "11": {"inputs": {"image": "ref-a.png"}},
                    "12": {"inputs": {"image": "ref-b.png"}},
                },
                **({"seconds": seconds} if seconds is not None else {}),
                "bindings": bindings,
            }
        }
    }


def _context(**changes: object) -> JobContext:
    values: dict[str, object] = {
        "job_id": "job-1",
        "model_id": "model-1",
        "input": {"prompt": "a cat", "n": 2, "aspect_ratio": "16:9"},
        "capability": {},
        "base_url": "https://comfy.example/",
        "upstream_model": "portrait",
        "api_key": "secret",
        "config": _config(),
    }
    values.update(changes)
    return JobContext(**values)  # type: ignore[arg-type]


def test_submit_binds_graph_without_mutating_config_and_authenticates():
    seen: dict[str, object] = {}

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.read())
        return httpx2.Response(200, json={"prompt_id": "prompt-1"})

    context = _context()
    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    result = adapter.submit(context)

    assert result.status == "pending"
    assert result.provider_job_id == "prompt-1"
    assert seen["url"] == "https://comfy.example/prompt"
    assert seen["authorization"] == "Bearer secret"
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["client_id"] == "job-1"
    assert body["extra_data"] == {"preview_method": "none"}
    assert "partial_execution_targets" not in body
    graph = body["prompt"]
    assert graph["6"]["inputs"]["text"] == "a cat"
    assert graph["5"]["inputs"]["batch_size"] == 2
    assert graph["3"]["inputs"]["options"]["ratio"] == "16:9"
    assert context.config["workflows"]["portrait"]["prompt"]["6"]["inputs"]["text"] == "original"
    assert ADAPTER.name == "comfyui"


def test_submit_omits_empty_authorization_and_allows_a_promptless_workflow():
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if request.url.path.endswith("/upload/image"):
            return httpx2.Response(200, json={"name": "source.png"})
        return httpx2.Response(200, json={"prompt_id": "p"})

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    submitted = adapter.submit(_context(api_key=""))
    assert submitted.status == "pending"
    assert "authorization" not in requests[0].headers

    no_prompt = _config(prompt_binding=None)
    no_prompt["workflows"]["portrait"]["prompt"]["10"]["inputs"]["image"] = "source.png"
    no_prompt["workflows"]["portrait"]["bindings"]["reference_images"] = {
        "paths": ["10.inputs.image"], "required": True,
    }
    accepted = adapter.submit(_context(input={"reference_images": ["data:image/png;base64,QQ=="]},
                                       config=no_prompt))
    assert accepted.status == "pending", accepted.error_detail
    assert len(requests) == 3


def test_submit_generates_a_seed_when_the_workflow_declares_one():
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "seed-job"})

    config = {
        "workflows": {
            "seeded": {
                "prompt": {
                    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
                    "7": {"class_type": "PrimitiveInt", "inputs": {"value": 0}},
                },
                "bindings": {"prompt": "6.inputs.text", "seed": "7.inputs.value"},
            }
        }
    }
    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    generated = adapter.submit(_context(input={"prompt": "a cat"}, config=config, upstream_model="seeded"))
    explicit = adapter.submit(_context(input={"prompt": "a cat", "seed": 42}, config=config, upstream_model="seeded"))

    assert generated.status == "pending", generated.error_detail
    assert explicit.status == "pending", explicit.error_detail
    assert 0 <= graphs[0]["7"]["inputs"]["value"] < 2**31
    assert graphs[1]["7"]["inputs"]["value"] == 42


def test_submit_downloads_and_uploads_all_bound_images():
    uploads: list[bytes] = []
    graph: dict = {}
    source_authorization: list[str | None] = []
    encoded = base64.b64encode(b"data-image").decode()

    def handler(request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        if url.startswith("https://assets.example/"):
            source_authorization.append(request.headers.get("authorization"))
            if url.endswith("first.png"):
                return httpx2.Response(200, content=b"first-image", headers={"content-type": "image/png"})
            return httpx2.Response(200, content=b"remote-reference", headers={"content-type": "image/jpeg"})
        if url == "https://comfy.example/upload/image":
            assert request.headers["authorization"] == "Bearer secret"
            assert request.headers["content-type"].startswith("multipart/form-data; boundary=")
            uploads.append(request.read())
            return httpx2.Response(200, json={"name": f"uploaded-{len(uploads)}.png", "type": "input"})
        if url == "https://comfy.example/prompt":
            graph.update(json.loads(request.read())["prompt"])
            return httpx2.Response(200, json={"prompt_id": "images-job"})
        raise AssertionError(f"unexpected request: {request.method} {url}")

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    result = adapter.submit(_context(input={
        "prompt": "portrait",
        "first_frame": "https://assets.example/first.png",
        "reference_images": [
            f"data:image/png;base64,{encoded}",
            "https://assets.example/reference.jpg",
        ],
    }))

    assert result.status == "pending", result.error_detail
    assert result.provider_job_id == "images-job"
    assert len(uploads) == 3
    assert b'filename="first.png"' in uploads[0] and b"first-image" in uploads[0]
    assert b"data-image" in uploads[1]
    assert b'filename="reference.jpg"' in uploads[2] and b"remote-reference" in uploads[2]
    assert graph["10"]["inputs"]["image"] == "uploaded-1.png"
    assert graph["11"]["inputs"]["image"] == "uploaded-2.png"
    assert graph["12"]["inputs"]["image"] == "uploaded-3.png"
    assert source_authorization == [None, None]


def test_submit_rejects_excess_reference_images_without_dropping_them():
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("no HTTP request should be made")

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    result = adapter.submit(_context(input={
        "prompt": "three refs",
        "reference_images": ["data:image/png;base64,QQ=="] * 3,
    }))
    assert result.status == "failed"
    assert result.error_code == "comfyui_reference_images"


def test_repeated_media_is_uploaded_once_per_job_and_type_with_all_slots_preserved():
    requests: list[str] = []
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request.url.path)
        if request.method == "GET":
            assert "authorization" not in request.headers
            return httpx2.Response(200, content=b"media")
        if request.url.path == "/upload/image":
            return httpx2.Response(200, json={"name": f"upload-{requests.count('/upload/image')}"})
        body = json.loads(request.read())
        graphs.append(body["prompt"])
        return httpx2.Response(200, json={"prompt_id": "p"})

    config = _config()
    workflow = config["workflows"]["portrait"]
    workflow["prompt"]["13"] = {"class_type": "LoadVideo", "inputs": {"video": ""}}
    workflow["bindings"]["reference_videos"] = {"paths": ["13.inputs.video"]}
    shared = "https://assets.example/shared"
    inputs = {
        "first_frame": shared,
        "reference_images": ["data:image/png;base64,QQ==", shared],
        "reference_videos": [shared],
    }
    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    for i in range(2):
        result = adapter.submit(_context(job_id=f"job-{i}", config=config, input=inputs))
        assert result.status == "pending", result.error_detail
        graph = graphs[i]
        assert graph["10"]["inputs"]["image"] == graph["12"]["inputs"]["image"] == f"upload-{3 * i + 1}"
        assert graph["11"]["inputs"]["image"] == f"upload-{3 * i + 2}"
        assert graph["13"]["inputs"]["video"] == f"upload-{3 * i + 3}"
    assert requests == ["/shared", "/upload/image", "/upload/image", "/shared", "/upload/image", "/prompt"] * 2
    assert workflow["prompt"]["10"]["inputs"]["image"] == "first.png"


@pytest.mark.parametrize(
    ("later_input", "code"),
    [
        ({"size": "2:1"}, "comfyui_parameter_unbound"),
        ({"aspect_ratio": "3:4"}, "comfyui_parameter_value"),
        ({"reference_images": ["x"] * 3}, "comfyui_reference_images"),
        ({"reference_images": ["data:image/png;base64,???"]}, "comfyui_parameter_value"),
        ({"reference_images": ["https://"]}, "comfyui_parameter_value"),
        ({"reference_images": [None]}, "comfyui_parameter_value"),
    ],
)
def test_invalid_later_input_fails_before_any_media_transfer(later_input, code):
    adapter, requests = _accepting()
    config = _config()
    config["workflows"]["portrait"]["bindings"]["aspect_ratio"] = {
        "path": "3.inputs.options.ratio",
        "choices": {"1:1": "square"},
    }
    result = adapter.submit(_context(config=config, input={"first_frame": "https://assets.example/a", **later_input}))
    assert result.error_code == code
    assert requests == []


def _accepting() -> tuple[ComfyUIAdapter, list[dict]]:
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "p"})

    return ComfyUIAdapter(transport=httpx2.MockTransport(handler)), graphs


def test_submit_fails_on_an_unbound_parameter_instead_of_dropping_it():
    """填了比例、工作流却没接这一格:此前静默丢掉、出一张写死比例的图;现在失败并说出是哪一项(ADR 0116)。"""
    adapter, graphs = _accepting()
    result = adapter.submit(_context(input={"prompt": "a cat", "size": "1024x1024"}))
    assert result.status == "failed"
    assert result.error_code == "comfyui_parameter_unbound"
    assert result.error_detail == "size"
    assert graphs == []


def test_submit_lets_a_single_image_through_without_a_count_binding():
    adapter, graphs = _accepting()
    config = _config()
    del config["workflows"]["portrait"]["bindings"]["n"]
    result = adapter.submit(_context(input={"prompt": "a cat", "n": 1}, config=config))
    assert result.status == "pending", result.error_detail
    assert graphs[0]["5"]["inputs"]["batch_size"] == 1


def test_submit_translates_choices_into_node_values_and_rejects_others():
    adapter, graphs = _accepting()
    config = _config()
    config["workflows"]["portrait"]["bindings"]["aspect_ratio"] = {
        "path": "3.inputs.options.ratio", "choices": {"16:9": "16:9 (Widescreen)", "1:1": "1:1 (Square)"},
    }
    accepted = adapter.submit(_context(config=config))
    rejected = adapter.submit(_context(input={"prompt": "a cat", "aspect_ratio": "5:4"}, config=config))

    assert accepted.status == "pending", accepted.error_detail
    assert graphs[0]["3"]["inputs"]["options"]["ratio"] == "16:9 (Widescreen)"
    assert rejected.status == "failed"
    assert rejected.error_code == "comfyui_parameter_value"
    assert len(graphs) == 1


def test_parameters_come_from_the_same_bindings_the_graph_is_written_with():
    adapter = ComfyUIAdapter()
    described = adapter.parameters("image", "portrait", _config())
    assert described == {
        "modes": ["text-to-image", "image-to-image"],
        "prompt": "required",
        "parameter_keys": ["num_images", "aspect_ratio", "first_frame", "reference_image"],
        "source_limits": {"first_frame": 1, "reference_image": 2},
    }
    assert adapter.parameters("image", "missing", _config()) is None
    broken = _config()
    broken["workflows"]["portrait"]["bindings"]["n"] = 5
    assert adapter.parameters("image", "portrait", broken) is None


def test_poll_returns_running_then_downloads_every_output_with_usage():
    history_calls = 0
    views: list[httpx2.Request] = []
    media = {
        "one.png": (b"png", "image/png"),
        "two.gif": (b"gif", "image/gif"),
        "movie.mp4": (b"mp4", "application/octet-stream"),
        "sound.wav": (b"wav", "audio/wav"),
    }

    def handler(request: httpx2.Request) -> httpx2.Response:
        nonlocal history_calls
        if request.url.path == "/history/prompt-1":
            history_calls += 1
            assert request.headers["authorization"] == "Bearer secret"
            if history_calls == 1:
                return httpx2.Response(200, json={"prompt-1": {"status": {"completed": False}}})
            return httpx2.Response(200, json={
                "prompt-1": {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {
                        "9": {
                            "images": [{"filename": "one.png", "subfolder": "out", "type": "output"}],
                            "gifs": [{"filename": "two.gif", "subfolder": "", "type": "output"}],
                        },
                        "10": {"videos": [{"filename": "movie.mp4", "type": "output"}]},
                        "11": {"audio": [{"filename": "sound.wav", "type": "output"}]},
                    },
                }
            })
        if request.url.path == "/view":
            views.append(request)
            content, mime = media[request.url.params["filename"]]
            return httpx2.Response(200, content=content, headers={"content-type": mime})
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    context = _context(input={"prompt": "cat", "duration_seconds": 7})
    running = adapter.poll(context, "prompt-1")
    assert running.status == "running"
    assert running.provider_job_id == "prompt-1"

    finished = adapter.poll(context, "prompt-1")
    assert finished.status == "succeeded", finished.error_detail
    assert [(one.filename, one.mime, one.data) for one in finished.artifacts] == [
        ("one.png", "image/png", b"png"),
        ("two.gif", "image/gif", b"gif"),
        ("movie.mp4", "video/mp4", b"mp4"),
        ("sound.wav", "audio/wav", b"wav"),
    ]
    assert finished.usage == {"image": 2, "second": 7}
    assert len(views) == 4
    assert dict(views[0].url.params) == {"filename": "one.png", "subfolder": "out", "type": "output"}
    assert all(request.headers["authorization"] == "Bearer secret" for request in views)


def test_poll_bills_save_video_images_as_seconds_not_images():
    """`SaveVideo` 的成片放在 `images` 键里;按图片计费会把 5 秒视频收成 1 张图。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/history/video":
            return httpx2.Response(200, json={
                "video": {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {"92": {
                        "images": [{"filename": "clip.mp4", "metadata": {"kind": "video", "duration": 3.04}}],
                        "animated": [True],
                    }},
                }
            })
        return httpx2.Response(200, content=b"mp4", headers={"content-type": "video/mp4"})

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    result = adapter.poll(_context(input={"prompt": "boat", "duration_seconds": 2}), "video")
    assert result.status == "succeeded"
    assert result.usage == {"second": 2}
    assert [(one.filename, one.mime) for one in result.artifacts] == [("clip.mp4", "video/mp4")]


def test_poll_uses_default_duration_and_fails_when_success_has_no_artifacts():
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/history/video":
            return httpx2.Response(200, json={
                "video": {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {"9": {"videos": [{"filename": "movie.mp4"}]}},
                }
            })
        return httpx2.Response(200, content=b"mp4", headers={"content-type": "video/mp4"})

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    result = adapter.poll(_context(), "video")
    assert result.status == "succeeded"
    assert result.usage == {"second": 5}

    def empty_handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={
            "empty": {"status": {"status_str": "success", "completed": True}, "outputs": {}}
        })

    empty = ComfyUIAdapter(transport=httpx2.MockTransport(empty_handler)).poll(_context(), "empty")
    assert empty.status == "failed"
    assert empty.error_code == "comfyui_no_artifacts"


def test_poll_charges_the_workflow_duration_when_the_client_omits_one():
    """音频 / 视频图自己生成多久,就按多久记账;不能把 120 秒的歌按写死的 5 秒收。"""

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/history/audio":
            return httpx2.Response(200, json={
                "audio": {
                    "status": {"status_str": "success", "completed": True},
                    "outputs": {"56": {"audio": [{"filename": "song.mp3"}]}},
                }
            })
        return httpx2.Response(200, content=b"mp3", headers={"content-type": "audio/mpeg"})

    context = _context(config=_config(seconds=120), input={"prompt": "lo-fi"})
    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).poll(context, "audio")
    assert result.status == "succeeded"
    assert result.usage == {"second": 120}


def test_cancel_deletes_only_pending_job():
    posts: list[tuple[str, dict]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET" and request.url.path == "/queue":
            return httpx2.Response(200, json={
                "queue_running": [],
                "queue_pending": [[0, "prompt-1", {}, {}, []]],
            })
        if request.method == "POST":
            posts.append((request.url.path, json.loads(request.read())))
            return httpx2.Response(200, json={})
        raise AssertionError("unexpected request")

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    assert adapter.cancel(_context(), "prompt-1") is True
    assert posts == [("/queue", {"delete": ["prompt-1"]})]


def test_cancel_interrupts_only_explicitly_running_job():
    posts: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "GET":
            return httpx2.Response(200, json={
                "queue_running": [[0, "prompt-1", {}, {}, []]],
                "queue_pending": [],
            })
        posts.append(request.url.path)
        return httpx2.Response(200, json={})

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    assert adapter.cancel(_context(), "prompt-1") is True
    assert posts == ["/interrupt"]


def test_cancel_does_not_interrupt_another_job_and_recognizes_completion():
    posts: list[str] = []
    completed = False

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.method == "POST":
            posts.append(request.url.path)
            return httpx2.Response(200)
        if request.url.path == "/queue":
            return httpx2.Response(200, json={
                "queue_running": [[0, "someone-else", {}, {}, []]],
                "queue_pending": [],
            })
        return httpx2.Response(200, json={"prompt-1": {"outputs": {}}} if completed else {})

    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    assert adapter.cancel(_context(), "prompt-1") is False
    completed = True
    assert adapter.cancel(_context(), "prompt-1") is True
    assert posts == []


@pytest.mark.parametrize(
    ("response", "expected_code"),
    [
        (httpx2.Response(400, text="bad graph"), "upstream_rejected"),
        (httpx2.Response(200, json={}), "comfyui_no_prompt"),
        (httpx2.Response(200, content=b"not-json"), "upstream_error"),
    ],
)
def test_submit_turns_bad_upstream_responses_into_failed_results(response, expected_code):
    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(lambda request: response))
    result = adapter.submit(_context())
    assert result.status == "failed"
    assert result.error_code == expected_code


def test_network_and_bad_history_fail_without_raising_and_cancel_returns_false():
    def network_error(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("offline", request=request)

    broken = ComfyUIAdapter(transport=httpx2.MockTransport(network_error))
    submitted = broken.submit(_context())
    polled = broken.poll(_context(), "prompt-1")
    assert submitted.status == "failed"
    assert polled.status == "failed"
    assert broken.cancel(_context(), "prompt-1") is False

    invalid = ComfyUIAdapter(transport=httpx2.MockTransport(
        lambda request: httpx2.Response(200, content=b"[]")
    ))
    result = invalid.poll(_context(), "prompt-1")
    assert result.status == "failed"
    assert result.error_code == "comfyui_bad_history"
    assert invalid.cancel(_context(), "prompt-1") is False


def test_submit_stamps_readable_output_filename_prefix():
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "named"})

    image_config = _config()
    image_config["workflows"]["portrait"]["prompt"]["20"] = {
        "class_type": "SaveImage",
        "inputs": {"images": ["6", 0], "filename_prefix": "old"},
    }
    preview_config = _config()
    preview_config["workflows"]["portrait"]["prompt"]["20"] = {
        "class_type": "PreviewImage",
        "inputs": {"images": ["6", 0]},
    }
    adapter = ComfyUIAdapter(transport=httpx2.MockTransport(handler))
    assert adapter.submit(_context(config=image_config, provider_name="ComfyUI 5090")).status == "pending"
    assert adapter.submit(_context(config=preview_config, provider_name="ComfyUI 5090")).status == "pending"

    prefix = graphs[0]["20"]["inputs"]["filename_prefix"]
    assert prefix.startswith("mosael/cloud/comfyui-5090/portrait/%year%-%month%-%day%_%hour%%minute%%second%")
    assert prefix.endswith("_portrait_job-1")
    #: 预览节点也必须落成能下载、能命名、能留在 output 的成品。
    assert graphs[1]["20"]["class_type"] == "SaveImage"
    assert graphs[1]["20"]["inputs"]["filename_prefix"].startswith("mosael/cloud/comfyui-5090/portrait/")


def test_poll_reports_comfyui_queue_position_before_history_exists():
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/history/prompt-1":
            return httpx2.Response(200, json={})
        if request.url.path == "/queue":
            return httpx2.Response(200, json={
                "queue_running": [[0, "prompt-0", {}, {}, []]],
                "queue_pending": [[1, "prompt-2", {}, {}, []], [2, "prompt-1", {}, {}, []]],
            })
        raise AssertionError(f"unexpected request: {request.url}")

    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).poll(_context(), "prompt-1")
    assert result.status == "running"
    assert (result.queue_state, result.queue_position, result.queue_length) == ("pending", 2, 2)


def test_submit_uploads_a_mask_and_writes_seed_to_every_bound_sampler():
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/upload/image"):
            return httpx2.Response(200, json={"name": "uploaded.png"})
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "mask-job"})

    config = {
        "workflows": {
            "inpaint": {
                "prompt": {
                    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
                    "7": {"class_type": "KSampler", "inputs": {"seed": 0}},
                    "8": {"class_type": "KSampler", "inputs": {"seed": 0}},
                    "10": {"class_type": "LoadImage", "inputs": {"image": "source.png"}},
                    "11": {"class_type": "LoadImage", "inputs": {"image": "mask.png"}},
                },
                "bindings": {
                    "prompt": "6.inputs.text",
                    "reference_images": {"paths": ["10.inputs.image"], "required": True},
                    "mask": {"path": "11.inputs.image", "required": True},
                    "seed": {"paths": ["7.inputs.seed", "8.inputs.seed"], "min": 0, "max": 2147483647},
                },
            }
        }
    }
    context = _context(
        input={
            "prompt": "replace the center",
            "reference_images": ["data:image/png;base64,QQ=="],
            "mask": "data:image/png;base64,QQ==",
            "seed": 42,
        },
        config=config,
        upstream_model="inpaint",
    )
    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).submit(context)

    assert result.status == "pending", result.error_detail
    assert graphs[0]["10"]["inputs"]["image"] == "uploaded.png"
    assert graphs[0]["11"]["inputs"]["image"] == "uploaded.png"
    assert graphs[0]["7"]["inputs"]["seed"] == 42
    assert graphs[0]["8"]["inputs"]["seed"] == 42


def test_submit_uploads_every_reference_video_and_writes_its_filename():
    uploaded: list[str] = []
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/upload/image"):
            uploaded.append(request.headers.get("content-type", ""))
            return httpx2.Response(200, json={"name": "uploaded.mp4"})
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "video-job"})

    config = {
        "workflows": {
            "h3-reference": {
                "prompt": {
                    "1": {"class_type": "VHS_LoadVideo", "inputs": {"file": ""}},
                    "2": {"class_type": "VHS_LoadVideo", "inputs": {"file": ""}},
                    "9": {"class_type": "SaveVideo", "inputs": {}},
                },
                "bindings": {
                    "prompt": "1.inputs.file",
                    "reference_videos": {"paths": ["1.inputs.file", "2.inputs.file"], "required": True},
                },
            }
        }
    }
    context = _context(
        input={"prompt": "same person, new scene",
               "reference_videos": ["data:video/mp4;base64,QQ==", "data:video/mp4;base64,Qg=="]},
        config=config,
        upstream_model="h3-reference",
    )
    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).submit(context)

    assert result.status == "pending", result.error_detail
    assert graphs[0]["1"]["inputs"]["file"] == "uploaded.mp4"
    assert graphs[0]["2"]["inputs"]["file"] == "uploaded.mp4"
    assert len(uploaded) == 2


def test_submit_uploads_reference_audios_and_writes_their_filenames():
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/upload/image"):
            return httpx2.Response(200, json={"name": "uploaded.wav"})
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "audio-ref-job"})

    config = {
        "workflows": {
            "h3-audio-ref": {
                "prompt": {
                    "1": {"class_type": "LoadAudio", "inputs": {"audio": ""}},
                    "2": {"class_type": "LoadAudio", "inputs": {"audio": ""}},
                    "9": {"class_type": "SaveVideo", "inputs": {}},
                },
                "bindings": {
                    "prompt": "1.inputs.audio",
                    "reference_audios": {"paths": ["1.inputs.audio", "2.inputs.audio"], "required": True},
                },
            }
        }
    }
    context = _context(
        input={"prompt": "speak in this voice",
               "reference_audios": ["data:audio/wav;base64,QQ==", "data:audio/wav;base64,Qg=="]},
        config=config,
        upstream_model="h3-audio-ref",
    )
    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).submit(context)

    assert result.status == "pending", result.error_detail
    assert graphs[0]["1"]["inputs"]["audio"] == "uploaded.wav"
    assert graphs[0]["2"]["inputs"]["audio"] == "uploaded.wav"


def test_unused_reference_media_nodes_are_pruned_before_submit():
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/upload/image"):
            return httpx2.Response(200, json={"name": "uploaded.mp4"})
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "pruned-job"})

    prompt = {
        "105:104": {
            "class_type": "MiniMaxH3ReferenceToVideo",
            "inputs": {
                "prompt": "",
                **{f"ref_videos.ref_video_{i}": [str(130 + i), 0] for i in range(3)},
                **{f"ref_audios.ref_audio_{i}": [str(133 + i), 0] for i in range(3)},
            },
        },
        **{str(130 + i): {"class_type": "VHS_LoadVideo", "inputs": {"video": ""}} for i in range(3)},
        **{str(133 + i): {"class_type": "LoadAudio", "inputs": {"audio": ""}} for i in range(3)},
        "9": {"class_type": "SaveVideo", "inputs": {}},
    }
    config = {"workflows": {"h3": {"prompt": prompt, "bindings": {
        "prompt": "105:104.inputs.prompt",
        "reference_videos": {"paths": [f"{130 + i}.inputs.video" for i in range(3)]},
        "reference_audios": {"paths": [f"{133 + i}.inputs.audio" for i in range(3)]},
    }}}}
    context = _context(
        input={"prompt": "one video", "reference_videos": ["data:video/mp4;base64,QQ=="]},
        config=config,
        upstream_model="h3",
    )
    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).submit(context)

    assert result.status == "pending", result.error_detail
    graph = graphs[0]
    assert "130" in graph and graph["130"]["inputs"]["video"] == "uploaded.mp4"
    assert "131" not in graph and "132" not in graph
    assert all(str(133 + i) not in graph for i in range(3))
    assert "ref_videos.ref_video_0" in graph["105:104"]["inputs"]
    assert all(f"ref_videos.ref_video_{i}" not in graph["105:104"]["inputs"] for i in (1, 2))
    assert all(f"ref_audios.ref_audio_{i}" not in graph["105:104"]["inputs"] for i in range(3))

def test_unused_optional_loader_stays_because_it_also_drives_a_switch():
    """可选参考图节点同时给 switch 提供 has_image；没传参考图时不能剪掉它。"""
    graphs: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        graphs.append(json.loads(request.read())["prompt"])
        return httpx2.Response(200, json={"prompt_id": "optional-job"})

    prompt = {
        "27": {"class_type": "PrimitiveString", "inputs": {"value": "with reference"}},
        "6": {"class_type": "PrimitiveString", "inputs": {"value": "without reference"}},
        "28": {
            "class_type": "ComfySwitchNode",
            "inputs": {"switch": ["32", 2], "on_true": ["27", 0], "on_false": ["6", 0]},
        },
        "32": {
            "class_type": "Optional Load Image",
            "inputs": {"image": "none", "allow_none": True},
        },
        "9": {"class_type": "SaveImage", "inputs": {"images": ["28", 0]}},
    }
    config = {"workflows": {"krea2-text-2-image": {
        "prompt": prompt,
        "bindings": {
            "prompt": "6.inputs.value",
            "reference_images": {"paths": ["32.inputs.image"], "required": False},
        },
    }}}

    result = ComfyUIAdapter(transport=httpx2.MockTransport(handler)).submit(
        _context(input={"prompt": "a cat"}, config=config, upstream_model="krea2-text-2-image")
    )

    assert result.status == "pending", result.error_detail
    graph = graphs[0]
    assert graph["32"]["inputs"] == {"image": "none", "allow_none": True}
    assert graph["28"]["inputs"]["switch"] == ["32", 2]


@pytest.mark.parametrize(
    ("kind", "key"),
    [
        ("Image", "reference_images"),
        ("Video", "reference_videos"),
        ("Audio", "reference_audios"),
    ],
)
def test_unused_optional_reference_selects_none_without_touching_fixed_inputs(kind, key):
    field = kind.lower()
    node = {"class_type": f"Optional Load {kind}", "inputs": {field: "example", "allow_none": True}}
    graph = {
        "1": node,
        "2": {**node, "inputs": dict(node["inputs"])},
        "3": {"class_type": "ComfySwitchNode", "inputs": {"switch": ["1", 1], "on_true": ["1", 0]}},
    }
    config = {"workflows": {"portrait": {"prompt": graph, "bindings": {key: {"paths": [f"1.inputs.{field}"]}}}}}
    adapter, submitted = _accepting()
    result = adapter.submit(_context(config=config, input={}))
    assert result.status == "pending", result.error_detail
    assert submitted[0]["1"]["inputs"] == {field: "none", "allow_none": True}
    assert submitted[0]["2"]["inputs"][field] == "example"
    assert submitted[0]["3"] == graph["3"]
    assert node["inputs"][field] == "example"
    node["inputs"]["allow_none"] = False
    result = adapter.submit(_context(config=config, input={}))
    assert result.error_code == "comfyui_binding_invalid"
    assert len(submitted) == 1
