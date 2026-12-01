"""iOS 客户端用的那份接口描述(ADR 0114 §3):和 `backend/openapi.json` 同一份内容,只把「可空」换一种写法。

Pydantic 把 `str | None` 写成 `anyOf: [{"type": "string"}, {"type": "null"}]`。swift-openapi-generator 不认那个
`{"type": "null"}`,而且不是只跳过那一支 —— **整个字段都被丢掉**(`GenerationJobOut` 的 `result_asset_id`、`job_id`、
`error` 全没了),编译照样通过,数据静默丢失。

这里把每个「某类型或 null」收成那个类型本身,并把这一格从所在对象的 `required` 里拿掉 —— 生成器对不必填的字段
本来就生成 `T?`,意思一样。别的不动。由 `scripts/export_openapi.py` 一起写出、一起 `--check`,不手改。
"""

from __future__ import annotations

import copy
from typing import Any

NULL = {"type": "null"}


def _without_null(schema: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """`anyOf` 里有 null 那一支就拿掉;只剩一支时摊平成它(标题、说明等照留,null 的缺省值不留)。"""
    options = schema.get("anyOf")
    if not isinstance(options, list) or NULL not in options:
        return schema, False
    rest = [one for one in options if one != NULL]
    extra = {key: value for key, value in schema.items() if key != "anyOf" and not (key == "default" and value is None)}
    if len(rest) == 1:
        return {**rest[0], **extra}, True
    return {**extra, "anyOf": rest}, True


def _walk(node: Any) -> Any:
    if isinstance(node, list):
        return [_walk(item) for item in node]
    if not isinstance(node, dict):
        return node
    node, _ = _without_null(node)
    properties = node.get("properties")
    if isinstance(properties, dict):
        nullable: set[str] = set()
        for name, schema in list(properties.items()):
            flattened, was_nullable = _without_null(schema) if isinstance(schema, dict) else (schema, False)
            if was_nullable:
                nullable.add(name)
            properties[name] = _walk(flattened)
        if nullable and isinstance(node.get("required"), list):
            node["required"] = [name for name in node["required"] if name not in nullable]
            if not node["required"]:
                del node["required"]
    for key, value in node.items():
        if key != "properties":
            node[key] = _walk(value)
    return node


def swift_openapi(spec: dict[str, Any]) -> dict[str, Any]:
    """`spec` 的一份副本,可空字段改成「不必填」的写法。不改入参。"""
    return _walk(copy.deepcopy(spec))
