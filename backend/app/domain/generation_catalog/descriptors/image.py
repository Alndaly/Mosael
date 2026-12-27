"""图像生成的能力描述符(OpenAI 兼容、通义千问、Seedream、Evolink 图像)。

调用方直接从这个模块取(一个名字只有一个来源);这里只放数据,函数在 domain/generation_catalog。
"""

from __future__ import annotations

from app.ai.gemini_models import IMAGE_MODELS, IMAGE_RATIOS


#: OpenAI 兼容的图像接口(gpt-image-2 等)。真机核过(2026-08-27,经 147ai):
#: **约束是「宽高都能被 16 整除」+ 一个像素数下限**,不是三个固定档 —— 接口原话
#: `Width and height must both be divisible by 16.` 与
#: `Requested resolution is below the current minimum pixel budget.`
#:
#: 二分出的下限落在 589824(768x768,被拒)和 802816(896x896,通过)之间。
#: 1280x720(921600)和 1920x1088 都实测通过,而它们此前一个都不在表里 ——
#: **1280x720 是最常用的横屏尺寸**。
OPENAI_IMAGE_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 8000,
    "parameter_keys": [
        "size", "num_images", "reference_image",
        "quality", "background", "output_format", "moderation",
    ],
    "parameter_choices": {
        "quality": ["auto", "low", "medium", "high"],
        "background": ["auto", "transparent", "opaque"],
        "output_format": ["png", "webp", "jpeg"],
        "moderation": ["auto", "low"],
    },
    "default_quality": "auto",
    "default_background": "auto",
    "default_output_format": "png",
    "default_moderation": "auto",
    # **这一条没探出来**:走的是 147ai 这类转售网关,它对张数一律放行,官方端点又没有密钥可打。
    # 16 来自 OpenAI 文档(`/images/edits` 的 `image[]` 上限),适配器此前也是硬编码的 16 —— 
    # 只是把那个数字从代码里挪进描述符,别把它当成和上面几家同等确信的东西。
    "source_limits": {"reference_image": 16},
    "sizes": ["1024x1024", "1536x1024", "1024x1536", "1280x720", "720x1280", "1920x1088"],
    "default_size": "1024x1024",
    "size_multiple_of": 16,
    "max_num_images": 4,
}

#: gpt-image-2.6(-flare / -sunburst,OpenAI 文档 developers.openai.com/api/reference/resources/images,
#: 2026-12-06 查)。gpt-image-2 于 2027-02-10 停服，官方替代就是这两个;`/images/generations` 与 `/edits`
#: 都收，参数和 gpt-image-2 一样，多一项 `complexity`(low / medium / high,省略时按 high)。
#: gif / svg 输出要预览权限和额外字段，这一版不开放;任意尺寸和 xhigh 画质文档只写了 2.5 系列，不跟。
OPENAI_IMAGE_26_CAPABILITIES = {
    **OPENAI_IMAGE_CAPABILITIES,
    "parameter_keys": [*OPENAI_IMAGE_CAPABILITIES["parameter_keys"], "complexity", "aspect_ratio", "resolution"],
    "parameter_choices": {
        **OPENAI_IMAGE_CAPABILITIES["parameter_choices"],
        "complexity": ["low", "medium", "high"],
    },
    "default_complexity": "high",
}

#: 147ai 的 OpenAI 兼容图像通道命名:模型名带 `-client` 后缀(147API 文档
#: `图片生成(gpt-image-2.6-client)`,2026-12-16 查)。请求格式同官方 gpt-image-2.6,但
#: n 只能为 1、quality 多出 xhigh/max、complexity 三档、size 可为 auto 或 16 倍数像素尺寸。
QILU_GPT_IMAGE_26_CAPABILITIES = {
    **OPENAI_IMAGE_26_CAPABILITIES,
    "max_prompt_chars": 32000,
    "parameter_keys": [
        "size", "num_images", "reference_image", "quality", "background", "output_format", "moderation", "complexity",
    ],
    "parameter_choices": {
        "quality": ["auto", "low", "medium", "high", "xhigh", "max"],
        "background": ["auto", "opaque", "transparent"],
        "output_format": ["png", "jpeg", "webp"],
        "moderation": ["auto", "low"],
        "complexity": ["low", "medium", "high"],
    },
    "default_quality": "auto",
    "default_background": "auto",
    "default_output_format": "png",
    "default_moderation": "auto",
    "default_complexity": "high",
    "sizes": ["auto", "1024x1024", "1536x1024", "1024x1536", "1280x720", "720x1280",
              "1920x1088", "2560x1440", "3840x2160"],
    "default_size": "auto",
    "min_size_pixels": 655360,
    "max_size_pixels": 8294400,
    "max_num_images": 1,
}

