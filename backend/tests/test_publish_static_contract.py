"""发布平台静态契约对账:声明、实现、封面与选项不漂移。"""
from __future__ import annotations

from app.domain.publish import (
    CONTENT_KINDS,
    IMPLEMENTED_KINDS,
    PLATFORM_ACTIONS,
    PUBLISH_ACTIONS,
    PUBLISH_PLATFORMS,
    content_limits,
    normalize_options,
    option_specs,
)


def test_every_platform_declares_valid_content_and_cover_contract() -> None:
    for platform, meta in PUBLISH_PLATFORMS.items():
        declared = tuple(meta.get("kinds") or ())
        assert declared, f"{platform}: 没声明内容类型"
        assert set(declared) <= set(CONTENT_KINDS), f"{platform}: 声明了未知内容类型 {declared}"
        implemented = IMPLEMENTED_KINDS.get(platform, ("video",))
        assert set(implemented) <= set(declared), f"{platform}: 实现的类型 {implemented} 不在声明 {declared} 内"
        for kind in declared:
            limits = content_limits(platform, kind)
            assert limits.get("cover", "optional") in {"required", "optional", "none"}, f"{platform}/{kind}: cover 声明非法"
            assert limits.get("title_max") is None or isinstance(limits.get("title_max"), int)


def test_every_platform_option_spec_is_self_consistent_and_has_defaults() -> None:
    for platform in PUBLISH_PLATFORMS:
        specs = option_specs(platform)
        keys = [spec["key"] for spec in specs]
        assert len(keys) == len(set(keys)), f"{platform}: 选项 key 重复 {keys}"
        normalized = normalize_options(platform, {})
        assert set(normalized) <= set(keys), f"{platform}: 默认选项出现未知键"
        for spec in specs:
            assert spec["label"].startswith("publishOpt_"), f"{platform}/{spec['key']}: 缺少本地化 label key"
            assert spec["description"].startswith("publishOptDesc_"), f"{platform}/{spec['key']}: 缺少说明 key"
            if spec["type"] == "enum":
                values = [choice["value"] for choice in spec["choices"]]
                assert values and len(values) == len(set(values)), f"{platform}/{spec['key']}: choices 为空或重复"
                assert spec["default"] in values, f"{platform}/{spec['key']}: default 不在 choices 内"
            elif spec["type"] == "text":
                assert isinstance(spec["default"], str), f"{platform}/{spec['key']}: 文本默认值必须是字符串"
                assert isinstance(spec.get("max_length"), int) and spec["max_length"] > 0
                assert len(normalized[spec["key"]]) <= spec["max_length"]
            else:
                assert isinstance(spec["default"], bool)
        if platform in PLATFORM_ACTIONS:
            actions = tuple(PLATFORM_ACTIONS[platform])
            assert set(actions) <= set(PUBLISH_ACTIONS), f"{platform}: 动作不在全局动作表内"
            action_spec = next(spec for spec in specs if spec["key"] == "action")
            assert [choice["value"] for choice in action_spec["choices"]] == list(actions)
            assert normalized["action"] == actions[0]
