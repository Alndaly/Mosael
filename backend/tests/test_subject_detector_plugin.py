"""检测器插件能力与受控模型下载。"""

from __future__ import annotations

from types import SimpleNamespace
from uuid import uuid4

from PIL import Image

from app.core.config import settings
from app.core.db import SessionLocal
from app.db.models import PluginInstance, PluginPackage, User
from app.domain import capabilities
from app.domain.analysis import detector_models, detectors, subjects as analysis_subjects
from tests.util import fresh_client, insert_asset

MANIFEST = {
    "id": "dev.test.detector",
    "manifest_version": 1,
    "name": "检测器",
    "version": "1",
    "provides": ["subject_detect", "model_library"],
    "runtime": {"kind": "process", "entry": "main.py"},
    "tools": {"declare": [{
        "name": "detect",
        "provides": ["subject_detect", "model_library"],
        "input_schema": {
            "type": "object",
            "properties": {"file": {"type": "string", "format": "asset", "x-media": ["image", "video"]}},
        },
    }]},
}


def _instance(owner: str) -> str:
    with SessionLocal() as db:
        if db.get(PluginPackage, MANIFEST["id"]) is None:
            db.add(PluginPackage(id=MANIFEST["id"], name="检测器", version="1", manifest=MANIFEST))
            db.flush()
        instance = PluginInstance(owner_user_id=owner, package_id=MANIFEST["id"], name="SAM 检测器", enabled=True, config={})
        db.add(instance)
        db.commit()
        return instance.id


def test_plugin_detector_is_listed_and_called_with_normalized_coordinates(monkeypatch, tmp_path) -> None:
    client = fresh_client()
    owner = client.get("/api/auth/me").json()["id"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    instance_id = _instance(owner)
    source = settings.media_dir / "test-feedback" / f"{uuid4().hex[:8]}.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), (40, 40, 40)).save(source)
    asset_id = insert_asset(
        workspace, kind="image", name="图",
        file_key=source.relative_to(settings.data_dir).as_posix(),
    )

    listed = client.post("/api/agent/tools/list_subject_detectors", json={"arguments": {}}).json()["result"]["detectors"]
    assert any(one["id"] == "builtin:local" for one in listed)
    plugin = next(one for one in listed if one["id"] == instance_id)
    assert plugin["model_library"] is True

    captured = {}

    def fake_invoke(_db, instance, capability, arguments, *, files, collect, hooks, record):
        captured.update(instance=instance, capability=capability, arguments=arguments, files=files)
        collect({
            "frames": [{"seconds": 0.0, "subjects": [{"cx": 0.25, "cy": -0.5, "width": 0.2, "height": 0.3, "score": 0.9}]}],
            "focus": {"x": 0.25, "y": -0.5, "score": 0.9},
            "duration_seconds": 1.0,
        }, tmp_path)
        return {}

    monkeypatch.setattr(detectors.plugins_tools, "invoke_host", fake_invoke)
    with SessionLocal() as db:
        user = db.get(User, owner)
        result = analysis_subjects.locate_subjects(db, user, asset_id, provider=instance_id)
    assert captured["capability"] == "subject_detect"
    assert captured["files"]["file"] == source
    assert result["provider"] == instance_id
    assert result["focus"]["x"] == 0.25 and result["focus"]["y"] == -0.5
    assert result["frames"][0]["subjects"][0]["method"] == "plugin"


def test_detector_model_download_goes_through_confirmation(monkeypatch) -> None:
    client = fresh_client()
    owner = client.get("/api/auth/me").json()["id"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    instance_id = _instance(owner)
    monkeypatch.setattr(
        detector_models.model_library, "resolve",
        lambda db, instance, url: {"filename": "sam.onnx", "size": 1234, "source": "huggingface", "exists": False},
    )
    monkeypatch.setattr(
        detector_models.model_library, "start_download",
        lambda db, user, instance, **kwargs: SimpleNamespace(id="job-1", kind="model_download"),
    )
    response = client.post("/api/agent/tools/download_subject_detector_model", json={"arguments": {
        "provider_id": instance_id, "url": "https://example.test/sam.onnx", "folder": "detectors",
        "filename": "sam.onnx", "workspace_id": workspace,
    }})
    card = response.json()["result"]
    assert card["status"] == "pending", response.text
    confirmation = client.get(f"/api/confirmations/{card['confirmation_id']}").json()
    assert confirmation["permission"] == "external"
    approved = client.post(f"/api/confirmations/{card['confirmation_id']}/approve").json()
    assert approved["status"] == "executed"
    assert approved["result"]["job_id"] == "job-1"
    assert approved["result"]["provider_id"] == instance_id


def test_explicit_local_never_passes_the_asset_to_the_default_plugin(monkeypatch, tmp_path) -> None:
    client = fresh_client()
    owner = client.get("/api/auth/me").json()["id"]
    workspace = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    instance = _instance(owner)
    source = settings.media_dir / f"{uuid4().hex}.png"
    source.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), (120, 80, 40)).save(source)
    asset = insert_asset(workspace, kind="image", name="图", file_key=source.relative_to(settings.data_dir).as_posix())
    received = []

    def plugin(_db, provider, capability, arguments, *, files, collect, **kwargs):
        received.append((provider, files["file"]))
        collect({"frames": [{"seconds": 0.0, "subjects": []}], "focus": {"x": 0, "y": 0}}, tmp_path)

    monkeypatch.setattr(detectors.plugins_tools, "invoke_host", plugin)
    with SessionLocal() as db:
        capabilities.set_default(db, owner, detectors.CAPABILITY, instance)
        db.commit()
    for selected in ("builtin:local", "local", "  local  ", ""):
        result = client.post("/api/agent/tools/locate_subjects", json={"arguments": {
            "asset_id": asset, "provider": selected, "method": "saliency",
        }})
        assert result.status_code == 200, result.text
        assert result.json()["result"]["provider"] == ("builtin:local" if selected else instance)
    assert received == [(instance, source)]
