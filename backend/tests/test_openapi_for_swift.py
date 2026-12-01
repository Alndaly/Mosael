"""iOS 那份接口描述(ADR 0114 §3):可空字段换成「不必填」,别的不动 —— swift-openapi-generator 见到
`anyOf: [T, {"type": "null"}]` 会把整个字段丢掉,编译还照样通过。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from openapi_for_swift import swift_openapi  # noqa: E402


def test_可空的字段收成那个类型_并且不再必填() -> None:
    spec = {"components": {"schemas": {"Job": {
        "type": "object",
        "required": ["id", "result_asset_id", "error_hint"],
        "properties": {
            "id": {"type": "string"},
            "result_asset_id": {"anyOf": [{"type": "string"}, {"type": "null"}], "title": "Result", "default": None},
            "error_hint": {"anyOf": [{"$ref": "#/components/schemas/Hint"}, {"type": "null"}]},
            "either": {"anyOf": [{"type": "string"}, {"type": "integer"}, {"type": "null"}]},
            "plain": {"anyOf": [{"type": "string"}, {"type": "integer"}]},
        },
    }}}}
    job = swift_openapi(spec)["components"]["schemas"]["Job"]
    assert job["required"] == ["id"]
    assert job["properties"]["result_asset_id"] == {"type": "string", "title": "Result"}
    assert job["properties"]["error_hint"] == {"$ref": "#/components/schemas/Hint"}
    assert job["properties"]["either"] == {"anyOf": [{"type": "string"}, {"type": "integer"}]}
    assert job["properties"]["plain"] == {"anyOf": [{"type": "string"}, {"type": "integer"}]}, "不可空的不动"
    assert spec["components"]["schemas"]["Job"]["required"] == ["id", "result_asset_id", "error_hint"], "不改入参"


def test_真实的接口描述里不再有一处null分支() -> None:
    import json

    from app.main import app

    text = json.dumps(swift_openapi(app.openapi()))
    assert '{"type": "null"}' not in text
