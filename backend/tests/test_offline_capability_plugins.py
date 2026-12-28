"""Run the installed packages on the process boundary, without requiring a network or model weights."""

from __future__ import annotations

import json
import os
import runpy
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app.domain.analysis.detectors import _clean_output
from app.domain.documents.plugin_parse import sections_from_markdown
from app.domain.plugins import bundled
from tests.util import fresh_client


@pytest.fixture(scope="module")
def package_dir(tmp_path_factory):
    target = tmp_path_factory.mktemp("offline-packages")
    for package in bundled.plugins():
        if package.id not in {f"dev.mosael.{name}" for name in ("paddleocr", "docling", "mediapipe", "apple-vision")}:
            continue
        folder = shutil.copytree(package.source, target / package.id)
        for helper in package.helpers():
            shutil.copy2(helper, folder / helper.name)
    return target


@pytest.fixture
def installed(package_dir, tmp_path):
    (tmp_path / "inputs").mkdir()
    return lambda name: package_dir / f"dev.mosael.{name}"


def _call(folder: Path, scratch: Path, tool: str, *, config=None, **payload):
    env = {k: v for k, v in os.environ.items() if k.upper() in {"PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP"}}
    env.update(MOSAEL_PLUGIN_OUTPUT_DIR=str(scratch), PYTHON_EXECUTABLE=sys.executable)
    env.update(config or {})
    result = subprocess.run(
        [sys.executable, str(folder / "main.py")],
        input=json.dumps({"tool": tool, "input": payload, "locale": "en"}),
        text=True, env=env, check=True, capture_output=True, timeout=20,
    )
    return json.loads(result.stdout)


@pytest.mark.parametrize(("package", "capabilities"), [
    ("apple-vision", ["document_parse", "subject_detect"]),
    ("mediapipe", ["subject_detect"]), ("docling", ["document_parse"]), ("paddleocr", ["document_parse"]),
])
def test_offline_plugins_have_a_preflight_and_only_spawn_local_processes(installed, package, capabilities):
    folder = installed(package)
    manifest = json.loads((folder / "mosael.plugin.json").read_text())
    assert manifest["provides"] == capabilities
    assert manifest["permissions"] == ["process:spawn"]
    tools = {item["name"]: item for item in manifest["tools"]["declare"]}
    assert "check_environment" in tools
    for capability in capabilities:
        assert tools[capability]["effects"] == "none"
        assert tools[capability]["input_schema"]["properties"]["file"]["format"] == "asset"
    assert (folder / "offline_runtime.py").is_file()


@pytest.mark.parametrize(("package", "message"), [
    ("mediapipe", "MODEL_FILE"), ("paddleocr", "DETECTION_DIR"), ("docling", "PYTHON_EXECUTABLE"),
])
def test_no_download_or_fallback_if_missing(installed, tmp_path, package, message):
    config = {"PYTHON_EXECUTABLE": "python;echo secret"} if package == "docling" else {}
    reply = _call(installed(package), tmp_path, "check_environment", config=config)
    assert reply["ok"] is False and message in reply["error"]
    assert "secret" not in reply["error"]


@pytest.mark.parametrize("package", ["apple-vision", "mediapipe", "docling", "paddleocr"])
def test_accept_only_staged_assets(installed, tmp_path, package):
    folder = installed(package)
    tool = "subject_detect" if package == "mediapipe" else "document_parse"
    reply = _call(folder, tmp_path, tool, file=str(folder / "main.py"))
    assert not reply["ok"] and "asset" in reply["error"]


def test_zero_subjects_and_top_left_coordinates_match_the_timeline(installed):
    helpers = runpy.run_path(str(installed("mediapipe") / "offline_vision.py"))
    item = helpers["box"](-0.1, 0.1, 0.4, 0.5, 0.7, "cat")
    result = _clean_output(helpers["detection"]([{"seconds": 0, "subjects": [item]}], 0))
    assert result["focus"] == {"x": -0.7, "y": -0.3, "score": 0.7}
    assert result["frames"][0]["subjects"][0]["width"] == 0.6
    empty = _clean_output(helpers["detection"]([{"seconds": 0, "subjects": []}], 0))
    assert empty["focus"] == {"x": 0, "y": 0, "score": 0}


