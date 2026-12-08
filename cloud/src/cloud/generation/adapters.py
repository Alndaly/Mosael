"""JobAdapter 契约。厂商差异只在这里和 capability/config 里,核心不判断厂商名。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class AdapterArtifact:
    filename: str
    mime: str
    data: bytes


@dataclass(frozen=True)
class AdapterResult:
    """提交 / 轮询 / 取消的统一结果。"""

    status: str  # pending / running / succeeded / failed / cancelled
    provider_job_id: str | None = None
    artifacts: list[AdapterArtifact] = field(default_factory=list)
    usage: dict[str, int] = field(default_factory=dict)
    error_code: str = ""
    error_detail: str = ""
    #: 上游自己的队列位置。`state` 是 `pending` / `running`;`position` 从 1 开始,`running` 为 0。
    queue_state: str = ""
    queue_position: int | None = None
    queue_length: int | None = None


@dataclass(frozen=True)
class JobContext:
    job_id: str
    model_id: str
    input: dict[str, object]
    capability: dict[str, object]
    base_url: str
    upstream_model: str
    api_key: str
    config: dict[str, object]
    #: 供应商展示名(如「ComfyUI 5090」),只用于生成可读的产物文件名。
    provider_name: str = ""


class AdapterConfigError(ValueError):
    """供应商配置这个适配器用不了。消息说清是哪一项、为什么,管理后台原样给管理员看。"""


class JobAdapter(Protocol):
    name: str

    def check_config(self, config: dict[str, object]) -> None:
        """后台保存供应商之前核对它的配置;不对就抛 `AdapterConfigError`。

        配置只有一个来源 —— 后台(ADR 0116)。所以每条规则都要在保存那一刻查,坏配置根本存不进去,
        而不是等到某次任务跑到一半才失败。
        """
        ...

    def parameters(self, kind: str, upstream_model: str, config: dict[str, object]) -> dict[str, object] | None:
        """这条通道(这个上游模型 + 供应商配置)收什么,ADR 0015 同形的描述符;说不上来回 None(ADR 0116)。

        只看传进来的 `config` —— 和 `submit` 读的是同一份,「说能收」和「真的发出去」才对得上。
        """
        ...

    def submit(self, job: JobContext) -> AdapterResult: ...

    def poll(self, job: JobContext, provider_job_id: str) -> AdapterResult: ...

    def cancel(self, job: JobContext, provider_job_id: str) -> bool: ...


_ADAPTERS: dict[str, JobAdapter] = {}


def register(adapter: JobAdapter) -> None:
    _ADAPTERS[adapter.name] = adapter


def get(name: str) -> JobAdapter | None:
    return _ADAPTERS.get(name)


def names() -> list[str]:
    return sorted(_ADAPTERS)


def all() -> dict[str, JobAdapter]:
    return dict(_ADAPTERS)