#: Gemini Nano Banana 3(147ai / OpenAI 兼容图像通道)。147ai 文档当前把它放在 Google 原生
#: `/v1beta/models/{model}:generateContent`,而兼容图像网关也按 OpenAI Images 暴露同一模型:
#: 1K/2K/4K/8K、比例、背景、PNG/JPEG、最多 1 张参考图。没有 n(只出一张)。
NANO_BANANA_3_IMAGE_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 32000,
    "parameter_keys": ["aspect_ratio", "resolution", "num_images", "reference_image", "background", "output_format"],
    "aspect_ratios": ["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "21:9"],
    "default_aspect_ratio": "1:1",
    "resolutions": ["1K", "2K", "4K", "8K"],
    "default_resolution": "1K",
    "parameter_choices": {
        "background": ["opaque", "transparent"],
        "output_format": ["png", "jpeg"],
    },
    "default_background": "opaque",
    "default_output_format": "png",
    "source_limits": {"reference_image": 1},
    "max_num_images": 1,
}

#: 真机核过(2026-08-27)。接口原话把两种模式一起说清楚了:
#: `Model 'qwen-image-2.0-2in1' supports 0~3 image content items.
#:  (0 images = T2I mode, 1~3 images = I2I mode)`
#: **不给图也能跑**,那就是文生图(适配器为此把这一族的文生图也送进同步多模态接口)。
QWEN_PRO_IMAGE_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 8000,
    "parameter_keys": ["size", "num_images", "seed", "negative_prompt", "prompt_extend", "reference_image"],
    "boolean_parameters": ["prompt_extend"],
    "default_prompt_extend": True,
    "source_limits": {"reference_image": 3},
    "sizes": ["1024x1024", "1536x1024", "1024x1536", "1280x720", "720x1280"],
    "default_size": "1024x1024",
    "max_num_images": 4,
}

#: 方舟 Seedream 5.x(5.5 / 5.0-pro / 5.0-flash 同一套规格,文档 docs.volcengine.com/docs/82379/1541523,
#: 2026-12-06 查)。3.0 与 4.x 已关停,公告明说**不自动迁移**,所以只留 5.x:
#:   · 参考图 `image` 最多 **10** 张(4.0 是 14),不给就是文生图;
#:   · 约束是**总像素数**,下限 921600(= 1280x720),和 4.x 一样;上限 5.5 是 8294400、5.0 是 4624220 ——
#:     下面这张常用档位表都在 5.0 的上限以内,手填超出的由接口自己报错;
#:   · 文档里没有 `seed`,也不再支持组图和流式,所以参数里不列这几项。
#: 档位表是**给下拉用的常用值**,不是限制;要别的尺寸可以手填。
SEEDREAM_5_IMAGE_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "endpoint": "ark",
    "max_prompt_chars": 8000,
    "parameter_keys": ["size", "reference_image"],
    "source_limits": {"reference_image": 10},
    "sizes": [
        "2048x2048",
        "2304x1728",
        "1728x2304",
        "2560x1440",
        "1440x2560",
        "1280x720",
        "720x1280",
        "1024x1024",
    ],
    "default_size": "2048x2048",
    "min_size_pixels": 921600,
    "max_num_images": 1,
}

EVOLINK_IMAGE_SIZES = [
    "1024x1024", "1024x1536", "1536x1024",
    "1:1", "16:9", "9:16", "2:3", "3:2", "4:3", "3:4", "4:5", "5:4", "21:9",
]

EVOLINK_IMAGE_CAPABILITIES = {
    "modes": ["text-to-image"],
    "max_prompt_chars": 2000,
    "parameter_keys": ["size", "num_images"],
    "sizes": EVOLINK_IMAGE_SIZES,
    "default_size": "1024x1024",
    "max_num_images": 4,
}

EVOLINK_IMAGE_EDIT_CAPABILITIES = {
    **EVOLINK_IMAGE_CAPABILITIES,
    "modes": ["text-to-image", "image-to-image"],
    "parameter_keys": ["size", "num_images", "reference_image"],
    "source_limits": {"reference_image": 14},
}

# ---- Evolink 上的 GPT Image(2026-10-04 按 Evolink 文档页核对,路径见各条)----
#
# **画质(quality)和分辨率档(resolution)决定价钱。**gpt-image-2 / 2.5 按 token 计费:1K 1:1 低画质约 $0.0053
# 一张,中画质约 $0.012,2K 高画质约 $0.386。不发画质就落在服务商的默认值上(gpt-image-2 / 2.5 默认 medium、
# gpt-image-1.5 默认 high),所以这两项是表单里能选的参数,**默认最便宜的 low + 1K**,由用户往上调。
# 分辨率档只在「按画幅比」出图时生效(size 为 auto 或显式像素时服务商忽略它)—— 默认尺寸因此是 1:1,不是 auto。
# 蒙版(mask_url)文档里有,但这几家的描述符和 OpenAI 那份一样不开放蒙版这个角色,适配器也不传。

