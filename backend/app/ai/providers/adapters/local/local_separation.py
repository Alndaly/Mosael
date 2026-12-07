"""本机分离引擎的公共部分 —— 契约的本地实现都从这里派生。

本机引擎**不在后端进程里跑模型**:分离跑在 `ai/runtime/workers/separation_<引擎>.py` 里,由这个引擎自己那个
venv 的解释器起成子进程。这里做的是每家都一样的三件事:说自己现在跑不跑得起来、把环境准备好、把一次请求
翻成那个子进程的输入输出(约定见 `workers/separation_protocol`)。各家只交代自己不一样的那一点:
请求里多带什么(`extra_payload`)、子进程要什么环境变量(`extra_env`)。

为什么要出进程,而不是在后端进程里 import 引擎:torch 会把后端进程撑大一个数量级,而且它和转写/克隆各自
钉的 torch 版本会打架 —— 那正是 asr 和 tts 各有一个 venv 的原因。
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from app.core.child_process import run_logged
from app.core.i18n import is_message_key

from app.ai.providers.contracts.separation import (
    SEPARATION_TIMEOUT_SECONDS,
    SeparationError,
    SeparationRequest,
)
from app.ai.runtime import separation_models, workers

logger = logging.getLogger(__name__)


class LocalSeparationAdapter:
    """跑在本机托管 venv 里的分离引擎。子类给出 `engine_id` 和 `label_key`,按需覆盖两个钩子。"""

    engine_id: str
    label_key: str

    def runtime_ready(self) -> bool:
        return separation_models.runtime_ready(self.engine_id)

    def ensure_runtime(self) -> None:
        separation_models.ensure_runtime(self.engine_id)

    def extra_payload(self) -> dict[str, Any]:
        """这家的 worker 在通用请求之外还要什么。"""
        return {}

    def extra_env(self) -> dict[str, str]:
        """这家的 worker 进程要的环境变量。"""
        return {}

    def separate(self, request: SeparationRequest, out_dir: Path) -> dict[str, Path]:
        python = separation_models.managed_venv_python(self.engine_id)
        # **判据是 import 得进来,不是解释器这个文件在不在**:半装的 venv 两者恰好一真一假,
        # 而那时 worker 报出来的会是一句用户无从下手的 import 错误。跑不起来就在这儿说清楚,
        # 并把子进程自己说的那句带上。
        if not separation_models.runtime_ready(self.engine_id):
            blame = separation_models.runtime_blame(self.engine_id)
            if blame:
                raise SeparationError("providerErr_separationRuntimeBroken", detail=blame)
            raise SeparationError("providerErr_separationRuntimeMissing")
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "audio_path": str(request.audio_path),
            "out_dir": str(out_dir),
            "model": separation_models.ENGINES[self.engine_id].model,
            "stems": list(request.stems),
            **self.extra_payload(),
        }
        # 结果写文件而不是读 stdout:torch 和各家库把进度条和警告直接打在 stdout 上。
        with tempfile.NamedTemporaryFile("r", suffix=".json", delete=False) as handle:
            result_path = Path(handle.name)
        env = {**os.environ, **self.extra_env()}
        try:
            #: 外部命令只从 run_logged 这一个口子出去 —— 它记命令、记耗时,失败时带上子进程自己说的那句话。
            completed = run_logged(
                [str(python), str(workers.separation_script(self.engine_id)), str(result_path)],
                what="音频分离",
                input=json.dumps(payload),
                capture_output=True,
                text=True,
                timeout=SEPARATION_TIMEOUT_SECONDS,
                env=env,
            )
            if completed.returncode != 0:
                raise worker_failure(result_path, completed)
            try:
                produced = json.loads(result_path.read_text(encoding="utf-8")).get("stems") or {}
            except (OSError, ValueError) as exc:
                raise SeparationError("providerErr_separationUnreadable", detail=str(exc)) from exc
        except subprocess.TimeoutExpired as exc:
            raise SeparationError("providerErr_separationTimeout") from exc
        finally:
            result_path.unlink(missing_ok=True)

        stems = {name: Path(path) for name, path in produced.items()}
        missing = [name for name in request.stems if name not in stems or not stems[name].is_file()]
        if missing:
            # **少给一条就报错,不静默返回半份** —— 少的那条会一路空到成片里。
            raise SeparationError("providerErr_separationMissingStems", stems=", ".join(missing))
        return stems


def worker_failure(result_path: Path, completed: subprocess.CompletedProcess) -> SeparationError:
    """子进程没做成 → 一条带 key 的错误。

    worker 说得出是哪一种(写在结果文件的 `error` 里,见 workers/separation_protocol.fail)就用它:
    worker 跑在引擎自己的隔离解释器里,import 不了文案表,所以它只报 key 和参数,由这边按
    读的人的语言翻。说不出(崩在 import 之前、被系统杀掉)才退回 stderr 的最后一行,原样
    放进 `detail`。
    """
    try:
        reported = json.loads(result_path.read_text(encoding="utf-8") or "{}").get("error")
    except (OSError, ValueError, AttributeError):
        reported = None
    if isinstance(reported, dict) and is_message_key(str(reported.get("key") or "")):
        params = reported.get("params") if isinstance(reported.get("params"), dict) else {}
        return SeparationError(str(reported["key"]), **{str(k): str(v) for k, v in params.items()})
    tail = (completed.stderr or completed.stdout or "").strip().splitlines()
    if tail:
        return SeparationError("providerErr_separationFailed", detail=tail[-1])
    return SeparationError("providerErr_separationExitCode", code=completed.returncode)
