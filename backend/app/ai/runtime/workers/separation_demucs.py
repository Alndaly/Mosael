"""demucs 分离 worker。

跑在 demucs 引擎自己的 venv 里(`ai/runtime/separation_models` 建、管那个 venv)。输入、结果、失败的说法
见 `separation_protocol` —— 每个分离引擎的 worker 都按那一份来。

**用 demucs 的 Python API,不另起 `python -m demucs.separate`。** 两个理由,第二个才是要紧的:子进程在这里
会成为外部命令的第二个出口(仓库只留一个,`core.child_process.run_logged`,而这个文件 import 不了它);
走 API 拿回来的是张量,于是「人声以外的全部」是一次张量相加,而不是一次 ffmpeg 混音 —— 后者默认的归一化
会把每条 stem 悄悄压到三分之一。

**「背景」是算出来的,不是挑出来的。** htdemucs 是四轨模型(人声 / 鼓 / 贝斯 / 其他),这条产品线要的是
「人声」和「其余全部」,所以把另外三条加回去。
"""

from __future__ import annotations

import os
from pathlib import Path

if __package__:
    from .separation_protocol import BACKGROUND, VOCALS, audio_path, fail, read_request, write_stems
else:
    # 被引擎的解释器直接执行:sys.path 上只有这个目录,没有应用包。
    from separation_protocol import BACKGROUND, VOCALS, audio_path, fail, read_request, write_stems


def separate(request: dict, out_dir: Path, wanted: set[str]) -> dict[str, Path]:
    audio = audio_path(request)
    model = str(request.get("model") or "htdemucs")
    try:
        from demucs.api import Separator, save_audio
    except ImportError as exc:  # pragma: no cover - 只在这个 venv 里才走得到
        fail("providerErr_separationNoEngine", engine="demucs", detail=exc)

    try:
        separator = Separator(model=model)
        _, stems = separator.separate_audio_file(audio)
    except Exception as exc:  # noqa: BLE001 — 引擎自己的报错原样交给上层
        fail("providerErr_separationFailed", detail=exc)

    if VOCALS not in stems:
        fail("providerErr_separationNoVocals", model=model, stems=", ".join(sorted(stems)))

    def save(tensor, target: Path) -> Path:
        save_audio(tensor, str(target), samplerate=separator.samplerate)
        return target

    made: dict[str, Path] = {}
    if VOCALS in wanted:
        made[VOCALS] = save(stems[VOCALS], out_dir / "vocals.wav")
    if BACKGROUND in wanted:
        others = [tensor for name, tensor in stems.items() if name != VOCALS]
        if not others:
            fail("providerErr_separationOnlyVocals", model=model)
        mixed = others[0]
        for tensor in others[1:]:
            # 直接相加 —— 这几条本来就是从同一段音频里拆出来的,加回去应该等于原样。
            # (ffmpeg 的 amix 默认会各除以路数,背景音会整体变轻。)
            mixed = mixed + tensor
        made[BACKGROUND] = save(mixed, out_dir / "background.wav")
    return made


def main() -> None:
    result_path, request, out_dir, wanted = read_request()
    # Demucs 4.1 先查 Hugging Face，失败时再查 Torch。两处缓存都要随该引擎一起卸载。
    weights = os.environ.setdefault("TORCH_HOME", str(out_dir.parent / "torch"))
    os.environ["HF_HUB_CACHE"] = str(Path(weights) / "huggingface")
    write_stems(result_path, separate(request, out_dir, wanted))


if __name__ == "__main__":
    main()
