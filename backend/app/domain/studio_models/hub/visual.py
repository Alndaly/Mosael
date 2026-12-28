"""Recognize visual generation from public metadata, without loading model files."""

from __future__ import annotations

import re
from collections.abc import Iterable

_VISUAL_TASKS = {
    "text-to-image", "image-to-image", "text-to-video", "image-to-video", "video-to-video",
    "text-to-image-synthesis", "text-to-video-synthesis", "image-to-video-synthesis",
    "image-editing", "image-inpainting", "unconditional-image-generation",
}
_DIFFUSION_ARCHITECTURES = {"lumina2", "zimage", "flux", "flux2", "sd1", "sdxl", "sd3", "qwen_image", "wan"}
# ModelScope's pinned file list lacks task metadata. Match known weight
# basenames with a quantization suffix, never a repo name or a generic "image".
_VISUAL_WEIGHT = re.compile(
    r"(?:z[-_]image[-_]turbo|flux[.-]1[-_](?:dev|schnell)|qwen[-_]image|stable[-_]diffusion[-_]3)"
    r"[-_.](?:i?q\d[\w.-]*|bf16|f(?:16|32))\.(?:gguf|safetensors)"
)


def visual_format(row: dict, files: Iterable[str] = ()) -> str | None:
    """Use the same signals for displayed versions and the install-time snapshot."""
    tasks = {task.lower() for task in (row.get("tasks") or []) if isinstance(task, str)}
    if isinstance(pipeline := row.get("pipeline_tag"), str) and pipeline:
        tasks.add(pipeline.lower())
    # Explicit tasks take precedence over free-form tags on chat / VLM repositories.
    if tasks and not tasks.intersection(_VISUAL_TASKS):
        return None
    tags = {tag.lower().removeprefix("custom_tag:") for tag in (row.get("tags") or []) if isinstance(tag, str)}
    visual = bool(tasks or _VISUAL_TASKS.intersection(tag.removeprefix("task:") for tag in tags))
    paths = {name.lower() for name in files}
    if any(
        name.startswith(("split_files/diffusion_models/", "split_files/unet/"))
        and name.endswith((".safetensors", ".gguf"))
        for name in paths
    ):
        return "comfyui"
    if "comfyui" in tags and (visual or "diffusion-single-file" in tags):
        return "comfyui"

    folders = {name.partition("/")[0] for name in paths if "/" in name}
    if "model_index.json" in paths and folders & {"transformer", "unet"} and folders & {"vae", "scheduler"}:
        return "diffusers"
    gguf = row.get("gguf")
    weights = [name.rsplit("/", 1)[-1] for name in paths if name.endswith((".gguf", ".safetensors"))]
    if isinstance(gguf, dict) and str(gguf.get("architecture")).lower() in _DIFFUSION_ARCHITECTURES:
        return "gguf"
    if weights and all(_VISUAL_WEIGHT.fullmatch(name) for name in weights):
        visual = True
    if not visual:
        return None
    if any(name.endswith(".gguf") for name in weights):
        return "gguf"
    if row.get("library_name") == "diffusers" or tags & {"diffusers", "library:diffusers"}:
        return "diffusers"
    return "other"
