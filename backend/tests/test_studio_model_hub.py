"""The same public entry points back the Studio UI and background downloads."""

from __future__ import annotations

import hashlib
import json
import struct

import httpx
import pytest

from app.core.http_retry import RetryingClient
from app.domain.studio_models import hub

SHA = "b" * 40
REPO = "org/tiny-gguf"
GGUF = struct.pack("<4sIQQ", b"GGUF", 3, 10, 10) + b"x" * (512 * 1024)
NAME = "small-q4.gguf"


def _tensor():
    meta = json.dumps({"t": {"dtype": "F16", "shape": [1], "data_offsets": [0, 2]}}).encode()
    return struct.pack("<Q", len(meta)) + meta + bytes(2)


def _mlx():
    return {
        "config.json": b'{"model_type":"qwen2"}',
        "tokenizer.json": b'{"model":{}}',
        "tokenizer_config.json": b"{}",
        "model.safetensors": _tensor(),
    }


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _metadata(files, **overrides):
    def entry(name, data):
        if name.endswith((".gguf", ".safetensors")):
            return {"rfilename": name, "size": len(data), "lfs": {"sha256": _sha(data)}}
        key = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        return {"rfilename": name, "size": len(data), "blobId": key}

    return {"id": REPO, "sha": SHA, "siblings": [entry(*item) for item in files.items()], **overrides}


@pytest.fixture
def server(monkeypatch):
    callbacks = iter(())
    requests = []

    def queue(*replies):
        nonlocal callbacks
        callbacks = iter(replies)
        return requests

    def send(self, request, **kwargs):
        req = request
        requests.append(req)
        assert "authorization" not in req.headers
        reply = next(callbacks)
        if isinstance(reply, dict | list):
            return httpx.Response(200, json=reply, request=req)
        if isinstance(reply, bytes):
            return httpx.Response(200, content=reply, request=req)
        reply.request = req
        return reply

    monkeypatch.setattr(RetryingClient, "send", send)
    return queue


def test_search_limits_and_huggingface_pin(server):
    requests = server(
        [{"id": REPO, "tags": ["gguf", "license:apache-2.0"]}, {"id": "bad/../repo"}],
        _metadata({NAME: GGUF}),
        _metadata({NAME: GGUF}),
    )
    rows = hub.search("huggingface", "中文 tiny", limit=10)
    assert len(rows) == 1 and rows[0]["repo"] == REPO
    assert requests[0].url.params["search"] == "中文 tiny"
    detail = hub.details("huggingface", REPO)
    assert detail["revision"] == SHA
    plan = hub.plan("huggingface", REPO, detail["revision"], NAME)
    assert f"/revision/{SHA}" in requests[-1].url.path
    assert plan.size == len(GGUF) and plan.file == NAME and plan.engine == "llama.cpp"


def test_visual_search_uses_provider_tasks_without_fetching_each_repository(server):
    requests = server(
        [
            {"id": "org/tiny", "pipeline_tag": "text-to-image"},
            {"id": "org/comfy", "tags": ["comfyui", "diffusion-single-file"]},
            {"id": "org/vid", "tags": ["text-to-video"]},
            {"id": "org/Z-Image-Turbo-GGUF", "tags": ["image", "video", "gguf"]},
            {"id": "org/vision", "pipeline_tag": "image-text-to-text", "tags": ["text-to-image", "gguf"]},
        ],
        {"data": {"models": [
            {"id": "org/a", "tasks": ["text-to-image-synthesis"]},
            {"id": "org/b", "tags": ["task:image-to-video"]},
            {"id": "org/c", "tags": ["custom_tag:comfyui", "custom_tag:diffusion-single-file"]},
            {"id": "org/d", "tags": ["library:diffusers", "task:text-to-audio"]},
        ]}},
    )
    assert [hit["visual"] for hit in hub.search("huggingface", "x")] == [True, True, True, False, False]
    assert [hit["visual"] for hit in hub.search("modelscope", "x")] == [True, True, True, False]
    assert len(requests) == 2


