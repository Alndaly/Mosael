"""BS-RoFormer 分离(经 audio-separator)—— 本机默认引擎(ADR 0122)。"""

from __future__ import annotations

from typing import Any

from app.ai.providers.adapters.local.local_separation import LocalSeparationAdapter
from app.ai.runtime import separation_models


class RoformerSeparationAdapter(LocalSeparationAdapter):
    engine_id = "roformer"
    label_key = "sepEngine_roformer"

    def extra_payload(self) -> dict[str, Any]:
        # audio-separator 默认把权重写到 /tmp:指到应用自己的数据目录,重启不丢、卸载能删干净。
        return {"weights_dir": str(separation_models.weights_dir(self.engine_id))}
