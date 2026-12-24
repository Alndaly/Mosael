"""ComfyUI API graph 适配器:按 bindings 填图、上传图片并收集历史产物。"""

from __future__ import annotations

import base64
import copy
import mimetypes
import re
import secrets
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, unquote, unquote_to_bytes, urlparse

import httpx2

from cloud.generation.adapters import AdapterArtifact, AdapterConfigError, AdapterResult, JobContext
from cloud.generation.comfyui_bindings import (
    IMAGE_KEYS,
    REFERENCE_IMAGES,
    REFERENCE_VIDEOS,
    REFERENCE_AUDIOS,
    BindingError,
    Bindings,
    write,
)
from cloud.generation.comfyui_bindings import parse as parse_bindings
from cloud.generation.validation import MAX_DURATION_SECONDS, MAX_IMAGES

_OUTPUT_KINDS = ("images", "gifs", "videos", "audio")
#: 一张工作流**只能有一个成品输出节点**。任务结果是一个 `artifact_ids` 列表,桌面端把每一项都当成这次生成的结果;
#: 多放一个 `SaveImage` / `PreviewImage`,用户那边就多出一份文件。`PreviewAny` 这类只显示文字的不算。
MEDIA_OUTPUT_TYPES = frozenset({
    "SaveImage", "SaveImageAdvanced", "PreviewImage", "Image Save", "SaveImageWebsocket",
    "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP", "SaveAnimatedPNG", "VHS_VideoCombine",
    "SaveAudio", "SaveAudioMP3", "SaveAudioOpus", "SaveAudioAdvanced", "PreviewAudio",
})
#: 成品输出节点 → 这张图交出什么。后台预览用它推参数面(视频 / 音频的模式和图像不同)。
_OUTPUT_MEDIA = {
    **{name: "video" for name in ("SaveVideo", "SaveWEBM", "SaveAnimatedWEBP", "SaveAnimatedPNG", "VHS_VideoCombine")},
    **{name: "audio" for name in ("SaveAudio", "SaveAudioMP3", "SaveAudioOpus", "SaveAudioAdvanced", "PreviewAudio")},
}
#: 这些节点接受 `filename_prefix`,提交时由网关统一改成「服务器 / 工作流 / 时间 / 任务号」。
#: `SaveImageWebsocket` 不接受前缀;`PreviewImage` 在提交时改成 `SaveImage`(见 `_name_output`)。
_PREFIXED_OUTPUT_TYPES = frozenset({
    "SaveImage", "SaveImageAdvanced", "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP",
    "SaveAnimatedPNG", "VHS_VideoCombine", "SaveAudio", "SaveAudioMP3", "SaveAudioOpus",
    "SaveAudioAdvanced",
})
#: 参数面许诺的值网关必须收得下,否则桌面端选得出、网关却拒(ADR 0116)。
_GATEWAY_CAPS = {"n": MAX_IMAGES, "duration_seconds": MAX_DURATION_SECONDS}
#: `SaveVideo` 把成片放在 `images` 里(和 `SaveImage` 同一个键),靠 `metadata.kind` 或扩展名区分。
_VIDEO_SUFFIXES = (".mp4", ".webm", ".mov", ".mkv", ".avi")
_FAILED_STATUSES = {"error", "failed", "fail", "cancelled", "canceled"}


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:48] or "comfyui"


def _name_output(graph: dict[str, Any], job: JobContext) -> None:
    """给唯一的成品输出节点写可读文件名:服务器 / 工作流 / 秒级时间 / 任务号。"""
    outputs = [node for node in graph.values() if node.get("class_type") in MEDIA_OUTPUT_TYPES]
    if len(outputs) != 1:
        return
    output = outputs[0]
    #: PreviewImage 只落临时目录且没有 `filename_prefix`;Cloud 的成品应落 output 并带名字。
    if output["class_type"] == "PreviewImage":
        output["class_type"] = "SaveImage"
    if output["class_type"] not in _PREFIXED_OUTPUT_TYPES:
        return
    provider = _slug(job.provider_name or urlparse(job.base_url).hostname or "comfyui")
    workflow = _slug(str(job.upstream_model))
    job_part = _slug(str(job.job_id))[:8]
    output.setdefault("inputs", {})["filename_prefix"] = (
        f"mosael/cloud/{provider}/{workflow}/"
        f"%year%-%month%-%day%_%hour%%minute%%second%_{workflow}_{job_part}"
    )


