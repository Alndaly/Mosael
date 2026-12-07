"""demucs(htdemucs)分离 —— 本机备选引擎。默认用的是 BS-RoFormer(见 roformer_separation 与 ADR 0122)。"""

from __future__ import annotations

from app.ai.providers.adapters.local.local_separation import LocalSeparationAdapter
from app.ai.runtime import separation_models


class DemucsSeparationAdapter(LocalSeparationAdapter):
    engine_id = "demucs"
    label_key = "sepEngine_demucs"

    def extra_env(self) -> dict[str, str]:
        # demucs 经 TORCH_HOME 找权重缓存:指到应用自己的数据目录,不落用户主目录。
        return {"TORCH_HOME": str(separation_models.weights_dir(self.engine_id))}
