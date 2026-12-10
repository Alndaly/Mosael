"""ComfyUI 绑定:格式校验、对图校验、推出给桌面端的参数面(ADR 0116)。"""

from __future__ import annotations

import pytest

from cloud.generation.adapters import AdapterConfigError
from cloud.generation.comfyui import ADAPTER, check_workflow, preview_workflow
from cloud.generation.comfyui_bindings import BindingError, parse

GRAPH = {
    "5": {"class_type": "CLIPTextEncode", "inputs": {"text": ""}},
    "9": {"class_type": "EmptyLatentImage", "inputs": {"batch_size": 1}},
    "10": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": "9:16 (Portrait Widescreen)"}},
    "22": {"class_type": "LoadImage", "inputs": {"image": "none"}},
}


@pytest.mark.parametrize(
    "bindings",
    [
        {"prompt": "5.inputs.text", "seed": {"paths": []}},  # seed 不能没有路径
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
        "prompt": "required",
        "parameter_keys": ["num_images", "aspect_ratio"],
        "max_num_images": 4,
        "aspect_ratios": ["1:1", "9:16"],
        "default_aspect_ratio": "9:16",
    }


def test_a_singular_reference_image_binding_is_normalized_to_an_optional_source():
    parsed = parse({"prompt": "5.inputs.text", "reference_image": "22.inputs.image"})
    descriptor = parsed.descriptor("image")
    assert descriptor["modes"] == ["text-to-image", "image-to-image"]
    assert descriptor["source_limits"] == {"reference_image": 1}
    assert "requires_source" not in descriptor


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
        "prompt": "required",
        "parameter_keys": ["duration_seconds", "first_frame", "last_frame"],
        "min_duration_seconds": 5,
        "max_duration_seconds": 15,
        "default_duration_seconds": 5,
        "source_limits": {"first_frame": 1, "last_frame": 1},
    }


def _workflow(**bindings: object) -> dict:
    return {
        "prompt": {**GRAPH, "11": {"class_type": "SaveImage", "inputs": {"images": ["8", 0]}}},
        "bindings": {"prompt": "5.inputs.text", **bindings},
    }


def test_a_workable_workflow_passes_the_save_check():
    check_workflow("krea", _workflow(n={"path": "9.inputs.batch_size", "max": 4}))
    ADAPTER.check_config({"workflows": {"krea": _workflow()}})


@pytest.mark.parametrize(("workflow", "reason"), [
    ({"prompt": {}, "bindings": {"prompt": "5.inputs.text"}}, "API 图"),
    ({"prompt": GRAPH, "bindings": {"prompt": "5.inputs.text"}}, "现在有 0 个"),
    ({"prompt": {**GRAPH, "11": {"class_type": "SaveImage", "inputs": {}},
                 "12": {"class_type": "PreviewImage", "inputs": {}}}, "bindings": {"prompt": "5.inputs.text"}},
     "11:SaveImage、12:PreviewImage"),
    (_workflow(n="9.inputs.batch_size"), "必须声明 max"),
    (_workflow(n={"path": "9.inputs.batch_size", "max": 99}), "网关上限 8"),
    (_workflow(aspect_ratio={"path": "10.inputs.ratio", "choices": {"1:1": "1:1 (Square)"}}), "10.inputs.ratio"),
    ({**_workflow(), "seconds": 0}, "seconds"),
])
def test_a_broken_workflow_is_refused_with_its_name_and_reason(workflow, reason):
    with pytest.raises(AdapterConfigError) as raised:
        check_workflow("krea", workflow)
    assert "「krea」" in str(raised.value)
    assert reason in str(raised.value)


def test_a_provider_needs_at_least_one_workflow():
    with pytest.raises(AdapterConfigError):
        ADAPTER.check_config({})


def test_preview_says_what_the_workflow_makes_and_what_the_desktop_will_see():
    preview = preview_workflow("krea", _workflow(
        n={"path": "9.inputs.batch_size", "max": 4},
        aspect_ratio={"path": "10.inputs.aspect_ratio", "choices": {"1:1": "1:1 (Square)"}, "default": "1:1"},
    ))
    assert preview["kind"] == "image" and preview["output"] == "SaveImage" and preview["node_count"] == 5
    assert preview["parameters"]["aspect_ratios"] == ["1:1"]


def test_preview_infers_video_and_audio_from_the_output_node():
    video = {"prompt": {**GRAPH, "20": {"class_type": "VHS_VideoCombine", "inputs": {}}},
             "bindings": {"prompt": "5.inputs.text", "first_frame": "22.inputs.image"}}
    audio = {"prompt": {**GRAPH, "20": {"class_type": "SaveAudioMP3", "inputs": {}}}, "bindings": {"prompt": "5.inputs.text"}}
    assert preview_workflow("v", video)["parameters"]["modes"] == ["text-to-video", "image-to-video"]
    assert preview_workflow("a", audio)["parameters"]["modes"] == ["text-to-audio"]


def test_a_ui_format_export_gets_told_to_use_the_api_export():
    with pytest.raises(AdapterConfigError, match="导出 \\(API\\)"):
        check_workflow("w", {"prompt": {"nodes": [], "links": []}, "bindings": {"prompt": "5.inputs.text"}})


def test_video_with_reference_videos_is_reference_to_video():
    parsed = parse({
        "prompt": "5.inputs.text",
        "reference_videos": {"paths": ["22.inputs.file", "23.inputs.file"], "required": True},
    })
    descriptor = parsed.descriptor("video")
    assert descriptor["modes"] == ["reference-to-video"]
    assert descriptor["source_limits"] == {"reference_video": 2}
    assert descriptor["requires_source"] == [["reference_video"]]


def test_video_with_reference_images_is_reference_to_video():
    parsed = parse({
        "prompt": "5.inputs.text",
        "reference_images": {"paths": ["22.inputs.image", "23.inputs.image"], "required": True},
        "duration_seconds": {"path": "9.inputs.batch_size", "min": 5, "max": 15, "default": 5},
    })
    descriptor = parsed.descriptor("video")
    assert descriptor["modes"] == ["reference-to-video"]
    assert descriptor["source_limits"] == {"reference_image": 2}
    assert descriptor["requires_source"] == [["reference_image"]]
    assert "seed" not in descriptor["parameter_keys"]


def test_video_with_reference_audios_is_reference_to_video():
    parsed = parse({
        "prompt": "5.inputs.text",
        "reference_audios": {"paths": ["41.inputs.audio", "42.inputs.audio"], "required": True},
    })
    descriptor = parsed.descriptor("video")
    assert descriptor["modes"] == ["reference-to-video"]
    assert descriptor["source_limits"] == {"reference_audio": 2}
    assert descriptor["requires_source"] == [["reference_audio"]]
