"""Requests to the local model manager only contain names, never arbitrary service URLs."""

from typing import Literal

from pydantic import Field

from app.api.schemas.base import ApiModel


class StudioInstallTask(ApiModel):
    key: str
    name: str
    state: Literal["queued", "running", "complete", "failed", "cancelled"]
    stage: str
    done: int
    total: int
    error: str
    result: dict | None
    cancelling: bool


class StudioModelSource(ApiModel):
    source: Literal["huggingface", "modelscope", "local"]
    file: str = Field(min_length=1, max_length=2048)
    repo: str = Field(default="", max_length=250)
    revision: str = Field(default="", max_length=128)


class StudioModelInstall(StudioModelSource):
    expected_key: str = Field(pattern=r"^ms-[a-f0-9]{20}$")


class StudioLocalTarget(ApiModel):
    vendor: Literal["ollama", "lmstudio", "vllm"]
    model: str = Field(min_length=1, max_length=240)


class StudioServiceSelection(StudioLocalTarget):
    allow_remote: bool = False


class StudioModelTiming(ApiModel):
    first_ms: int
    elapsed_ms: int
    tokens_per_second: float | None


class StudioSelection(ApiModel):
    key: str = Field(pattern=r"^ms-[a-f0-9]{20}$")


class StudioOllamaPull(ApiModel):
    model: str = Field(min_length=1, max_length=160)


class StudioChatChoice(ApiModel):
    provider_profile_id: str
    model: str
    location: Literal["local", "remote", "unknown"]


class StudioMachine(ApiModel):
    os: str
    arch: str
    cores: int
    memory: int
    free: int


class StudioEngine(ApiModel):
    engine: str
    version: str
    running: bool
    installed: bool
    supported: bool
    reason: str | None


class StudioModelEntry(StudioModelSource):
    key: str
    name: str
    engine: str
    size: int
    files: int
    stored: int
    managed: bool
    ready: bool
    running: bool


class StudioModelPlan(StudioModelEntry):
    additional: int
    reserve: int
    free: int
    low_memory: bool
    supported: bool
    reason: str
    replaces: bool


class StudioModelOverview(ApiModel):
    machine: StudioMachine
    engines: list[StudioEngine]
    library: list[StudioModelEntry]
    tasks: list[StudioInstallTask]


class StudioLocalModel(ApiModel):
    id: str
    location: Literal["local", "remote", "unknown"]
    format: str
    quant: str
    size: int


class StudioLocalService(ApiModel):
    vendor: Literal["ollama", "lmstudio", "vllm"]
    label: str
    url: str
    status: str
    can_start: bool = False
    models: list[StudioLocalModel]


class StudioSearchHit(ApiModel):
    source: Literal["huggingface", "modelscope"]
    repo: str
    license: str
    downloads: int
    likes: int
    tags: list[str]
    visual: bool = False


class StudioVariant(ApiModel):
    file: str
    engine: str
    size: int
    files: list[str]


class StudioRepository(ApiModel):
    source: Literal["huggingface", "modelscope"]
    repo: str
    revision: str
    license: str
    variants: list[StudioVariant]
    visual_format: Literal["diffusers", "comfyui", "gguf", "other"] | None = None
