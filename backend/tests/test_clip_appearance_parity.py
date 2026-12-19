from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from app.media.render_plan import _read_appearance


CONTRACT = json.loads((Path(__file__).parents[2] / "contracts" / "clip-appearance-cases.json").read_text())


def test_clip_appearance_contract_is_versioned() -> None:
    assert CONTRACT["contract"] == "clip-appearance"
    assert CONTRACT["version"] == 2


def test_backend_reads_every_clip_appearance_contract_case() -> None:
    for case in CONTRACT["cases"]:
        #: 过一遍 JSON:蒙版的角在后端是元组,契约里是数组。
        read = json.loads(json.dumps(asdict(_read_appearance(case["effects"]))))
        assert read == case["expected"], case["name"]
