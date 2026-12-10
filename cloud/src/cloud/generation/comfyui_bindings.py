"""ComfyUI 工作流的绑定:一张图能收哪几个输入、各写到哪一格、收什么值(ADR 0116)。

绑定是这张工作流**参数面的唯一来源**:清单加载用它校验图、适配器用它写图、也用它推出给桌面端的描述符。
三件事读同一份解析结果,所以「说能收」和「真的写进图」对不上的情况在结构上不存在。

绑定的两种写法:

- 字符串:一条路径,值原样写进去(`"30.inputs.text"`)。
- 对象:`path`(参考图是 `paths`)加上这一格收什么 —— 张数 `max`、时长 `min` / `max`、枚举 `choices`(对外值 → 节点值)、
  `default`;参考图可以 `required`。

路径是 `<节点 id>.inputs.<输入名>[.<子键>…]`。
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

#: 写的是图片:适配器先把 URL / data URI 传进 ComfyUI,再把返回的文件名写进这一格。
IMAGE_KEYS = frozenset({"first_frame", "last_frame", "image", "mask"})
REFERENCE_IMAGES = "reference_images"
REFERENCE_VIDEOS = "reference_videos"
REFERENCE_AUDIOS = "reference_audios"
#: 能带取值约束的键,和各自允许的约束。其余键只收字符串路径。
_CONSTRAINTS: dict[str, frozenset[str]] = {
    "n": frozenset({"max"}),
    "duration_seconds": frozenset({"min", "max", "default"}),
    "aspect_ratio": frozenset({"choices", "default"}),
    #: ResolutionSelector 的像素量（百万像素）。这是「尺寸」链路里真正决定输出大小的数值，和画幅比例分开。
    "megapixels": frozenset({"choices", "default", "min", "max"}),
    "seed": frozenset({"min", "max", "default"}),
}
#: 素材角色(描述符里的名字)。参考图 / 参考视频在任务输入里是复数,在描述符里是单数角色。
_SOURCE_ROLES = {
    REFERENCE_IMAGES: "reference_image",
    REFERENCE_VIDEOS: "reference_video",
    REFERENCE_AUDIOS: "reference_audio",
    "first_frame": "first_frame",
    "last_frame": "last_frame",
    "mask": "mask",
}



class BindingError(ValueError):
    """绑定写得不对,或和图对不上。清单加载时抛,整份清单不落库。"""


@dataclass(frozen=True)
class Binding:
    key: str
    paths: tuple[str, ...]
    minimum: int | None = None
    maximum: int | None = None
    #: 对外值 → 节点值。空 = 不限取值,原样写。
    choices: Mapping[str, object] = field(default_factory=dict)
    default: object = None
    required: bool = False

    def node_value(self, value: object) -> object:
        """对外值 → 写进图的值。枚举外的值抛 `BindingError`(适配器据此让任务失败,不静默换成别的)。"""
        if not self.choices:
            return value
        if isinstance(value, str) and value in self.choices:
            return self.choices[value]
        #: `megapixels` 的 choices 键来自 JSON 对象，只能是字符串；桌面端发来的是数字。
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            for name, mapped in self.choices.items():
                try:
                    if float(name) == float(value):
                        return mapped
                except ValueError:
                    continue
        raise BindingError(f"`{self.key}` 不收 {value!r}")


@dataclass(frozen=True)
class Bindings:
    items: Mapping[str, Binding]

    def get(self, key: str) -> Binding | None:
        return self.items.get(key)

    def check_graph(self, graph: Mapping[str, Any]) -> None:
        """每条路径在这张 API 图里都解析得到。此前只在运行时写图那一刻才发现。"""
        for binding in self.items.values():
            for path in binding.paths:
                _resolve_parent(graph, path)

    def descriptor(self, kind: str) -> dict[str, object]:
        """推给桌面端的参数描述符(ADR 0015 的形状)。**没绑定的就不声明。**"""
        keys: list[str] = []
        described: dict[str, object] = {}
        limits: dict[str, int] = {}
        required: list[list[str]] = []
        prompt = self.items.get("prompt")
        for key, binding in self.items.items():
            if key in {"prompt", "seed"}:
                continue
            if key in _SOURCE_ROLES:
                role = _SOURCE_ROLES[key]
                keys.append(role)
                limits[role] = len(binding.paths)
                if binding.required:
                    required.append([role])
                continue
            name = "num_images" if key == "n" else key
            keys.append(name)
            if key == "n" and binding.maximum is not None:
                described["max_num_images"] = binding.maximum
            elif key == "duration_seconds":
                if binding.minimum is not None:
                    described["min_duration_seconds"] = binding.minimum
                if binding.maximum is not None:
                    described["max_duration_seconds"] = binding.maximum
                if binding.default is not None:
                    described["default_duration_seconds"] = binding.default
            elif key == "aspect_ratio" and binding.choices:
                described["aspect_ratios"] = list(binding.choices)
                if binding.default is not None:
                    described["default_aspect_ratio"] = binding.default
            elif key == "megapixels":
                spec: dict[str, object] = {"type": "number"}
                if binding.choices:
                    values = list(binding.choices)
                    numeric = _all_numbers(values)
                    spec["enum"] = [_number(name) for name in values] if numeric else values
                if binding.minimum is not None:
                    spec["minimum"] = binding.minimum
                if binding.maximum is not None:
                    spec["maximum"] = binding.maximum
                if binding.default is not None:
                    spec["default"] = _number(binding.default) if _is_number(binding.default) else binding.default
                described.setdefault("parameter_schema", {})[key] = spec
        prompt_mode = "none" if prompt is None else ("required" if prompt.required else "optional")
        descriptor: dict[str, object] = {
            "modes": _modes(kind, limits, required), "parameter_keys": keys, "prompt": prompt_mode, **described,
        }
        if limits:
            descriptor["source_limits"] = limits
        if required:
            descriptor["requires_source"] = required
        return descriptor


def _is_number(value: object) -> bool:
    if isinstance(value, bool):
        return False
    try:
        float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return True


def _all_numbers(values: list[str]) -> bool:
    return all(_is_number(value) for value in values)


def _number(value: object) -> int | float:
    number = float(value)  # type: ignore[arg-type]
    return int(number) if number.is_integer() else number


def _modes(kind: str, limits: Mapping[str, int], required: list[list[str]]) -> list[str]:
    if kind == "image":
        if "mask" in limits:
            return ["image-to-image"]
        if "reference_image" not in limits:
            return ["text-to-image"]
        return ["image-to-image"] if ["reference_image"] in required else ["text-to-image", "image-to-image"]
    if kind == "video":
        modes: list[str] = []
        if "first_frame" in limits:
            modes.extend(["text-to-video", "image-to-video"])
        if "reference_image" in limits or "reference_video" in limits or "reference_audio" in limits:
            modes.append("reference-to-video")
        return modes or ["text-to-video"]
    return [f"text-to-{kind}"]


def parse(raw: object) -> Bindings:
    """清单 / 供应商配置里的 `bindings` → `Bindings`。格式不对抛 `BindingError`。

    单图编辑工作流历史上会把参考图写成单数 `reference_image: "<路径>"`；它和
    `reference_images: {"paths": [...]}` 是同一件事。这里统一归一到后者，避免描述符把
    它当成一个普通参数、桌面上没有传图入口。
    """
    if not isinstance(raw, Mapping):
        raise BindingError("bindings 必须是对象")
    if "reference_image" in raw and "reference_images" in raw:
        raise BindingError("reference_image 与 reference_images 只能写一个")
    if "reference_video" in raw and "reference_videos" in raw:
        raise BindingError("reference_video 与 reference_videos 只能写一个")
    if "reference_audio" in raw and "reference_audios" in raw:
        raise BindingError("reference_audio 与 reference_audios 只能写一个")
    items: dict[str, Binding] = {}
    for key, value in raw.items():
        name = str(key)
        if name == "reference_image":
            items["reference_images"] = _binding("reference_images", {"paths": [value]})
        elif name == "reference_video":
            items["reference_videos"] = _binding("reference_videos", {"paths": [value]})
        elif name == "reference_audio":
            items["reference_audios"] = _binding("reference_audios", {"paths": [value]})
        else:
            items[name] = _binding(name, value)
    return Bindings(items)


def _binding(key: str, raw: object) -> Binding:
    if key == "prompt":
        if isinstance(raw, str):
            return Binding(key=key, paths=(_path(key, raw),), required=True)
        if not isinstance(raw, Mapping):
            raise BindingError("prompt 绑定必须是路径或对象")
        extra = set(raw) - {"path", "required"}
        if extra:
            raise BindingError(f"prompt 绑定不认识 {', '.join(sorted(extra))}")
        required = raw.get("required", True)
        if not isinstance(required, bool):
            raise BindingError("prompt 的 required 必须是布尔值")
        return Binding(key=key, paths=(_path(key, raw.get("path")),), required=required)
    if key == "mask" and isinstance(raw, Mapping):
        extra = set(raw) - {"path", "required"}
        if extra:
            raise BindingError(f"mask 绑定不认识 {', '.join(sorted(extra))}")
        required = raw.get("required", False)
        if not isinstance(required, bool):
            raise BindingError("mask 的 required 必须是布尔值")
        return Binding(key=key, paths=(_path(key, raw.get("path")),), required=required)
    if key == "seed" and isinstance(raw, Mapping) and "paths" in raw:
        allowed = {"paths", "min", "max", "default"}
        extra = set(raw) - allowed
        if extra:
            raise BindingError(f"seed 绑定不认识 {', '.join(sorted(extra))}")
        paths = raw.get("paths")
        if not isinstance(paths, list) or not paths:
            raise BindingError("seed 的 paths 必须是非空路径数组")
        minimum = _integer(key, "min", raw.get("min"), floor=0)
        maximum = _integer(key, "max", raw.get("max"), floor=0)
        if minimum is not None and maximum is not None and minimum > maximum:
            raise BindingError("seed 的 min 大于 max")
        default = raw.get("default")
        if default is not None:
            default = _integer(key, "default", default, floor=0)
            if (minimum is not None and default < minimum) or (maximum is not None and default > maximum):
                raise BindingError("seed 的 default 不在区间里")
        return Binding(key=key, paths=tuple(_path(key, one) for one in paths), minimum=minimum,
                       maximum=maximum, default=default)
    if isinstance(raw, str):
        if key in {REFERENCE_IMAGES, REFERENCE_VIDEOS, REFERENCE_AUDIOS}:
            raise BindingError(f"{key} 绑定必须写 paths")
        return Binding(key=key, paths=(_path(key, raw),))
    if key in {REFERENCE_IMAGES, REFERENCE_VIDEOS, REFERENCE_AUDIOS} and isinstance(raw, list):
        raise BindingError(f"{key} 绑定要写成 {{\"paths\": [...]}}")
    if not isinstance(raw, Mapping):
        raise BindingError(f"`{key}` 绑定必须是路径或对象")
    if key in {REFERENCE_IMAGES, REFERENCE_VIDEOS, REFERENCE_AUDIOS}:
        paths = raw.get("paths")
        if not isinstance(paths, list) or not paths:
            raise BindingError(f"{key} 绑定的 paths 必须是非空路径数组")
        extra = set(raw) - {"paths", "required"}
        if extra:
            raise BindingError(f"{key} 绑定不认识 {', '.join(sorted(extra))}")
        required = raw.get("required", False)
        if not isinstance(required, bool):
            raise BindingError(f"{key} 的 required 必须是布尔值")
        return Binding(key=key, paths=tuple(_path(key, one) for one in paths), required=required)
    allowed = _CONSTRAINTS.get(key)
    if allowed is None:
        raise BindingError(f"`{key}` 只能写成路径字符串")
    extra = set(raw) - allowed - {"path"}
    if extra:
        raise BindingError(f"`{key}` 绑定不认识 {', '.join(sorted(extra))}")
    path = _path(key, raw.get("path"))
    floor = 0 if key == "seed" else 1
    minimum = _integer(key, "min", raw.get("min"), floor=floor)
    maximum = _integer(key, "max", raw.get("max"), floor=floor)
    if minimum is not None and maximum is not None and minimum > maximum:
        raise BindingError(f"`{key}` 的 min 大于 max")
    choices = raw.get("choices", {})
    if not isinstance(choices, Mapping) or ("choices" in raw and not choices) or not all(
        isinstance(name, str) and name for name in choices
    ):
        raise BindingError(f"`{key}` 的 choices 必须是非空的「对外值 → 节点值」表")
    default = raw.get("default")
    if default is not None:
        if choices and default not in choices:
            raise BindingError(f"`{key}` 的 default 不在 choices 里")
        if minimum is not None or maximum is not None:
            number = _integer(key, "default", default, floor=floor)
            if (minimum is not None and number < minimum) or (maximum is not None and number > maximum):
                raise BindingError(f"`{key}` 的 default 不在区间里")
    return Binding(key=key, paths=(path,), minimum=minimum, maximum=maximum, choices=dict(choices), default=default)


def _path(key: str, value: object) -> str:
    if not isinstance(value, str):
        raise BindingError(f"`{key}` 的路径必须是字符串")
    parts = value.split(".")
    if len(parts) < 3 or any(not part for part in parts) or parts[1] != "inputs":
        raise BindingError(f"`{key}` 的路径不合法: {value}")
    return value


def _integer(key: str, name: str, value: object, *, floor: int = 1) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < floor:
        raise BindingError(f"`{key}` 的 {name} 必须是不小于 {floor} 的整数")
    return value


def _resolve_parent(graph: Mapping[str, Any], path: str) -> dict[str, Any]:
    parts = path.split(".")
    current: Any = graph
    for part in parts[:-1]:
        current = current.get(part) if isinstance(current, Mapping) else None
        if not isinstance(current, dict):
            raise BindingError(f"绑定在图里找不到: {path}")
    if parts[-1] not in current:
        raise BindingError(f"绑定在图里找不到: {path}")
    return current


def write(graph: dict[str, Any], path: str, value: object) -> None:
    """把值写进图里那一格(那一格必须已经在图里)。"""
    _resolve_parent(graph, path)[path.split(".")[-1]] = copy.deepcopy(value)