#: 这些绑定是「可选的多槽位参考」:没给的槽位必须连同节点一起剪掉。
#: ComfyUI 会执行图里所有节点;空的 `VHS_LoadVideo.video` / `LoadAudio.audio` 不是「跳过」,是执行失败。
_MEDIA_COLLECTIONS = {REFERENCE_IMAGES: ".png", REFERENCE_VIDEOS: ".mp4", REFERENCE_AUDIOS: ".mp3"}


#: 这些加载器的 `none` 是**合法值**，还会输出 `has_image` / `has_video` / `has_audio`
#: 这样的布尔值给分支节点。剪掉它们会把指向它们的 `switch` 一起删掉，ComfyUI 随后报
#: 「Required input is missing: switch」。普通 `LoadImage` / `VHS_LoadVideo` / `LoadAudio`
#: 空值会在执行时失败，仍然需要剪掉。
_OPTIONAL_MEDIA_LOADERS = {
    "Optional Load Image": "image",
    "Optional Load Video": "video",
    "Optional Load Audio": "audio",
}


def _drop_media_nodes(graph: dict[str, Any], paths: tuple[str, ...]) -> None:
    """剪掉没有用到的媒体节点，并删掉所有指向它的输入连线。

    可选加载器是例外：没有素材时它们本来就该留在图里输出 `None` 与 `has_* = False`，
    下游的惰性 switch 才能选中另一条分支。把它们当普通媒体节点删掉会连带删除分支
    控制连线，导致 ComfyUI 校验失败。
    """
    for path in paths:
        node_id = path.split(".", 1)[0]
        node = graph.get(node_id)
        field_name = _OPTIONAL_MEDIA_LOADERS.get(node.get("class_type")) if isinstance(node, dict) else None
        if field_name:
            # API 导出时选择的样例文件不能冒充用户素材。仅改确实绑定了媒体选择器的槽位。
            if path == f"{node_id}.inputs.{field_name}":
                if node["inputs"].get("allow_none", True) is not True:
                    raise BindingError(f"未提供素材，节点 {node_id} 不允许空选择")
                write(graph, path, "none")
            continue
        graph.pop(node_id, None)
        for node in graph.values():
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            for name, value in list(inputs.items()):
                if isinstance(value, list) and value and str(value[0]) == node_id:
                    del inputs[name]


def _headers(job: JobContext) -> dict[str, str]:
    return {"Authorization": f"Bearer {job.api_key}"} if job.api_key else {}


def _failed(code: str, detail: object) -> AdapterResult:
    return AdapterResult(status="failed", error_code=code, error_detail=str(detail)[:300])


def _workflow_in(config: dict[str, object], upstream_model: str) -> dict[str, Any] | None:
    workflows = config.get("workflows")
    workflow = workflows.get(upstream_model) if isinstance(workflows, dict) else None
    return workflow if isinstance(workflow, dict) else None


def _workflow(job: JobContext) -> dict[str, Any] | None:
    return _workflow_in(job.config, job.upstream_model)


def bindings_of(workflow: dict[str, Any]) -> Bindings:
    return parse_bindings(workflow.get("bindings"))


def check_workflow(key: str, workflow: object) -> None:
    """一张工作流能不能用:API 图的形状、恰好一个成品输出、绑定写对且都在图里、承诺的上限网关收得下、`seconds` 合理。"""
    def bad(reason: str) -> AdapterConfigError:
        return AdapterConfigError(f"工作流「{key}」:{reason}")

    if not isinstance(workflow, dict):
        raise bad("必须是一个对象")
    graph = workflow.get("prompt")
    if isinstance(graph, dict) and isinstance(graph.get("nodes"), list):
        raise bad("这是 ComfyUI 界面格式的工作流;请在 ComfyUI 里用「导出 (API)」得到 API 图再传")
    if not isinstance(graph, dict) or not graph or not all(
        isinstance(node, dict) and isinstance(node.get("class_type"), str) and isinstance(node.get("inputs"), dict)
        for node in graph.values()
    ):
        raise bad("`prompt` 必须是非空的 API 图(每个节点有 class_type 和 inputs)")
    outputs = sorted(f"{node_id}:{node['class_type']}" for node_id, node in graph.items()
                     if node["class_type"] in MEDIA_OUTPUT_TYPES)
    if len(outputs) != 1:
        raise bad(f"必须恰好有一个成品输出节点,现在有 {len(outputs)} 个({'、'.join(outputs) or '没有'})")
    try:
        bindings = bindings_of(workflow)
        bindings.check_graph(graph)
    except BindingError as exc:
        raise bad(str(exc)) from exc
    for binding in bindings.items.values():
        cap = _GATEWAY_CAPS.get(binding.key)
        if cap is not None and (binding.maximum is None or binding.maximum > cap):
            raise bad(f"`{binding.key}` 必须声明 max,且不超过网关上限 {cap}")
    seconds = workflow.get("seconds")
    if seconds is not None and (isinstance(seconds, bool) or not isinstance(seconds, int) or not 1 <= seconds <= 3600):
        raise bad("`seconds` 必须是 1–3600 的整数")


