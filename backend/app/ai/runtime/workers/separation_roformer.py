"""BS-RoFormer 分离 worker(经 `audio-separator` 跑)。

跑在 roformer 引擎自己的 venv 里(见 `ai/runtime/separation_models`)。输入、结果、失败的说法见
`separation_protocol`。为什么默认用它而不是 demucs,见 ADR 0122。

**这是一个双轨模型**:直接给出「人声 / 伴奏」两轨,正好就是契约里的 `vocals` / `background`。不像
htdemucs 那样还要把鼓、贝斯、其他三轨加回去。

各家模型给伴奏起的名字不一样(`Instrumental`、`Other`、`No Vocals`、`Accompaniment`),这里统一叫
`background`。audio-separator 按 stem 名(不分大小写)把输出文件命名成 `custom_output_names` 给的名字,
所以输出目录里落的就是 `vocals.wav` / `background.wav`,不用去猜库生成的文件名。
"""

from __future__ import annotations

from pathlib import Path

if __package__:
    from .separation_protocol import BACKGROUND, VOCALS, audio_path, fail, read_request, write_stems
else:
    # 被引擎的解释器直接执行:sys.path 上只有这个目录,没有应用包。
    from separation_protocol import BACKGROUND, VOCALS, audio_path, fail, read_request, write_stems

#: 模型给的 stem 名 → 契约里的名字。
STEM_NAMES = {
    "vocals": VOCALS,
    "instrumental": BACKGROUND,
    "other": BACKGROUND,
    "no vocals": BACKGROUND,
    "accompaniment": BACKGROUND,
}


def separate(request: dict, out_dir: Path, wanted: set[str]) -> dict[str, Path]:
    audio = audio_path(request)
    model = str(request.get("model") or "")
    weights_dir = str(request.get("weights_dir") or "")
    if not model or not weights_dir:
        fail("request is missing model or weights_dir")
    try:
        from audio_separator.separator import Separator
    except ImportError as exc:  # pragma: no cover - 只在这个 venv 里才走得到
        fail("providerErr_separationNoEngine", engine="audio-separator", detail=exc)

    try:
        separator = Separator(model_file_dir=weights_dir, output_dir=str(out_dir), output_format="WAV")
        separator.load_model(model_filename=model)
        separator.separate(str(audio), custom_output_names=STEM_NAMES)
    except Exception as exc:  # noqa: BLE001 — 引擎自己的报错原样交给上层
        fail("providerErr_separationFailed", detail=exc)

    made = {name: out_dir / f"{name}.wav" for name in (VOCALS, BACKGROUND) if name in wanted}
    if VOCALS in made and not made[VOCALS].is_file():
        produced = ", ".join(sorted(path.name for path in out_dir.iterdir())) or "-"
        fail("providerErr_separationNoVocals", model=model, stems=produced)
    if BACKGROUND in made and not made[BACKGROUND].is_file():
        fail("providerErr_separationOnlyVocals", model=model)
    return made


def main() -> None:
    result_path, request, out_dir, wanted = read_request()
    write_stems(result_path, separate(request, out_dir, wanted))


if __name__ == "__main__":
    main()
