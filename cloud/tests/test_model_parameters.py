"""网关模型的参数面:由通道背后的适配器说,目录下发,收任务时在预占之前核对(ADR 0116)。"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from cloud.config import CloudConfig
from cloud.domain import catalog, credits
from cloud.domain.channel_keys import new_channel_key
from cloud.errors import CloudError
from cloud.generation import parameters
from cloud.models import CloudGatewayCall, CloudModelPriceComponent, CloudUser, now
from conftest import RecordingSender, api, signed_in

GRAPH = {
    "5": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
    "9": {"class_type": "EmptyLatentImage", "inputs": {"batch_size": 1}},
    "10": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": "9:16 (Portrait Widescreen)", "megapixels": 1}},
    "11": {"class_type": "SaveImage", "inputs": {}},
}
BINDINGS = {
    "prompt": "5.inputs.text",
    "n": {"path": "9.inputs.batch_size", "max": 4},
    "aspect_ratio": {"path": "10.inputs.aspect_ratio",
                     "choices": {"9:16": "9:16 (Portrait Widescreen)", "16:9": "16:9 (Widescreen)"}, "default": "9:16"},
    "megapixels": {"path": "10.inputs.megapixels",
                   "choices": {"0.5": 0.5, "1": 1, "2": 2}, "default": "1"},
}


def _route(adapter: str, upstream: str, bindings: dict | None = None) -> SimpleNamespace:
    workflows = {upstream: {"prompt": GRAPH, "bindings": bindings or BINDINGS}}
    return SimpleNamespace(
        provider=SimpleNamespace(adapter=adapter, config={"workflows": workflows}),
        channel=SimpleNamespace(upstream_model=upstream),
    )


@pytest.fixture(autouse=True)
def _registered_comfyui():
    from cloud.generation import adapters
    from cloud.generation.comfyui import ADAPTER

    adapters.register(ADAPTER)


def test_a_model_has_parameters_only_when_every_route_agrees():
    one = _route("comfyui", "krea")
    assert parameters.of_model("image", [one])["aspect_ratios"] == ["9:16", "16:9"]
    assert parameters.of_model("image", [one, _route("comfyui", "krea-copy")]) is not None
    narrower = {**BINDINGS, "n": {"path": "9.inputs.batch_size", "max": 2}}
    assert parameters.of_model("image", [one, _route("comfyui", "other", narrower)]) is None
    assert parameters.of_model("image", [one, _route("openai_images", "gpt-image-2")]) is None
    assert parameters.of_model("image", [one, _route("unregistered", "x")]) is None
    assert parameters.of_model("image", []) is None


DESCRIPTOR = {
    "modes": ["text-to-image", "image-to-image"],
    "parameter_keys": ["num_images", "aspect_ratio", "reference_image"],
    "max_num_images": 4,
    "aspect_ratios": ["9:16", "16:9"],
    "source_limits": {"reference_image": 1},
}


@pytest.mark.parametrize("data", [
    {"prompt": "a cat"},
    {"prompt": "a cat", "n": 4, "aspect_ratio": "16:9"},
    {"prompt": "a cat", "reference_images": ["https://a.example/1.png"]},
])
def test_inputs_within_the_parameters_pass(data):
    parameters.check_input(DESCRIPTOR, data)


@pytest.mark.parametrize(("data", "code", "field"), [
    ({"prompt": "a cat", "size": "1024x1024"}, "parameter_not_supported", "size"),
    ({"prompt": "a cat", "aspect_ratio": "4:3"}, "parameter_value_invalid", "aspect_ratio"),
    ({"prompt": "a cat", "n": 5}, "parameter_value_invalid", "n"),
    ({"prompt": "a cat", "reference_images": ["https://a/1.png", "https://a/2.png"]},
     "parameter_value_invalid", "reference_images"),
])
def test_inputs_outside_the_parameters_are_refused_with_the_field(data, code, field):
    with pytest.raises(CloudError) as raised:
        parameters.check_input(DESCRIPTOR, data)
    assert raised.value.status_code == 400
    assert raised.value.code == code
    assert raised.value.details == {"field": field}


def test_a_single_image_count_is_always_accepted_and_required_sources_are_enforced():
    editing = {"modes": ["image-to-image"], "parameter_keys": ["reference_image"],
               "source_limits": {"reference_image": 1}, "requires_source": [["reference_image"]]}
    parameters.check_input(editing, {"prompt": "fix", "n": 1, "reference_images": ["https://a/1.png"]})
    with pytest.raises(CloudError):
        parameters.check_input(editing, {"prompt": "fix", "n": 1})


def _app(tmp_path):
    from cloud.app import create_app

    app = create_app(
        CloudConfig(data_dir=tmp_path, public_url="https://mosael.test", cookie_secure=False,
                    channel_key=new_channel_key(), worker_enabled=True),
        code_sender=RecordingSender(),
    )
    with app.state.db.session() as db:
        #: 「krea2 image」这类管理后台手建的老模型:没在清单里,只是通道指向一张官方工作流。
        model = catalog.upsert_model(
            db, model_id="krea2-image", label="Krea2 文生图", interaction="job",
            capability={"kind": "image", "reservation": {"image": 1}},
        )
        price = catalog.set_price(db, model_id=model.id, input_per_1k=0, output_per_1k=0,
                                  effective_from=now() - timedelta(days=1))
        db.add(CloudModelPriceComponent(price_id=price.id, unit="image", credits_per_unit=2))
        provider = catalog.add_provider(db, app.state.config, name="ComfyUI", base_url="https://comfy.example",
                                        api_key="", adapter="comfyui",
                                        adapter_config={"workflows": {"krea2-text-2-image": {"prompt": GRAPH,
                                                                                            "bindings": BINDINGS}}})
        catalog.add_channel(db, model_id=model.id, provider_id=provider.id,
                            upstream_model="krea2-text-2-image", priority=0)
        db.commit()
    client = TestClient(app)
    signed_in(client)
    secret = client.post(api("/device-tokens"), json={"name": "Mac"}).json()["secret"]
    client.cookies.clear()
    client.headers["Authorization"] = f"Bearer {secret}"
    with app.state.db.session() as db:
        credits.gift(db, db.scalar(select(CloudUser)), amount=100, days=30, note="test", at=now())
        db.commit()
    return app, client


def test_the_catalog_carries_what_the_workflow_accepts(tmp_path):
    _, client = _app(tmp_path)
    listed = client.get(api("/gateway/v1/models"))
    assert listed.status_code == 200, listed.text
    row = next(one for one in listed.json()["data"] if one["id"] == "krea2-image")
    assert row["parameters"] == {
        "modes": ["text-to-image"],
        "prompt": "required",
        "parameter_keys": ["num_images", "aspect_ratio", "megapixels"],
        "max_num_images": 4,
        "aspect_ratios": ["9:16", "16:9"],
        "default_aspect_ratio": "9:16",
        "parameter_schema": {
            "megapixels": {"type": "number", "enum": [0.5, 1, 2], "default": 1},
        },
    }
    assert row["capability"] == {"kind": "image", "reservation": {"image": 1}}


def test_an_unaccepted_parameter_is_refused_before_any_credit_is_reserved(tmp_path):
    app, client = _app(tmp_path)
    refused = client.post(api("/gateway/v1/jobs"), json={
        "model": "krea2-image", "input": {"prompt": "a cat", "size": "1024x1024"}, "idempotency_key": "k1",
    })
    assert refused.status_code == 400
    assert refused.json()["error"] == "parameter_not_supported"
    with app.state.db.session() as db:
        assert db.scalars(select(CloudGatewayCall)).all() == []

    accepted = client.post(api("/gateway/v1/jobs"), json={
        "model": "krea2-image", "input": {"prompt": "a cat", "n": 1, "aspect_ratio": "16:9", "megapixels": 2}, "idempotency_key": "k2",
    })
    assert accepted.status_code == 201, accepted.text


def test_resolution_selector_megapixels_is_a_first_class_parameter():
    from cloud.generation.comfyui_bindings import parse

    bindings = parse({
        "prompt": "5.inputs.text",
        "aspect_ratio": {"path": "10.inputs.aspect_ratio",
                         "choices": {"9:16": "9:16 (Portrait Widescreen)", "16:9": "16:9 (Widescreen)"}},
        "megapixels": {"path": "10.inputs.megapixels",
                       "choices": {"0.5": 0.5, "1": 1, "2": 2}, "default": "1"},
    })
    descriptor = bindings.descriptor("image")
    assert descriptor["parameter_keys"] == ["aspect_ratio", "megapixels"]
    assert descriptor["parameter_schema"]["megapixels"] == {
        "type": "number", "enum": [0.5, 1, 2], "default": 1,
    }
    parameters.check_input(descriptor, {"prompt": "a cat", "megapixels": 2})
    with pytest.raises(CloudError):
        parameters.check_input(descriptor, {"prompt": "a cat", "megapixels": 4})


def test_no_prompt_workflow_says_none_and_accepts_one_source():
    from cloud.generation.comfyui_bindings import parse
    from cloud.generation.validation import normalize_job_input

    bindings = parse({
        "reference_images": {"paths": ["1.inputs.image"], "required": True},
    })
    descriptor = bindings.descriptor("image")
    assert descriptor["prompt"] == "none"
    assert descriptor["modes"] == ["image-to-image"]
    assert descriptor["source_limits"] == {"reference_image": 1}
    assert descriptor["requires_source"] == [["reference_image"]]
    data = normalize_job_input({"reference_images": ["https://example.com/source.png"]})
    parameters.check_input(descriptor, data)


def test_mask_and_multi_reference_are_declared_but_seed_stays_internal():
    from cloud.generation.comfyui_bindings import parse
    from cloud.generation.validation import normalize_job_input

    bindings = parse({
        "prompt": {"path": "5.inputs.text", "required": True},
        "reference_images": {"paths": ["20.inputs.image", "21.inputs.image"], "required": True},
        "mask": {"path": "22.inputs.image", "required": True},
        "seed": {"paths": ["7.inputs.seed", "8.inputs.seed"], "min": 0, "max": 2147483647},
    })
    descriptor = bindings.descriptor("image")
    assert descriptor["prompt"] == "required"
    assert descriptor["modes"] == ["image-to-image"]
    assert descriptor["source_limits"] == {"reference_image": 2, "mask": 1}
    assert descriptor["requires_source"] == [["reference_image"], ["mask"]]
    assert "seed" not in descriptor["parameter_keys"]
    assert "seed" not in descriptor.get("parameter_schema", {})
    data = normalize_job_input({
        "prompt": "change the selected area",
        "reference_images": ["https://example.com/a.png", "https://example.com/b.png"],
        "mask": "https://example.com/mask.png",
    })
    parameters.check_input(descriptor, data)


def test_prompt_mode_is_enforced_by_the_parameter_surface():
    from cloud.generation.comfyui_bindings import parse
    from cloud.generation.validation import normalize_job_input

    required = parse({"prompt": "5.inputs.text", "reference_images": {"paths": ["1.inputs.image"], "required": True}})
    with pytest.raises(CloudError, match="prompt"):
        parameters.check_input(required.descriptor("image"), normalize_job_input({"reference_images": ["https://a/1.png"]}))

    none = parse({"reference_images": {"paths": ["1.inputs.image"], "required": True}})
    with pytest.raises(CloudError, match="prompt"):
        parameters.check_input(none.descriptor("image"), {"prompt": "not accepted"})


def test_reference_videos_are_declared_and_validated_as_video_sources():
    from cloud.generation.comfyui_bindings import parse
    from cloud.generation.validation import normalize_job_input

    bindings = parse({
        "prompt": "5.inputs.text",
        "reference_videos": {"paths": ["20.inputs.file", "21.inputs.file"], "required": True},
    })
    descriptor = bindings.descriptor("video")
    assert descriptor["modes"] == ["reference-to-video"]
    assert descriptor["source_limits"] == {"reference_video": 2}
    assert descriptor["requires_source"] == [["reference_video"]]
    data = normalize_job_input({
        "prompt": "same person, new scene",
        "reference_videos": ["https://example.com/a.mp4", "https://example.com/b.mp4"],
    })
    parameters.check_input(descriptor, data)


def test_reference_audios_are_declared_and_validated_as_audio_sources():
    from cloud.generation.comfyui_bindings import parse
    from cloud.generation.validation import normalize_job_input

    bindings = parse({
        "prompt": "5.inputs.text",
        "reference_audios": {"paths": ["41.inputs.audio", "42.inputs.audio", "43.inputs.audio"]},
    })
    descriptor = bindings.descriptor("video")
    assert descriptor["modes"] == ["reference-to-video"]
    assert descriptor["source_limits"] == {"reference_audio": 3}
    data = normalize_job_input({
        "prompt": "speak in this voice",
        "reference_audios": ["https://example.com/voice.wav", "https://example.com/style.mp3"],
    })
    parameters.check_input(descriptor, data)