def _default_seconds(job: JobContext) -> int:
    """没给 `duration_seconds` 时按工作流自己声明的长度记账。

    视频 / 音频工作流的图里都写死了一段长度;只按 5 秒算,一次 120 秒的歌就只收 5 秒的钱。
    工作流配置里的 `seconds` 是这条图**实际会生成**的缺省长度(后台填,保存时由 `check_workflow` 核对)。
    """
    workflow = _workflow(job)
    raw = workflow.get("seconds") if workflow is not None else None
    return raw if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0 else 5


def _is_video_output(kind: str, entry: dict[str, Any]) -> bool:
    if kind == "videos":
        return True
    if kind != "images":
        return False
    metadata = entry.get("metadata")
    if isinstance(metadata, dict) and str(metadata.get("kind") or "").lower() == "video":
        return True
    return str(entry.get("filename") or "").lower().endswith(_VIDEO_SUFFIXES)


def _data_media(value: str) -> tuple[bytes, str, str]:
    header, separator, payload = value[5:].partition(",")
    if not separator:
        raise ValueError("invalid data media")
    parts = header.split(";")
    mime = parts[0].lower()
    if not mime.startswith(("image/", "video/", "audio/")):
        raise ValueError("data input is not an image, video, or audio")
    if parts[-1].lower() == "base64":
        data = base64.b64decode(payload, validate=True)
    else:
        data = unquote_to_bytes(payload)
    if not data:
        raise ValueError("empty data media")
    extension = mimetypes.guess_extension(mime) or (
        ".png" if mime.startswith("image/") else ".mp4" if mime.startswith("video/") else ".mp3"
    )
    return data, mime, f"media{extension}"


def _download_name(url: str, mime: str, fallback: str) -> str:
    name = unquote(urlparse(url).path).rsplit("/", 1)[-1] or "media"
    if "." not in name:
        name += mimetypes.guess_extension(mime) or fallback
    return name


@dataclass
class _MediaUpload:
    """一次任务中的一份素材，保留所有引用它的槽位。"""

    source: str | tuple[bytes, str, str]
    fallback: str
    paths: list[str] = field(default_factory=list)


def _prepare_uploads(media: dict[str, tuple[object, str]]) -> list[_MediaUpload]:
    """先完成本地检查并解析内联素材，再允许网络请求。不同媒体类型的同一 URL 不合并。"""
    uploads: dict[tuple[str, str], _MediaUpload] = {}
    for path, (value, fallback) in media.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError("media input must be a URL or data URI")
        key = (value, fallback)
        if key not in uploads:
            if value.startswith("data:"):
                source = _data_media(value)
            else:
                parsed = urlparse(value)
                if parsed.scheme not in ("http", "https") or not parsed.hostname:
                    raise ValueError("invalid media URL")
                source = value
            uploads[key] = _MediaUpload(source, fallback)
        uploads[key].paths.append(path)
    return list(uploads.values())


def preview_workflow(key: str, workflow: object) -> dict[str, object]:
    """后台编辑时的预览:先过 `check_workflow`(不对就抛 `AdapterConfigError`),再说这张图交出什么、桌面端会看到哪些参数。"""
    check_workflow(key, workflow)
    assert isinstance(workflow, dict)
    graph = workflow["prompt"]
    output = next(node["class_type"] for node in graph.values() if node["class_type"] in MEDIA_OUTPUT_TYPES)
    kind = _OUTPUT_MEDIA.get(output, "image")
    return {"kind": kind, "node_count": len(graph), "output": output,
            "parameters": bindings_of(workflow).descriptor(kind)}