#: 15 种画幅比(三份文档同一张表)。
_GPT_IMAGE_RATIOS = ["1:1", "1:2", "2:1", "1:3", "3:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "9:21", "21:9"]

#: gpt-image-2(evolink.ai/docs/en/api-manual/image-series/gpt-image-2/gpt-image-2-image-generation):
#: 提示词 32000 字;参考图 1–16 张;size = auto / 15 种画幅比 / 显式 WxH(16 的倍数,每边 16–3840,像素 655,360–8,294,400);
#: resolution 1K / 2K / 4K(默认 1K,只对画幅比生效);quality low / medium / high(默认 medium);
#: background opaque / transparent;output_format png / jpeg / webp;n 1–10。
EVOLINK_GPT_IMAGE_2_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 32000,
    "parameter_keys": [
        "size", "resolution", "num_images", "reference_image", "quality", "background", "output_format",
    ],
    "parameter_choices": {
        "quality": ["low", "medium", "high"],
        "background": ["opaque", "transparent"],
        "output_format": ["png", "jpeg", "webp"],
    },
    "default_quality": "low",
    "default_background": "opaque",
    "default_output_format": "png",
    "resolutions": ["1K", "2K", "4K"],
    "default_resolution": "1K",
    "sizes": ["auto", *_GPT_IMAGE_RATIOS, "1024x1024", "1536x1024", "1024x1536"],
    "default_size": "1:1",
    "size_multiple_of": 16,
    "source_limits": {"reference_image": 16},
    "max_num_images": 10,
}

#: gpt-image-2.5-flare(日常出图)/ gpt-image-2.5-sunburst(精修),两个模型同一套参数
#: (evolink.ai/docs/en/api-manual/image-series/gpt-image-2.5/gpt-image-2.5-image-generation):
#: 和 gpt-image-2 一样,只是画质多两档 xhigh / max(默认仍是 medium)。
EVOLINK_GPT_IMAGE_25_CAPABILITIES = {
    **EVOLINK_GPT_IMAGE_2_CAPABILITIES,
    "parameter_choices": {
        **EVOLINK_GPT_IMAGE_2_CAPABILITIES["parameter_choices"],
        "quality": ["low", "medium", "high", "xhigh", "max"],
    },
}

#: gpt-image-2.6-flare / -sunburst(image-series/gpt-image-2.6/gpt-image-2.6-image-generation,2026-12-06 核):
#: 参数面和 2.5 完全一样(画质 low–max、1K/2K/4K、15 种画幅比、参考图 1–16、n 1–10)。gpt-image-2 在 OpenAI
#: 那边 2027-02-10 停服，2.6 是官方替代。文档另有 gif / svg 输出、complexity、mask / markup,先不开放。
EVOLINK_GPT_IMAGE_26_CAPABILITIES = EVOLINK_GPT_IMAGE_25_CAPABILITIES

#: Nano Banana 系列(image-series/nanobanana/...):size **只收画幅比**;分辨率档放在 `quality` 字段、按档计价;
#: 参考图 ≤14 张按张计费;没有 n(一次一张)。默认取最便宜的一档(文档默认 2K)。
_NANO_BANANA_RATIOS = ["auto", "1:1", "1:4", "4:1", "1:8", "8:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]

#: gemini-nano-banana-2.1:提示词 ≤4000 token(这里按字数记);quality 1K / 2K / 4K。
EVOLINK_NANO_BANANA_21_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 4000,
    "parameter_keys": ["size", "quality", "reference_image"],
    "parameter_choices": {"quality": ["1K", "2K", "4K"]},
    "default_quality": "1K",
    "sizes": _NANO_BANANA_RATIOS,
    "default_size": "auto",
    "source_limits": {"reference_image": 14},
    "max_num_images": 1,
}

#: gemini-3.1-flash-image-preview(Nano Banana 2):提示词 ≤2000 token;quality 多一档 0.5K。
EVOLINK_NANO_BANANA_2_CAPABILITIES = {
    **EVOLINK_NANO_BANANA_21_CAPABILITIES,
    "max_prompt_chars": 2000,
    "parameter_choices": {"quality": ["0.5K", "1K", "2K", "4K"]},
    "default_quality": "0.5K",
}