@pytest.mark.parametrize(("extra", "metadata", "expected"), [
    ({"model_index.json": b"{}", "transformer/config.json": b"{}", "vae/config.json": b"{}"}, {}, "diffusers"),
    ({"split_files/diffusion_models/dit.safetensors": _tensor()}, {}, "comfyui"),
    ({}, {"library_name": "ggml", "pipeline_tag": "text-to-image"}, "gguf"),
    ({}, {"gguf": {"architecture": "lumina2"}}, "gguf"),
])
def test_repository_and_pinned_plan_agree_on_visual_models(server, extra, metadata, expected):
    record = _metadata({**extra, NAME: GGUF, **_mlx()}, tags=["mlx"], **metadata)
    requests = server(record, record, record)
    detail = hub.details("huggingface", REPO)
    assert detail["visual_format"] == expected
    assert detail["variants"] == []
    for file in (NAME, "."):
        with pytest.raises(hub.HubError, match="visual"):
            hub.plan("huggingface", REPO, SHA, file)
    assert len(requests) == 3 and all("/api/models/" in r.url.path for r in requests)


def test_visual_tasks_without_a_specific_format_and_chat_models_with_image_tags(server):
    chat = _metadata({NAME: GGUF}, pipeline_tag="image-text-to-text", tags=["image", "text-to-image", "gguf"])
    server(_metadata({}, pipeline_tag="text-to-video"), chat, chat)
    assert hub.details("huggingface", REPO)["visual_format"] == "other"
    assert hub.details("huggingface", REPO)["visual_format"] is None
    assert hub.plan("huggingface", REPO, SHA, NAME).engine == "llama.cpp"


@pytest.mark.parametrize(("name", "expected"), [
    ("z-image-turbo-Q4_K_M.gguf", "gguf"),
    ("z_image_turbo_bf16.safetensors", "other"),
])
def test_modelscope_visual_weights_are_not_chat_models_even_without_task_metadata(server, name, expected):
    files = {"Data": {"Files": [{"Path": name, "Type": "blob", "Size": len(GGUF), "Sha256": _sha(GGUF)}]}}
    requests = server(files, {"data": {}}, files)
    assert hub.details("modelscope", REPO, SHA)["visual_format"] == expected
    with pytest.raises(hub.HubError, match="visual"):
        hub.plan("modelscope", REPO, SHA, name)
    assert len(requests) == 3


def test_modelscope_public_search_and_pinned_download(server, tmp_path):
    requests = server(
        {"success": True, "data": {"models": [{"id": REPO, "downloads": 5, "tags": ["gguf"]}]}},
        {"Data": {"RevisionMap": {"Branches": [{"Revision": "master", "Sha": SHA}]}}},
        {"Data": {"Files": [{"Path": NAME, "Type": "blob", "Size": len(GGUF), "Sha256": _sha(GGUF)}]}},
        GGUF,
    )
    assert hub.search("modelscope", "gguf")[0]["downloads"] == 5
    plan = hub.plan("modelscope", REPO, "", NAME)
    assert hub.download(plan, tmp_path).read_bytes() == GGUF
    assert requests[0].url.path == "/openapi/v1/models"
    assert all(r.url.params["Revision"] == SHA for r in requests[-2:])
    assert requests[-1].url.params["FilePath"] == NAME


def test_gguf_shards_auxiliary_and_unsupported_files(server):
    names = ["m-q5-00001-of-00002.gguf", "m-q5-00002-of-00002.gguf"]
    files = {f"Q5/{name}": GGUF for name in names}
    files.update(
        {
            "mmproj-model.gguf": GGUF,
            "MTP-q.gguf": GGUF,
            "other-00002-of-00002.gguf": GGUF,
            "foo/lora-adapter.gguf": GGUF,
            "run.py": b"print(0)",
        }
    )
    server(_metadata(files))
    (only,) = hub.details("huggingface", REPO)["variants"]
    assert only["size"] == len(GGUF) * 2 and only["file"] == f"Q5/{names[0]}"
    assert only["files"] == [f"Q5/{name}" for name in names]


def test_mlx_only_load_required_files_verify_git_blob_and_weights(server, tmp_path):
    files = _mlx()
    metadata = _metadata({**files, "exec.py": b"code", "adapter.pth": b"pickle"}, tags=["mlx"])
    server(metadata, *(files[name] for name in sorted(files)))
    plan = hub.plan("huggingface", "org/mini-mlx", SHA, ".")
    assert plan.engine == "mlx"
    assert hub.download(plan, tmp_path) == tmp_path
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(files)
    assert hub.inspect_local(tmp_path)["size"] == sum(map(len, files.values()))


