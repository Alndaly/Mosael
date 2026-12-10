"""一个网关模型的参数面:它能收哪几个输入、各收什么值(ADR 0116)。

参数面是**通道**的事实,不是模型的配置:由每条启用通道背后的适配器说(`JobAdapter.parameters`),不在模型行上存副本。
故障转移会把任务交给任何一条通道,所以只有**全部通道都给出、且说法一致**时才是这个模型的参数面;否则说不上来(None)。

目录把它下发给桌面端(`/gateway/v1/models` 的 `parameters`);收任务时在预占积分之前按它核对输入(`check_input`)。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from cloud.domain.catalog import RoutedChannel
from cloud.errors import CloudError
from cloud.generation import adapters

#: 任务输入的键 → 描述符里的名字。素材在输入里是 URL,在描述符里是角色。
_DESCRIBED_AS = {
    "n": "num_images",
    "reference_images": "reference_image",
    "reference_videos": "reference_video",
    "reference_audios": "reference_audio",
}
#: 提示词是单独的语义格,不在参数键里逐项核对。
_ALWAYS = frozenset({"prompt"})
_PROMPT_MODES = frozenset({"required", "optional", "none"})


def of_model(kind: str, routes: Iterable[RoutedChannel]) -> dict[str, object] | None:
    answers: list[dict[str, object] | None] = []
    for route in routes:
        adapter = adapters.get(route.provider.adapter)
        answers.append(
            adapter.parameters(kind, route.channel.upstream_model, dict(route.provider.config or {}))
            if adapter is not None else None
        )
    if not answers or any(one is None for one in answers):
        return None
    first = answers[0]
    return first if all(one == first for one in answers[1:]) else None


def check_input(descriptor: Mapping[str, object], data: Mapping[str, object]) -> None:
    """按参数面核对一份(已过 `validation.normalize_job_input` 的)输入。没声明的键、越界的值都拒,带 `field`。"""
    keys = set(_strings(descriptor.get("parameter_keys")))
    prompt_mode = str(descriptor.get("prompt") or "required")
    if prompt_mode not in _PROMPT_MODES:
        prompt_mode = "required"
    has_prompt = bool(str(data.get("prompt") or "").strip())
    if prompt_mode == "required" and not has_prompt:
        raise _refused("parameter_value_invalid", "prompt")
    if prompt_mode == "none" and has_prompt:
        raise _refused("parameter_not_supported", "prompt")
    for key, value in data.items():
        if key in _ALWAYS:
            continue
        name = _DESCRIBED_AS.get(key, key)
        if name not in keys:
            #: 张数 1 是每张图本来的样子,桌面端图像任务总带它。
            if key == "n" and value == 1:
                continue
            raise _refused("parameter_not_supported", key)
        if not _allowed(descriptor, name, value):
            raise _refused("parameter_value_invalid", key)
    for group in descriptor.get("requires_source") or []:
        if isinstance(group, list) and not any(_has_source(data, role) for role in group):
            raise _refused("parameter_value_invalid", str(group[0]) if group else "source")


def _refused(code: str, field: str) -> CloudError:
    return CloudError(400, code, details={"field": field}, field=field)


def _allowed(descriptor: Mapping[str, object], name: str, value: object) -> bool:
    if name == "num_images":
        return _within(value, 1, descriptor.get("max_num_images"))
    if name == "duration_seconds":
        return _within(value, descriptor.get("min_duration_seconds") or 1, descriptor.get("max_duration_seconds"))
    if name == "aspect_ratio" and "aspect_ratios" in descriptor:
        return value in _strings(descriptor["aspect_ratios"])
    if name == "megapixels":
        schema = (descriptor.get("parameter_schema") or {}).get("megapixels")
        if not isinstance(schema, Mapping):
            return True
        if isinstance(schema.get("enum"), list):
            return value in schema["enum"]
        return _within_number(value, schema.get("minimum"), schema.get("maximum"))
    if name == "seed":
        schema = (descriptor.get("parameter_schema") or {}).get("seed")
        if not isinstance(schema, Mapping):
            return True
        return _within_number(value, schema.get("minimum"), schema.get("maximum"))
    limits = descriptor.get("source_limits")
    if isinstance(limits, Mapping) and name in limits:
        count = len(value) if isinstance(value, list) else 1
        return count <= int(limits[name])
    return True


def _within_number(value: object, minimum: object, maximum: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    low = minimum if isinstance(minimum, (int, float)) else 0
    return value >= low and (not isinstance(maximum, (int, float)) or value <= maximum)


def _within(value: object, minimum: object, maximum: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    low = minimum if isinstance(minimum, int) else 1
    return value >= low and (not isinstance(maximum, int) or value <= maximum)


def _has_source(data: Mapping[str, object], role: str) -> bool:
    key = next((one for one, name in _DESCRIBED_AS.items() if name == role), role)
    value = data.get(key)
    return bool(value)


def _strings(value: object) -> list[str]:
    return [str(one) for one in value] if isinstance(value, list) else []