#: doubao-seedream-5.5(image-series/seedream-5.5/seedream-5.5-image-generate):旧名 doubao-seedream-4.5 /
#: 5.0-lite 已被网关路由到它。提示词 ≤4000 token;分辨率档在 `quality`:1K / 1.5K / 2K / 3K(1K 与 1.5K 同价);
#: 参考图 ≤10 张另计;没有 n;透明背景只能 png。
EVOLINK_SEEDREAM_55_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 4000,
    "parameter_keys": ["size", "quality", "reference_image", "background", "output_format"],
    "parameter_choices": {
        "quality": ["1K", "1.5K", "2K", "3K"],
        "background": ["auto", "transparent", "opaque"],
        "output_format": ["png", "jpeg"],
    },
    "default_quality": "1K",
    "default_background": "auto",
    "default_output_format": "png",
    "sizes": ["auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9", "9:21"],
    "default_size": "auto",
    "source_limits": {"reference_image": 10},
    "max_num_images": 1,
}

#: qwen-image-3.0 / -3.0-pro(image-series/qwen/...):两者参数一样，只差画质和价钱。不给图文生、给 1–3 张编辑;
#: 提示词 ≤4500 token、负向 ≤500;quality 1K / 2K(size 为 auto 时不生效，所以默认给 1:1);n 1–6;
#: prompt_extend 在 Evolink 上**默认关**(直连百炼那份默认开)。
EVOLINK_QWEN_IMAGE_30_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 4500,
    "parameter_keys": ["size", "quality", "num_images", "reference_image", "negative_prompt", "seed", "prompt_extend"],
    "parameter_choices": {"quality": ["1K", "2K"]},
    "default_quality": "1K",
    "boolean_parameters": ["prompt_extend"],
    "default_prompt_extend": False,
    "sizes": ["auto", "1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9", "9:21"],
    "default_size": "1:1",
    "source_limits": {"reference_image": 3},
    "max_num_images": 6,
}

#: minimax-h3-image(image-series/minimax-h3-image/...):提示词 ≤32000;resolution 1K / 2K / 4K,**1K 与 2K 同价**
#: 所以默认 2K;参考图 1–16;n 1–10;不支持透明。prompt_extend 默认开，只有「文生图且 size 不是 auto」时能关
#: (其它情况服务商回 400),所以这里不开放这个开关。
EVOLINK_MINIMAX_H3_IMAGE_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 32000,
    "parameter_keys": ["size", "resolution", "num_images", "reference_image", "output_format"],
    "parameter_choices": {"output_format": ["jpeg", "png", "webp"]},
    "default_output_format": "jpeg",
    "resolutions": ["1K", "2K", "4K"],
    "default_resolution": "2K",
    "sizes": ["auto", *_GPT_IMAGE_RATIOS],
    "default_size": "1:1",
    "source_limits": {"reference_image": 16},
    "max_num_images": 10,
}

#: gpt-image-2-beta(evolink.ai/docs/en/api-manual/image-series/gpt-image-2/gpt-image-2-beta-image-generation):
#: 固定价一张、只出 1K、n 固定为 1、不开放画质;提示词 2000 字;size = auto / 15 种画幅比;参考图最多 16 张(含在价里)。
EVOLINK_GPT_IMAGE_2_BETA_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 2000,
    "parameter_keys": ["size", "reference_image"],
    "sizes": ["auto", *_GPT_IMAGE_RATIOS],
    "default_size": "1:1",
    "source_limits": {"reference_image": 16},
    "max_num_images": 1,
}

#: gpt-image-1.5(evolink.ai/docs/en/api-manual/image-series/gpt-image-1.5/gpt-image-1.5-image-generation):
#: size = 1:1 / 2:3 / 3:2 或 1024x1024 / 1024x1536 / 1536x1024;quality low / medium / high(**默认 high**);
#: 参考图 1–16 张;n 目前只支持 1;提示词上限 2000 token(沿用此前的 2000 字)。
EVOLINK_GPT_IMAGE_15_CAPABILITIES = {
    "modes": ["text-to-image", "image-to-image"],
    "max_prompt_chars": 2000,
    "parameter_keys": ["size", "reference_image", "quality"],
    "parameter_choices": {"quality": ["low", "medium", "high"]},
    "default_quality": "low",
    "sizes": ["1:1", "2:3", "3:2", "1024x1024", "1024x1536", "1536x1024"],
    "default_size": "1:1",
    "source_limits": {"reference_image": 16},
    "max_num_images": 1,
}


# Google 原生接口使用 generateContent。不同代际的分辨率限制由传输层共用。
GEMINI_IMAGES = {
    model: {
        "modes": ["text-to-image", "image-to-image"],
        "parameter_keys": ["aspect_ratio", "resolution", "reference_image"],
        "aspect_ratios": list(IMAGE_RATIOS),
        "default_aspect_ratio": "1:1",
        "resolutions": list(sizes),
        "default_resolution": "1K",
        "source_limits": {"reference_image": 1},
        "max_num_images": 1,
    }
    for model, sizes in IMAGE_MODELS.items()
}
