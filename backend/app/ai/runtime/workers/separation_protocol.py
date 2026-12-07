"""分离 worker 和宿主之间的约定:输入、结果、失败怎么说。每个分离引擎的 worker 共用这一份。

跑在**引擎自己的 venv** 里(见 ai/runtime/separation_models),只用标准库,不许 import 本仓库 ——
那个解释器的 sys.path 上没有 app 包。

stdin:  JSON {"audio_path": str, "out_dir": str, "stems": [str], ...引擎自己的字段}
argv:   [result_json_path] —— 结果写**文件**:torch 和各家库会把进度条、警告直接打在 stdout/stderr 上。
output: JSON {"stems": {"vocals": path, "background": path}}
失败:  退出码非零,原因写进结果文件 {"error": {"key", "params"}}。key 是宿主文案表里的
        `providerErr_separation*`,由宿主按读的人的语言翻(这个解释器 import 不了文案表);
        stderr 上再留一行给日志。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, NoReturn

VOCALS = "vocals"
BACKGROUND = "background"


def fail(key: str, **params: object) -> NoReturn:
    """说不行,然后退出。给人看的那句话不在这里拼:只报 key 和参数。"""
    rendered = {name: str(value) for name, value in params.items()}
    print(f"{key} {json.dumps(rendered, ensure_ascii=False)}" if rendered else key, file=sys.stderr)
    if len(sys.argv) > 1:
        try:
            Path(sys.argv[1]).write_text(json.dumps({"error": {"key": key, "params": rendered}}, ensure_ascii=False),
                                         encoding="utf-8")
        except OSError:
            pass  # 写不进去就只剩 stderr 那一行;宿主会退回它
    raise SystemExit(1)


def read_request() -> tuple[Path, dict[str, Any], Path, set[str]]:
    """(结果文件, 请求, 输出目录, 想要哪几条)。参数不全就当场退出。"""
    if len(sys.argv) < 2:
        fail("usage: separation_<engine>.py <result_json_path>")
    try:
        request = json.loads(sys.stdin.read() or "{}")
    except ValueError as exc:
        fail(f"request is not valid JSON: {exc}")
    raw_out = str(request.get("out_dir") or "")
    if not raw_out:
        fail("request is missing out_dir")
    out_dir = Path(raw_out)
    out_dir.mkdir(parents=True, exist_ok=True)
    return Path(sys.argv[1]), request, out_dir, set(request.get("stems") or (VOCALS, BACKGROUND))


def audio_path(request: dict[str, Any]) -> Path:
    audio = Path(str(request.get("audio_path") or ""))
    if not audio.is_file():
        fail("providerErr_separationAudioMissing", path=audio)
    return audio


def write_stems(result_path: Path, stems: dict[str, Path]) -> None:
    for path in stems.values():
        if not path.is_file():
            fail("providerErr_separationWriteFailed", name=path.name)
    result_path.write_text(json.dumps({"stems": {name: str(path) for name, path in stems.items()}}, ensure_ascii=False),
                           encoding="utf-8")