def test_sampling_matches_the_host_and_rejects_invalid_times(installed):
    sample = runpy.run_path(str(installed("mediapipe") / "offline_vision.py"))["sample_times"]
    assert sample(8, [], 2) == [2, 6]
    assert sample(1, [0.5, 1], 4) == [0.5, 0.96]
    for times in [[float("nan")], [-1], [9], [0] * 13]:
        with pytest.raises(ValueError):
            sample(8, times, 4)


def test_pages_are_delivered_as_markdown_with_page_numbers(installed, monkeypatch, tmp_path):
    monkeypatch.setenv("MOSAEL_PLUGIN_OUTPUT_DIR", str(tmp_path))
    runtime = runpy.run_path(str(installed("paddleocr") / "offline_runtime.py"))
    result = runtime["markdown"](["第一页", "", "第三页"])
    kind, pages = sections_from_markdown((tmp_path / result["markdown"]).read_text())
    assert kind == "page" and pages[-1].index == 3
    assert pages[0].markdown == "第一页"


def test_local_environment_check_from_the_host(tmp_path):
    client = fresh_client()
    packages = {item["id"]: item for item in client.get("/api/plugins").json()}
    for pkg in ("paddleocr", "docling", "mediapipe", "apple-vision"):
        assert not any(item["enabled"] for item in packages["dev.mosael." + pkg]["instances"])
    created = client.post("/api/plugins/dev.mosael.mediapipe/instances", json={
        "config": {"PYTHON_EXECUTABLE": sys.executable, "MODEL_FILE": str(tmp_path / "private.tflite")},
    })
    assert created.is_success, created.text
    base = "/api/plugins/instances/" + created.json()["id"]
    assert client.patch(base + "/permissions", json={"grants": {"process:spawn": True}}).is_success
    assert client.patch(base, json={"enabled": True}).is_success
    reply = client.post(base + "/tools/check_environment/invoke", json={"input": {}})
    assert "MODEL_FILE" in reply.text and "private.tflite" not in reply.text, reply.text


def test_paddle_uses_configured_models_and_keeps_native_logs_off_the_protocol(installed, tmp_path):
    folder = shutil.copytree(installed("paddleocr"), tmp_path / "test-engine")
    (folder / "yaml.py").write_text("import json\nsafe_load = json.loads\n")
    (folder / "paddleocr.py").write_text("""
import os
class PaddleOCR:
    def __init__(self, **options):
        assert options['text_detection_model_dir'] == os.environ['DETECTION_DIR']
        assert options['text_recognition_model_dir'] == os.environ['RECOGNITION_DIR']
        assert not options['use_doc_orientation_classify'] and not options['use_doc_unwarping']
        os.write(1, b"native output")
    def predict_iter(self, input):
        assert input.endswith('scan.pdf')
        yield {"rec_texts": ["one", "two"]}
        yield {"rec_texts": ["three"]}
""")
    config = {}
    for key, role in [("DETECTION_DIR", "det"), ("RECOGNITION_DIR", "rec")]:
        path = tmp_path / role
        path.mkdir()
        (path / "inference.json").touch()
        (path / "inference.pdiparams").touch()
        (path / "inference.yml").write_text(json.dumps({"Global": {"model_name": "model_" + role}}))
        config[key] = str(path)
    source = tmp_path / "inputs" / "scan.pdf"
    source.touch()
    reply = _call(folder, tmp_path, "document_parse", file=str(source), config=config)
    assert reply == {"ok": True, "output": {"pages": 2, "markdown": "document.md"}}
    kind, pages = sections_from_markdown((tmp_path / "document.md").read_text())
    assert kind == "page" and [p.markdown for p in pages] == ["one\n\ntwo", "three"]


def test_apple_flips_the_vertical_axis_and_requests_faces(installed, monkeypatch, tmp_path):
    folder = installed("apple-vision")
    monkeypatch.syspath_prepend(str(folder))
    functions = runpy.run_path(str(folder / "main.py"))
    native = functions["native"]
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "is_file", lambda path: True)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess([], 0))

    def bridge(request):
        assert request["mode"] == "face"
        return {"frames": [[[0.1, 0.5, 0.2, 0.4, 0.9]]]}

    monkeypatch.setitem(native.__globals__, "_run", bridge)
    result = native("subject_detect", {"file": str(tmp_path / "sample.png"), "method": "face"})
    assert _clean_output(result)["focus"] == {"x": -0.6, "y": -0.4, "score": 0.9}
