"""Local plugin protocol. Only a configured interpreter and a staged asset cross the process boundary."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path


class Unavailable(Exception):
    """User-facing errors must never contain file names, traces or document contents."""


def message(zh: str, en: str) -> str:
    return zh if os.environ.get("MOSAEL_LOCALE", "zh").startswith("zh") else en


def setting(key: str, *, directory: bool = False) -> Path:
    path = Path(os.environ.get(key, "").strip())
    if not path.is_absolute() or not (path.is_dir() if directory else path.is_file()):
        raise Unavailable(
            message(
                f"请在连接中填写有效的 {key} 绝对路径。",
                f"Set a valid absolute path for {key}.",
            )
        )
    return path


def markdown(pages) -> dict:
    chunks = []
    has_text = False
    for i, text in enumerate(pages, 1):
        if i > 200:
            raise Unavailable(message("文档超过 200 页。", "Document exceeds 200 pages."))
        body = text.strip()
        has_text = has_text or bool(body)
        chunks.append(f"<!-- page: {i} -->\n\n{body}")
    if not has_text:
        raise Unavailable(
            message(
                "未识别到正文。请检查原件，或换用支持扫描件的 OCR。",
                "No text recognized. Check the source or use OCR for scans.",
            )
        )
    path = Path(os.environ["MOSAEL_PLUGIN_OUTPUT_DIR"]) / "document.md"
    path.write_text("\n\n".join(chunks), encoding="utf-8")
    return {"markdown": path.name, "pages": len(chunks)}


def _staged_file(value: str) -> Path:
    path = Path(value).resolve()
    base = Path(os.environ["MOSAEL_PLUGIN_OUTPUT_DIR"]).resolve() / "inputs"
    if not path.is_relative_to(base) or not path.is_file():
        raise Unavailable(message("只接受本次调用提供的素材副本。", "Expected a staged asset."))
    if path.stat().st_size > 200 * 1024 * 1024 and path.suffix.lower() in {
        ".pdf",
        ".docx",
        ".pptx",
        ".xlsx",
    }:
        raise Unavailable(message("文档不能超过 200 MB。", "Document exceeds 200 MB."))
    return path


def _python(tool, payload):
    python = setting("PYTHON_EXECUTABLE") if os.environ.get("PYTHON_EXECUTABLE") else Path(sys.executable)
    if not re.fullmatch(r"python(?:[0-9]+(?:[.][0-9]+)?)?(?:[.]exe)?", python.name.lower()):
        raise Unavailable(
            message(
                "PYTHON_EXECUTABLE 必须指向 Python 解释器。",
                "PYTHON_EXECUTABLE must point to Python.",
            )
        )
    # Do not resolve venv launchers to the system interpreter. The host owns the process group and timeout.
    result = subprocess.run(
        [str(python), "-I", str(Path(__file__).resolve())],
        input=json.dumps({"tool": tool, "input": payload}).encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
        env=dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            TRANSFORMERS_OFFLINE="1",
            HF_HUB_DISABLE_TELEMETRY="1",
            PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK="True",
            MPLBACKEND="Agg",
        ),
    )
    if result.returncode:
        raise Unavailable(
            message(
                "本机引擎无法启动，请检查 Python 环境和依赖版本。",
                "Local engine failed to start. Check Python and dependency versions.",
            )
        )
    reply = json.loads(result.stdout)
    if not reply["ok"]:
        raise Unavailable(reply["error"])
    return reply["output"]


def _answer(run, request):
    try:
        output = run(request["tool"], request["input"])
        return {"ok": True, "output": output}
    except Unavailable as exc:
        return {"ok": False, "error": str(exc)}
    except (ImportError, ModuleNotFoundError) as exc:
        module = (exc.name or "dependency").split(".")[0]
        return {
            "ok": False,
            "error": message(
                f"请在选定的 Python 环境中安装或修复 {module}。",
                f"Install or repair {module} in the selected Python environment.",
            ),
        }
    except Exception as exc:  # noqa: BLE001 - Never return engine diagnostics containing private paths or text.
        kind = type(exc).__name__
        return {
            "ok": False,
            "error": message(
                f"本机解析失败 ({kind})，请检查模型、依赖和文件格式。",
                f"Local processing failed ({kind}). Check models, libraries and file format.",
            ),
        }


def serve(*capabilities: str, native=None) -> None:
    def handle(tool, payload):
        if tool in capabilities:
            payload["file"] = str(_staged_file(payload.get("file", "")))
        elif tool != "check_environment":
            raise Unavailable(message("未知工具。", "Unknown tool."))
        return (native or _python)(tool, payload)

    request = json.load(sys.stdin)
    os.environ["MOSAEL_LOCALE"] = request.get("locale") or os.environ.get("MOSAEL_LOCALE", "zh")
    print(json.dumps(_answer(handle, request)))


def _offline(event, args):
    # Explicit paths and offline framework settings are primary. Also reject accidental Python URL fetches.
    if event == "socket.connect" and isinstance(args[1], tuple):
        raise Unavailable(
            message(
                "离线模式下无法联网，请先准备完整模型。",
                "Offline mode. Prepare all model files first.",
            )
        )


if __name__ == "__main__":
    # Native libraries can print directly to stdout. Keep one clean pipe for our JSON result.
    output = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)
    sys.addaudithook(_offline)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.modules["offline_runtime"] = sys.modules[__name__]
    from main import worker

    output.write(json.dumps(_answer(worker, json.load(sys.stdin))).encode())
    output.close()
