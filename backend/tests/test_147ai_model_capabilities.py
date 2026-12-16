from __future__ import annotations

from app.ai.providers.adapters.openai.image import build_submit_payload
from app.ai.providers.contracts.generation import GenerationRequest
from app.domain.generation_catalog import (
    CAPABILITY_PROFILES,
    capabilities_are_known,
    capabilities_for,
    profile_id_for,
)
from app.domain.providers import models as provider_models


def test_147ai_gpt_image_26_client_aliases_get_the_relay_profile() -> None:
    for model in ("gpt-image-2.6-flare-client", "gpt-image-2.6-sunburst-client"):
        caps = capabilities_for("openai-compatible", model, "image")
        assert caps == CAPABILITY_PROFILES["147ai-image-26"]
        assert capabilities_are_known("openai-compatible", model, "image") is True
        assert profile_id_for("openai-compatible", model, "image") == "147ai-image-26"
        assert "xhigh" in caps["parameter_choices"]["quality"]
        assert caps["default_size"] == "auto"
        assert caps["max_num_images"] == 1


def test_147ai_nano_banana_3_is_an_image_model_with_settings() -> None:
    assert provider_models.evidenced_capabilities("openai-compatible", "gemini-nano-banana-3") == ["image"]
    caps = capabilities_for("openai-compatible", "gemini-nano-banana-3", "image")
    assert capabilities_are_known("openai-compatible", "gemini-nano-banana-3", "image") is True
    assert caps["resolutions"] == ["1K", "2K", "4K", "8K"]
    assert "aspect_ratio" in caps["parameter_keys"]
    assert caps["source_limits"]["reference_image"] == 1


def test_openai_compatible_image_adapter_forwards_nano_banana_fields() -> None:
    request = GenerationRequest(
        kind="image",
        model="gemini-nano-banana-3",
        prompt="x",
        parameters={"resolution": "2K", "aspect_ratio": "16:9", "background": "transparent"},
    )
    payload = build_submit_payload(request)
    assert payload["image_size"] == "2K"
    assert payload["aspect_ratio"] == "16:9"
    assert payload["background"] == "transparent"