class ComfyUIAdapter:
    name = "comfyui"

    def __init__(self, *, transport: httpx2.BaseTransport | None = None) -> None:
        self._transport = transport

    def _upload_media(self, job: JobContext, upload: _MediaUpload) -> str:
        value = upload.source
        if isinstance(value, tuple):
            data, mime, filename = value
        else:
            with httpx2.Client(transport=self._transport, timeout=300.0) as client:
                response = client.get(value)
            if response.status_code >= 400 or not response.content:
                raise ValueError(f"media download failed: {response.status_code}")
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            if not mime.startswith(("image/", "video/", "audio/")):
                mime = mimetypes.guess_type(urlparse(value).path)[0] or "application/octet-stream"
            data = response.content
            filename = _download_name(value, mime, upload.fallback)
        with httpx2.Client(transport=self._transport, timeout=60.0) as client:
            uploaded = client.post(
                f"{job.base_url.rstrip('/')}/upload/image",
                headers=_headers(job),
                data={"type": "input"},
                files={"image": (filename, data, mime)},
            )
        if uploaded.status_code >= 400:
            raise ValueError(f"media upload failed: {uploaded.status_code} {uploaded.text[:200]}")
        body = uploaded.json()
        if not isinstance(body, dict) or not body.get("name"):
            raise ValueError("ComfyUI upload response has no input filename")
        return str(body["name"])

    def check_config(self, config: dict[str, object]) -> None:
        workflows = config.get("workflows")
        if not isinstance(workflows, dict) or not workflows:
            raise AdapterConfigError("至少要有一张工作流(`workflows`)")
        for key, workflow in workflows.items():
            if not isinstance(key, str) or not key.strip():
                raise AdapterConfigError("工作流的名字不能为空")
            check_workflow(key, workflow)

    def parameters(self, kind: str, upstream_model: str, config: dict[str, object]) -> dict[str, object] | None:
        """这张工作流收什么:由它的绑定推出来(ADR 0116)。没这张图、绑定坏了 → 说不上来。"""
        workflow = _workflow_in(config, upstream_model)
        if workflow is None:
            return None
        try:
            return bindings_of(workflow).descriptor(kind)
        except BindingError:
            return None

    def submit(self, job: JobContext) -> AdapterResult:
        try:
            workflow = _workflow(job)
            if not isinstance(workflow, dict) or not isinstance(workflow.get("prompt"), dict):
                return _failed("comfyui_config", f"unknown workflow: {job.upstream_model}")
            try:
                bindings = bindings_of(workflow)
                bindings.check_graph(workflow["prompt"])
            except BindingError as exc:
                return _failed("comfyui_binding_invalid", exc)
            graph = copy.deepcopy(workflow["prompt"])
            media: dict[str, tuple[object, str]] = {}
            #: 新工作流用 PrimitiveInt + `seed` 绑定,不再依赖 art-venture 的 RandomInt。
            #: 调用方没给 seed 时每次提交生成一个随机种子。
            inputs = dict(job.input)
            if bindings.get("seed") is not None and "seed" not in inputs:
                inputs["seed"] = secrets.randbelow(2**31)
            for key, value in inputs.items():
                binding = bindings.get(key)
                if binding is None:
                    #: 没绑定的键**不静默丢掉**:填了比例却出一张写死比例的图,比失败更糟(ADR 0116)。
                    #: 张数 1 是例外 —— 桌面端图像任务总带它,而单张就是每张图本来的样子。
                    if key == "n" and value == 1:
                        continue
                    return _failed("comfyui_parameter_unbound", key)
                if key in _MEDIA_COLLECTIONS:
                    if not isinstance(value, list):
                        return _failed(f"comfyui_{key}", f"{key} input must be a list")
                    if len(value) > len(binding.paths):
                        return _failed(f"comfyui_{key}", f"more {key} than bindings")
                    for item, path in zip(value, binding.paths):
                        media[path] = (item, _MEDIA_COLLECTIONS[key])
                elif key in IMAGE_KEYS or key == "reference_image":
                    media[binding.paths[0]] = (value, ".png")
                else:
                    try:
                        node_value = binding.node_value(value)
                    except BindingError as exc:
                        return _failed("comfyui_parameter_value", exc)
                    #: `seed` 可以同时写进多个采样器（两段式工作流要在两段都固定，才真的可复现）。
                    #: 其余标量仍然只写绑定声明的第一个位置。
                    for path in binding.paths if key == "seed" else binding.paths[:1]:
                        media.pop(path, None)
                        write(graph, path, node_value)
            try:
                for key in _MEDIA_COLLECTIONS:
                    binding = bindings.get(key)
                    if binding is None:
                        continue
                    used = len(inputs.get(key) or [])
                    _drop_media_nodes(graph, tuple(path for path in binding.paths[used:] if path not in media))
                uploads = _prepare_uploads(media)
            except BindingError as exc:
                return _failed("comfyui_binding_invalid", exc)
            except ValueError as exc:
                return _failed("comfyui_parameter_value", exc)
            for upload in uploads:
                filename = self._upload_media(job, upload)
                for path in upload.paths:
                    write(graph, path, filename)
            _name_output(graph, job)
            with httpx2.Client(transport=self._transport, timeout=60.0) as client:
                response = client.post(
                    f"{job.base_url.rstrip('/')}/prompt",
                    headers=_headers(job),
                    # Cloud 仅取成品和进度，按任务关闭采样预览，保留整张工作流的输出语义。
                    json={"prompt": graph, "client_id": job.job_id, "extra_data": {"preview_method": "none"}},
                )
            if response.status_code >= 400:
                return _failed("upstream_rejected", f"{response.status_code} {response.text[:300]}")
            body = response.json()
            if not isinstance(body, dict) or not body.get("prompt_id"):
                return _failed("comfyui_no_prompt", "no prompt_id in ComfyUI response")
            return AdapterResult(status="pending", provider_job_id=str(body["prompt_id"]))
        except Exception as exc:  # noqa: BLE001 —— 上游与配置错误统一进入任务失败结果
            return _failed("upstream_error", exc)

    def _queue_info(self, job: JobContext, provider_job_id: str) -> tuple[str, int | None, int | None]:
        """问 ComfyUI `/queue`;prompt_id 在 pending / running 里就交回位置。

        这不是任务的唯一真相(history 才是),但能回答「还在排队」和「前面有几个」。
        查询失败不影响轮询本身,只是这一轮没有队列位置。
        """
        try:
            base = job.base_url.rstrip("/")
            with httpx2.Client(transport=self._transport, timeout=30.0) as client:
                response = client.get(f"{base}/queue", headers=_headers(job))
            if response.status_code >= 400:
                return "", None, None
            queue = response.json()
            if not isinstance(queue, dict):
                return "", None, None

            def ids(value: object) -> list[str]:
                if not isinstance(value, list):
                    return []
                found = []
                for entry in value:
                    if isinstance(entry, list) and len(entry) > 1:
                        found.append(str(entry[1]))
                return found

            pending = ids(queue.get("queue_pending"))
            running = ids(queue.get("queue_running"))
            if provider_job_id in running:
                return "running", 0, len(pending)
            if provider_job_id in pending:
                return "pending", pending.index(provider_job_id) + 1, len(pending)
        except Exception:  # noqa: BLE001 —— 队列只是辅助信息,不能把一次正常轮询变失败
            pass
        return "", None, None

    def poll(self, job: JobContext, provider_job_id: str) -> AdapterResult:
        try:
            base = job.base_url.rstrip("/")
            with httpx2.Client(transport=self._transport, timeout=60.0) as client:
                response = client.get(
                    f"{base}/history/{quote(provider_job_id, safe='')}", headers=_headers(job)
                )
            if response.status_code >= 400:
                return _failed("upstream_rejected", f"{response.status_code} {response.text[:300]}")
            body = response.json()
            if not isinstance(body, dict):
                return _failed("comfyui_bad_history", "history response is not an object")
            record = body.get(provider_job_id)
            if record is None:
                queue_state, queue_position, queue_length = self._queue_info(job, provider_job_id)
                return AdapterResult(
                    status="running",
                    provider_job_id=provider_job_id,
                    queue_state=queue_state,
                    queue_position=queue_position,
                    queue_length=queue_length,
                )
            if not isinstance(record, dict):
                return _failed("comfyui_bad_history", "history entry is not an object")
            state = record.get("status") if isinstance(record.get("status"), dict) else {}
            status = str(state.get("status_str") or "").lower()
            if status in _FAILED_STATUSES:
                return _failed("comfyui_failed", status)
            completed = state.get("completed")
            if completed is False or (state and completed is not True and status != "success"):
                queue_state, queue_position, queue_length = self._queue_info(job, provider_job_id)
                return AdapterResult(
                    status="running",
                    provider_job_id=provider_job_id,
                    queue_state=queue_state,
                    queue_position=queue_position,
                    queue_length=queue_length,
                )
            outputs = record.get("outputs")
            if not isinstance(outputs, dict):
                return _failed("comfyui_no_artifacts", "no outputs in completed history")

            artifacts: list[AdapterArtifact] = []
            image_count = 0
            timed_output = False
            for node_output in outputs.values():
                if not isinstance(node_output, dict):
                    return _failed("comfyui_bad_outputs", "output node is not an object")
                for kind in _OUTPUT_KINDS:
                    entries = node_output.get(kind, [])
                    if not isinstance(entries, list):
                        return _failed("comfyui_bad_outputs", f"{kind} output is not an array")
                    for entry in entries:
                        if not isinstance(entry, dict) or not entry.get("filename"):
                            return _failed("comfyui_bad_outputs", "output has no filename")
                        filename = str(entry["filename"])
                        params = {
                            "filename": filename,
                            "subfolder": str(entry.get("subfolder") or ""),
                            "type": str(entry.get("type") or "output"),
                        }
                        with httpx2.Client(transport=self._transport, timeout=300.0) as client:
                            media = client.get(f"{base}/view", params=params, headers=_headers(job))
                        if media.status_code >= 400 or not media.content:
                            return _failed("comfyui_download_failed", f"{filename}: {media.status_code}")
                        is_video = _is_video_output(kind, entry)
                        mime = media.headers.get("content-type", "").split(";")[0].strip().lower()
                        if not mime or mime == "application/octet-stream":
                            mime = mimetypes.guess_type(filename)[0] or (
                                "audio/octet-stream" if kind == "audio" else "video/octet-stream"
                                if is_video else "image/octet-stream"
                            )
                        artifacts.append(AdapterArtifact(filename=filename, mime=mime, data=media.content))
                        if kind in {"images", "gifs"} and not is_video:
                            image_count += 1
                        else:
                            timed_output = True
            if not artifacts:
                return _failed("comfyui_no_artifacts", "completed history has no downloadable artifacts")
            usage: dict[str, int] = {}
            if image_count:
                usage["image"] = image_count
            if timed_output:
                usage["second"] = int(job.input.get("duration_seconds") or _default_seconds(job))
            return AdapterResult(
                status="succeeded",
                provider_job_id=provider_job_id,
                artifacts=artifacts,
                usage=usage,
            )
        except Exception as exc:  # noqa: BLE001 —— 轮询不能让 worker 因上游坏响应退出
            return _failed("upstream_error", exc)

    def cancel(self, job: JobContext, provider_job_id: str) -> bool:
        if not provider_job_id:
            return False
        try:
            base = job.base_url.rstrip("/")
            headers = _headers(job)
            with httpx2.Client(transport=self._transport, timeout=60.0) as client:
                response = client.get(f"{base}/queue", headers=headers)
            if response.status_code >= 400:
                return False
            queue = response.json()
            if not isinstance(queue, dict):
                return False

            def contains(entries: object) -> bool:
                return isinstance(entries, list) and any(
                    isinstance(entry, list) and len(entry) > 1 and str(entry[1]) == provider_job_id
                    for entry in entries
                )

            if contains(queue.get("queue_pending")):
                with httpx2.Client(transport=self._transport, timeout=60.0) as client:
                    deleted = client.post(f"{base}/queue", headers=headers, json={"delete": [provider_job_id]})
                return deleted.status_code < 400
            if contains(queue.get("queue_running")):
                with httpx2.Client(transport=self._transport, timeout=60.0) as client:
                    interrupted = client.post(f"{base}/interrupt", headers=headers)
                return interrupted.status_code < 400
            with httpx2.Client(transport=self._transport, timeout=60.0) as client:
                history = client.get(f"{base}/history/{quote(provider_job_id, safe='')}", headers=headers)
            if history.status_code >= 400:
                return False
            body = history.json()
            return isinstance(body, dict) and provider_job_id in body
        except Exception:  # noqa: BLE001 —— 无法确认取消时不得释放预占
            return False


ADAPTER = ComfyUIAdapter()