def test_hf_lfs_and_git_digest_are_not_interchangeable(server, tmp_path):
    files = _mlx()
    files["config.json"] = b'{"model_type":"qwen2"}'
    server(_metadata(files, tags=["mlx"]), b"z" * len(files["config.json"]))
    with pytest.raises(hub.HubError):
        hub.download(hub.plan("huggingface", "org/tiny-mlx", SHA, "."), tmp_path)
    assert not (tmp_path / "config.json").exists()


@pytest.mark.parametrize("name", ["../m.gguf", "bin/../m.gguf", "/m.gguf", "A:\\m.gguf", "NUL.gguf", "m.gguf:foo.gguf"])
def test_source_path_cannot_escape_or_alias(server, name):
    server(_metadata({name: GGUF}))
    with pytest.raises(hub.HubError):
        hub.plan("huggingface", REPO, SHA, name)


def test_unknown_source_unsafe_revision_missing_hash_and_backend_error(server):
    requests = server(
        _metadata({NAME: GGUF}, sha="d" * 40),
        {"sha": SHA, "siblings": [{"rfilename": NAME, "size": 2}]},
        httpx.Response(503, text="PRIVATE detail"),
    )
    for args in [("mirror", REPO, SHA), ("huggingface", "org/repo?x", SHA), ("modelscope", REPO, "../../")]:
        with pytest.raises(hub.HubError):
            hub.details(*args)
    assert not requests
    for _ in range(2):
        with pytest.raises(hub.HubError):
            hub.plan("huggingface", REPO, SHA, NAME)
    with pytest.raises(hub.HubError) as error:
        hub.search("modelscope", "test")
    assert "PRIVATE" not in str(error.value)


def test_cancellation_resumes_only_remaining_bytes(server, tmp_path):
    requests = server(_metadata({NAME: GGUF}), GGUF)
    plan = hub.plan("huggingface", REPO, SHA, NAME)
    seen = []
    with pytest.raises(hub.DownloadCancelled):
        hub.download(
            plan,
            tmp_path,
            progress=lambda done, total: seen.append(done),
            cancelled=lambda: bool(seen and seen[-1] > 0),
        )
    offset = seen[-1]
    assert 0 < offset < len(GGUF) and not (tmp_path / NAME).exists()
    server(
        httpx.Response(
            206, headers={"Content-Range": f"bytes {offset}-{len(GGUF) - 1}/{len(GGUF)}"}, content=GGUF[offset:]
        )
    )
    done = hub.download(plan, tmp_path, progress=lambda size, total: seen.append(size))
    assert requests[-1].headers["range"] == f"bytes={offset}-"
    assert done.read_bytes() == GGUF and seen[-1] == len(GGUF)
    assert hub.download(plan, tmp_path) == done  # no new requests
    assert hub.inspect_local(done)["engine"] == "llama.cpp"


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(206, headers={"Content-Range": "bytes 1-1/2"}, content=b"q"),
        httpx.Response(302, headers={"Location": "https://untrusted.invalid/path?token=x"}),
        httpx.Response(200, content=bytes(len(GGUF))),
        httpx.Response(200, content=b"x"),
    ],
)
def test_reject_bad_range_untrusted_redirect_wrong_digest_or_size(server, tmp_path, reply):
    server(_metadata({NAME: GGUF}), reply)
    with pytest.raises(hub.HubError):
        hub.download(hub.plan("huggingface", REPO, SHA, NAME), tmp_path)
    assert not (tmp_path / NAME).exists()


def test_file_already_owned_by_user_and_symlinked_directory_are_untouched(server, tmp_path):
    name = f"q/{NAME}"
    server(_metadata({name: GGUF}))
    plan = hub.plan("huggingface", REPO, SHA, name)
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "store"
    root.mkdir()
    (root / "q").symlink_to(outside, target_is_directory=True)
    with pytest.raises(hub.HubError):
        hub.download(plan, root)
    assert not list(outside.iterdir())
    (root / "q").unlink()
    (root / "q").mkdir()
    target = root / name
    target.write_bytes(b"mine")
    with pytest.raises(hub.HubError):
        hub.download(plan, root)
    assert target.read_bytes() == b"mine"


