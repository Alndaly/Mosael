"""ComfyUI 绑定:格式校验、对图校验、推出给桌面端的参数面(ADR 0116)。"""

from __future__ import annotations

import pytest

from cloud.generation.comfyui_bindings import BindingError, parse
from cloud.official_comfyui import SeedError, load_catalog

GRAPH = {
    "5": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
    "9": {"class_type": "EmptyLatentImage", "inputs": {"batch_size": 1}},
    "10": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": "9:16 (Portrait Widescreen)"}},
    "22": {"class_type": "LoadImage", "inputs": {"image": "none"}},
}


@pytest.mark.parametrize(
    "bindings",
    [
        {"n": "9.inputs.batch_size"},  # 没有 prompt
        {"prompt": "5.inputs.text", "reference_images": ["22.inputs.image"]},  # 旧的裸数组写法
        {"prompt": "5.inputs.text", "size": {"path": "9.inputs.batch_size"}},  # 不能带约束的键
        {"prompt": "5.inputs.text", "n": {"path": "9.inputs.batch_size", "max": 0}},
        {"prompt": "5.inputs.text", "duration_seconds": {"path": "9.inputs.batch_size", "min": 9, "max": 5}},
        {"prompt": "5.inputs.text", "aspect_ratio": {"path": "10.inputs.aspect_ratio", "choices": {}}},
        {"prompt": "5.inputs.text", "aspect_ratio": {"path": "10.inputs.aspect_ratio",
                                                      "choices": {"1:1": "1:1 (Square)"}, "default": "16:9"}},
        {"prompt": "5.inputs.text", "n": {"path": "9.inputs.batch_size", "max": 4, "min": 1}},
        {"prompt": "5.batch_size"},  # 路径不是 <节点>.inputs.<名>
    ],
)
def test_malformed_bindings_are_refused(bindings):
    with pytest.raises(BindingError):
        parse(bindings)


def test_a_path_the_graph_does_not_have_is_refused_before_anything_runs():
    parsed = parse({"prompt": "5.inputs.text", "n": {"path": "9.inputs.count", "max": 4}})
    with pytest.raises(BindingError, match="9.inputs.count"):
        parsed.check_graph(GRAPH)


def test_descriptor_declares_only_what_is_bound_with_outward_values():
    parsed = parse({
        "prompt": "5.inputs.text",
        "n": {"path": "9.inputs.batch_size", "max": 4},
        "aspect_ratio": {"path": "10.inputs.aspect_ratio",
                         "choices": {"1:1": "1:1 (Square)", "9:16": "9:16 (Portrait Widescreen)"}, "default": "9:16"},
        "seed": "9.inputs.batch_size",
    })
    parsed.check_graph(GRAPH)
    assert parsed.descriptor("image") == {
        "modes": ["text-to-image"],
        "parameter_keys": ["num_images", "aspect_ratio"],
        "max_num_images": 4,
        "aspect_ratios": ["1:1", "9:16"],
        "default_aspect_ratio": "9:16",
    }


def test_an_editing_workflow_that_needs_an_image_only_offers_image_to_image():
    parsed = parse({"prompt": "5.inputs.text", "reference_images": {"paths": ["22.inputs.image"], "required": True}})
    descriptor = parsed.descriptor("image")
    assert descriptor["modes"] == ["image-to-image"]
    assert descriptor["source_limits"] == {"reference_image": 1}
    assert descriptor["requires_source"] == [["reference_image"]]


def test_video_with_keyframes_and_a_duration_range():
    parsed = parse({
        "prompt": "5.inputs.text",
        "duration_seconds": {"path": "9.inputs.batch_size", "min": 5, "max": 15, "default": 5},
        "first_frame": "22.inputs.image",
        "last_frame": "22.inputs.image",
    })
    assert parsed.descriptor("video") == {
        "modes": ["text-to-video", "image-to-video"],
        "parameter_keys": ["duration_seconds", "first_frame", "last_frame"],
        "min_duration_seconds": 5,
        "max_duration_seconds": 15,
        "default_duration_seconds": 5,
        "source_limits": {"first_frame": 1, "last_frame": 1},
    }


@pytest.mark.parametrize("manifest", ["manifest.json", "manifest-5080.json"])
def test_every_official_workflow_states_honest_parameters(manifest):
    """官方工作流都用「比例 + 百万像素」定尺寸:尺寸不出现;比例是八档对外值;默认就是图里写死的那一档。"""
    catalog = load_catalog(manifest=manifest)
    for workflow in catalog.workflows.values():
        parsed = parse(workflow.bindings)
        kind = "audio" if "audio" in workflow.key else "video" if "video" in workflow.key else "image"
        descriptor = parsed.descriptor(kind)
        assert "size" not in descriptor["parameter_keys"]
        ratio = parsed.get("aspect_ratio")
        if ratio is not None:
            assert descriptor["aspect_ratios"] == ["1:1", "2:3", "3:2", "3:4", "4:3", "9:16", "16:9", "21:9"]
            node, _, name = ratio.paths[0].partition(".inputs.")
            assert ratio.choices[descriptor["default_aspect_ratio"]] == workflow.prompt[node]["inputs"][name]


def test_krea2_offers_ratio_and_optional_reference():
    krea = load_catalog().workflows["krea2-text-2-image"]
    descriptor = parse(krea.bindings).descriptor("image")
    assert descriptor["modes"] == ["text-to-image", "image-to-image"]
    assert descriptor["parameter_keys"] == ["num_images", "reference_image", "aspect_ratio"]
    assert descriptor["default_aspect_ratio"] == "9:16"


def test_manifest_refers_to_a_shared_choices_table_that_must_exist(tmp_path):
    (tmp_path / "graph.json").write_text(
        '{"5": {"class_type": "SaveImage", "inputs": {"text": ""}},'
        ' "10": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": "1:1 (Square)"}}}',
        encoding="utf-8",
    )
    (tmp_path / "manifest.json").write_text(
        '{"provider": {"note": "x"}, "workflows": {"w": {"file": "graph.json", "bindings": {'
        '"prompt": "5.inputs.text", "aspect_ratio": {"path": "10.inputs.aspect_ratio", "choices": "nope"}}}},'
        ' "models": [{"slug": "m", "label": "M", "kind": "image", "workflow": "w",'
        ' "capability": {"reservation": {"image": 1}}, "price": {"image": 1}}]}',
        encoding="utf-8",
    )
    with pytest.raises(SeedError, match="nope"):
        load_catalog(directory=tmp_path)


def test_manifest_cannot_promise_more_than_the_gateway_accepts(tmp_path):
    (tmp_path / "graph.json").write_text(
        '{"5": {"class_type": "SaveImage", "inputs": {"text": "", "batch_size": 1}}}', encoding="utf-8",
    )
    (tmp_path / "manifest.json").write_text(
        '{"provider": {"note": "x"}, "workflows": {"w": {"file": "graph.json", "bindings": {'
        '"prompt": "5.inputs.text", "n": {"path": "5.inputs.batch_size", "max": 99}}}},'
        ' "models": [{"slug": "m", "label": "M", "kind": "image", "workflow": "w",'
        ' "capability": {"reservation": {"image": 1}}, "price": {"image": 1}}]}',
        encoding="utf-8",
    )
    with pytest.raises(SeedError, match="网关上限"):
        load_catalog(directory=tmp_path)
