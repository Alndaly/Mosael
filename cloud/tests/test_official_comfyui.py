"""官方 ComfyUI 清单:能不能把音频 / 图片 / 视频工作流补成可售的模型与通道。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from cloud.config import CloudConfig
from cloud.db import Database
from cloud.models import CloudGatewayModel, CloudUpstreamChannel, CloudUpstreamProvider
from cloud.official_comfyui import CATALOG_DIR, MEDIA_OUTPUT_TYPES, load_catalog, seed
from cloud.schema import upgrade_database


def _config(tmp_path: Path) -> CloudConfig:
    return CloudConfig(data_dir=tmp_path, public_url="https://mosael.test", cookie_secure=False)


def test_catalog_covers_audio_image_and_video():
    catalog = load_catalog()
    assert {one.kind for one in catalog.models} == {"audio", "image", "video"}
    assert all(one.workflow.key in catalog.workflows for one in catalog.models)
    #: Krea2 是已有模型的替换图:只改供应商映射,不再建第二个模型 ID。
    assert "krea2-text-2-image" in catalog.workflows
    assert all(one.workflow.key != "krea2-text-2-image" for one in catalog.models)
    for workflow in catalog.workflows.values():
        assert workflow.prompt
        assert workflow.bindings["prompt"]
        outputs = [
            node for node in workflow.prompt.values()
            if node["class_type"] in MEDIA_OUTPUT_TYPES
        ]
        assert len(outputs) == 1, f"{workflow.key} 只能有一个输出节点,用户那边才只收到一个文件"


def test_5080_profile_is_self_contained():
    catalog = load_catalog(manifest="manifest-5080.json")
    assert {one.slug for one in catalog.models} == {
        "qwen-image-2-1-turbo", "krea2-turbo", "audio-minimax-music3"
    }
    assert {one.workflow.key for one in catalog.models} == {
        "qwen-image-2.1-turbo", "krea2-turbo", "audio-minimax-music3-5080"
    }
    for workflow in catalog.workflows.values():
        outputs = [
            node for node in workflow.prompt.values()
            if node["class_type"] in MEDIA_OUTPUT_TYPES
        ]
        assert len(outputs) == 1, f"{workflow.key} 只能有一个输出节点"


def test_5080_seed_creates_its_own_provider_and_channels(tmp_path):
    config = _config(tmp_path)
    upgrade_database(config.resolved_database_url)
    database = Database(config.resolved_database_url)
    try:
        with database.session() as db:
            report = seed(
                db,
                config,
                name="ComfyUI 5080",
                base_url="http://100.95.218.71:8188",
                manifest="manifest-5080.json",
            )
            db.commit()
        assert report.provider_created
        assert (report.models_created, report.prices_added, report.channels_added) == (3, 3, 3)
        with database.session() as db:
            provider = db.scalar(select(CloudUpstreamProvider))
            assert provider.name == "ComfyUI 5080"
            assert provider.base_url == "http://100.95.218.71:8188"
            assert set(provider.config["workflows"]) == {
                "qwen-image-2.1-turbo", "krea2-turbo", "audio-minimax-music3-5080"
            }
            assert len(db.scalars(select(CloudGatewayModel)).all()) == 3
            assert len(db.scalars(select(CloudUpstreamChannel)).all()) == 3
    finally:
        database.dispose()


def test_seed_is_idempotent_and_publishes_channels(tmp_path):
    config = _config(tmp_path)
    upgrade_database(config.resolved_database_url)
    database = Database(config.resolved_database_url)
    try:
        with database.session() as db:
            first = seed(db, config, base_url="http://comfy.test:8188")
            db.commit()
        assert first.provider_created
        assert (first.models_created, first.prices_added, first.channels_added) == (8, 8, 8)

        with database.session() as db:
            second = seed(db, config, base_url="http://comfy.test:8188")
            db.commit()
        assert not second.provider_created
        assert (second.models_created, second.models_updated) == (0, 8)
        assert (second.prices_added, second.channels_added) == (0, 0)

        with database.session() as db:
            provider = db.scalar(select(CloudUpstreamProvider))
            assert provider is not None
            assert provider.adapter == "comfyui"
            assert provider.base_url == "http://comfy.test:8188"
            assert set(provider.config["workflows"]) == set(load_catalog().workflows)
            assert provider.config["workflows"]["audio-minimax-music3"]["seconds"] == 120

            models = db.scalars(select(CloudGatewayModel)).all()
            channels = db.scalars(select(CloudUpstreamChannel)).all()
            assert len(models) == 8
            assert len(channels) == 8
            assert {one.label.split(" · ")[0] for one in models} == {
                "MiniMax Music 3", "FLUX.3 Klein", "MiniMax H3",
                "Z-Image Turbo", "MOSS-Image", "Qwen Image 2.1",
            }
            assert all(one.interaction == "job" for one in models)
    finally:
        database.dispose()


def test_seed_merges_into_an_existing_comfyui_provider_instead_of_creating_another(tmp_path):
    config = _config(tmp_path)
    upgrade_database(config.resolved_database_url)
    database = Database(config.resolved_database_url)
    try:
        with database.session() as db:
            #: 生产上先有别的映射(比如早先手工加的 krea2);种子不能把它删掉。
            provider = CloudUpstreamProvider(
                name="ComfyUI",
                adapter="comfyui",
                base_url="http://comfy.test:8188",
                api_key_encrypted="",
                config={"workflows": {"krea2-text-2-image": {"prompt": {"1": {}}, "bindings": {"prompt": "1.0"}}}},
            )
            db.add(provider)
            db.commit()

            report = seed(db, config)
            db.commit()
            assert not report.provider_created
            assert "krea2-text-2-image" in provider.config["workflows"]
            assert "audio-minimax-music3" in provider.config["workflows"]
            assert len(db.scalars(select(CloudUpstreamProvider)).all()) == 1
    finally:
        database.dispose()


def test_manifest_lives_in_the_package():
    """Docker 只拷 `cloud/src`,清单必须和模块在同一个包里,不能指向仓库外。"""
    assert (CATALOG_DIR / "manifest.json").is_file()
    assert all((CATALOG_DIR / path.name).is_file() for path in CATALOG_DIR.glob("*.json"))