def test_import_keeps_files_in_place_and_requires_siblings(tmp_path):
    first = tmp_path / "q-00001-of-00002.gguf"
    second = tmp_path / "q-00002-of-00002.gguf"
    first.write_bytes(GGUF)
    with pytest.raises(hub.HubError):
        hub.inspect_local(first)
    second.write_bytes(GGUF)
    result = hub.inspect_local(first)
    assert result["path"] == str(first) and result["size"] == 2 * len(GGUF)
    assert sorted(result["files"]) == [first.name, second.name]
    first.write_bytes(b"not a model")
    with pytest.raises(hub.HubError):
        hub.inspect_local(first)


def test_import_mlx_index_and_safe_config(tmp_path):
    for name, data in _mlx().items():
        (tmp_path / name).write_bytes(data)
    assert hub.inspect_local(tmp_path)["engine"] == "mlx"
    index = tmp_path / "model.safetensors.index.json"
    index.write_text('{"weight_map":{"a":"../model.safetensors"}}')
    with pytest.raises(hub.HubError):
        hub.inspect_local(tmp_path)
    index.unlink()
    (tmp_path / "config.json").write_text('{"model_type":"custom","auto_map":{"AutoModel":"module.Code"}}')
    with pytest.raises(hub.HubError):
        hub.inspect_local(tmp_path)


def test_ignored_range_restarts_without_duplicating_prefix(server, tmp_path):
    requests = server(_metadata({NAME: GGUF}), GGUF, GGUF)
    plan = hub.plan("huggingface", REPO, SHA, NAME)
    saved = 0

    def observe(done, total):
        nonlocal saved
        saved = done

    with pytest.raises(hub.DownloadCancelled):
        hub.download(plan, tmp_path, progress=observe, cancelled=lambda: saved > 0)
    assert 0 < saved < plan.size
    result = hub.download(plan, tmp_path)
    assert requests[-1].headers["range"] == f"bytes={saved}-"
    assert result.read_bytes() == GGUF and list(tmp_path.iterdir()) == [result]


def test_valid_hub_redirect_preserves_range_and_supports_clean_retry(server, tmp_path):
    redirect = httpx.Response(302, headers={"Location": "https://us.aws.cdn.hf.co/fixed"})
    requests = server(_metadata({NAME: GGUF}), bytes(len(GGUF)), redirect, GGUF)
    plan = hub.plan("huggingface", REPO, SHA, NAME)
    with pytest.raises(hub.HubError):
        hub.download(plan, tmp_path)
    assert not list(tmp_path.iterdir())
    assert hub.download(plan, tmp_path).read_bytes() == GGUF
    assert requests[-1].url.host == "us.aws.cdn.hf.co"


def test_nested_mlx_shards_cannot_be_partially_installed(server, tmp_path):
    files = _mlx()
    files.pop("model.safetensors")
    shards = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]
    files["model.safetensors.index.json"] = json.dumps({"weight_map": {"a": shards[0], "b": shards[1]}}).encode()
    files[shards[0]] = _tensor()
    incomplete = _metadata({"MLX/" + name: data for name, data in files.items()})
    files[shards[1]] = _tensor()
    complete = _metadata({"MLX/" + name: data for name, data in files.items()})
    server(incomplete, complete, *(files[name] for name in sorted(files)))
    assert not hub.details("huggingface", REPO)["variants"]
    plan = hub.plan("huggingface", REPO, SHA, "MLX")
    assert hub.download(plan, tmp_path) == tmp_path / "MLX"


def test_only_expected_local_model_names_are_opened(server, tmp_path):
    # A custom filename supplied as an MLX tensor by the listing must not be treated as a supported single file.
    files = _mlx()
    files["model-00002-of-00002.safetensors"] = files.pop("model.safetensors")
    server(_metadata(files, tags=["mlx"]))
    assert hub.details("huggingface", REPO)["variants"] == []
    (tmp_path / "config.json").write_bytes(b"{}")
    (tmp_path / "tokenizer.json").write_bytes(b"{}")
    (tmp_path / "model.safetensors").write_bytes(b"broken")
    with pytest.raises(hub.HubError):
        hub.inspect_local(tmp_path)


def test_invalid_provider_response_and_offline_request_are_safe(server, monkeypatch):
    server(httpx.Response(200, content=b"not JSON"), {"sha": SHA, "siblings": None})
    with pytest.raises(hub.HubError):
        hub.search("huggingface", "x")
    with pytest.raises(hub.HubError):
        hub.details("huggingface", REPO)

    def timeout(*args, **kwargs):
        raise httpx.ReadTimeout("test-signed-url-token")

    monkeypatch.setattr(RetryingClient, "send", timeout)
    with pytest.raises(hub.HubError) as got:
        hub.search("modelscope", "中文")
    assert "test-signed-url-token" not in str(got.value)


def test_disk_full_rejected_before_downloading(server, tmp_path, monkeypatch):
    import shutil

    usage = shutil.disk_usage(tmp_path)._replace(free=0)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage)
    requests = server(_metadata({NAME: GGUF}))
    plan = hub.plan("huggingface", REPO, SHA, NAME)
    with pytest.raises(hub.HubError):
        hub.download(plan, tmp_path)
    assert len(requests) == 1 and not list(tmp_path.iterdir())


def test_invalid_windows_reserved_names_and_normalization_collision(server):
    name = "LPT1.test.gguf"
    nested = "CON.suffix.gguf"
    server(_metadata({name: GGUF}), _metadata({nested: GGUF}), _metadata({"É.gguf": GGUF, "é.gguf": GGUF}))
    for _ in range(3):
        with pytest.raises(hub.HubError):
            hub.details("huggingface", REPO)


def test_untrusted_code_resume_and_non_gguf_plan_are_rejected(server, tmp_path):
    server(_metadata({"loader.py": b"code"}))
    with pytest.raises(hub.HubError):
        hub.plan("huggingface", REPO, SHA, "loader.py")
    with pytest.raises(hub.HubError):
        hub.inspect_local(tmp_path / "model.safetensors")


def test_rate_limit_honors_provider_waits_only_once_and_retains_finished_files(server, tmp_path, monkeypatch):
    from app.domain.studio_models.hub import transfer

    throttle = httpx.Response(429, headers={"RateLimit": '"resolvers";r=0;t=3'})
    calls = server(_metadata({NAME: GGUF}), throttle, GGUF)
    waiting = []
    monkeypatch.setattr(transfer.time, "sleep", lambda _: None)
    target = hub.download(hub.plan("huggingface", REPO, SHA, NAME), tmp_path, waiting=waiting.append)
    assert target.read_bytes() == GGUF and len(calls) == 3
    assert waiting and waiting[0] == 3 and waiting[-1] == 1
    server(
        _metadata({NAME: GGUF}),
        httpx.Response(429, headers={"Retry-After": "1"}),
        httpx.Response(429, headers={"Retry-After": "5"}),
    )
    with pytest.raises(hub.HubError, match="429"):
        hub.download(hub.plan("huggingface", REPO, SHA, NAME), tmp_path / "try", waiting=waiting.append)


def test_cancellation_while_rate_limited_does_not_retry(server, tmp_path):
    calls = server(_metadata({NAME: GGUF}), httpx.Response(429, headers={"Retry-After": "75"}))
    waiting = []
    with pytest.raises(hub.DownloadCancelled):
        hub.download(
            hub.plan("huggingface", REPO, SHA, NAME), tmp_path, waiting=waiting.append, cancelled=lambda: bool(waiting)
        )
    assert waiting == [75] and len(calls) == 2


def test_modelscope_detail_displays_model_license(server):
    server(
        {"Data": {"Files": [{"Path": NAME, "Type": "blob", "Sha256": _sha(GGUF), "Size": len(GGUF)}]}},
        {"success": True, "data": {"id": REPO, "license": "apache-2.0"}},
    )
    result = hub.details("modelscope", REPO, SHA)
    assert result["license"] == "apache-2.0"


def test_mlx_adapter_without_base_weights_cannot_be_installed(server):
    files = _mlx()
    files["model-lora.safetensors"] = files.pop("model.safetensors")
    server(_metadata(files, tags=["mlx"]))
    assert hub.details("huggingface", REPO)["variants"] == []


def test_local_mlx_does_not_skip_symlinked_optional_configuration(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    for name, data in _mlx().items():
        if name != "tokenizer_config.json":
            (model / name).write_bytes(data)
    outside = tmp_path / "external.json"
    outside.write_text('{"auto_map":{"AutoTokenizer":"module.Code"}}')
    (model / "tokenizer_config.json").symlink_to(outside)
    with pytest.raises(hub.HubError):
        hub.inspect_local(model)
