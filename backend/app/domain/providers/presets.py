"""供应商预设:纯数据,不依赖任何东西。

**单独一个叶子模块**,因为它同时被两边读:`providers`(解析连接)和 `provider_credentials`
(判断这家要不要钥匙),而前者在顶层 import 后者 —— 预设留在 providers 里的话,后者反过来读它
就成环了(见 tests/test_import_layering)。

模块内部的一张表负责书写数据，模块外只暴露校验后的不可变 ``ProviderDefinition``。
加一家供应商仍然只需加一条，但业务代码不能再自行解释自由字典。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.domain.providers.chat_endpoints import CHAT_ENDPOINTS, ChatEndpoint

#: `audio` 是**音频生成**(音乐、BGM、歌曲、音效、给视频配声),和 `tts`(念一段字)是两种能力 ——
#: 同一家常常两样都有(百炼、火山),而它们的模型、参数、价目都不相通(见 ADR 0022)。
KNOWN_CAPABILITY_IDS = ("chat", "image", "video", "audio", "tts", "podcast")
KNOWN_AUTH_TYPES = ("oauth", "api_key")
KNOWN_FIELD_STORAGES = ("api_key", "base_url", "default_model", "extra")
#: 模型目录怎么问(见 ai/model_catalog):OpenAI 兼容的 `GET /models`、Gemini 原生的 `GET /v1beta/models`,
#: ElevenLabs 的语音模型数组，或无已接入目录（`none`，使用内置型号或手填）。
KNOWN_CATALOG_PROTOCOLS = ("openai", "gemini", "elevenlabs", "none")


@dataclass(frozen=True)
class ProviderField:
    """One typed configuration input owned by a Provider definition."""

    key: str
    label: str
    storage: str = "extra"
    secret: bool = False
    required: bool = False
    default: str = ""
    hint: str = ""

    @classmethod
    def from_mapping(cls, vendor: str, value: Mapping[str, object]) -> ProviderField:
        key = str(value.get("key") or "").strip()
        label = str(value.get("label") or "").strip()
        storage = str(value.get("storage") or "extra").strip()
        if not key or not label:
            raise ValueError(f"Provider {vendor!r}: every field needs both key and label")
        if storage not in KNOWN_FIELD_STORAGES:
            raise ValueError(f"Provider {vendor!r}: field {key!r} uses unknown storage {storage!r}")
        return cls(
            key=key,
            label=label,
            storage=storage,
            secret=bool(value.get("secret", False)),
            required=bool(value.get("required", False)),
            default=str(value.get("default") or ""),
            hint=str(value.get("hint") or ""),
        )


@dataclass(frozen=True)
class ProviderDefinition:
    """Stable Provider metadata consumed by settings, credentials and runtime selection.

    Protocol implementations deliberately do not live here.  They are composed by
    ``app.ai.providers.registry`` so declaring a capability and implementing it remain
    separate, independently testable decisions.
    """

    vendor: str
    label: str
    capability_ids: tuple[str, ...] = ()
    base_url: str = ""
    default_model: str = ""
    capabilities: str = ""
    fields: tuple[ProviderField, ...] = ()
    auth_types: tuple[str, ...] = ("api_key",)
    #: 由 pi 的哪个原生 Provider 承载对话(见 `served_by_pi`)。空 = 后端自己按 OpenAI 兼容协议调。
    pi_provider: str = ""
    health_path: str = ""
    #: 非目录探活有时使用独立密钥头，例如 BFL 的积分查询。
    health_key_header: str = ""
    #: 没有可 GET 的只读探针的供应商(火山的合成是 POST 流式、播客是 WebSocket)点名一个探针种类,
    #: 实现在 health 的登记处(那边再转到适配器 —— 怎么跟它说话,住适配器)。
    health_probe: str = ""
    #: 这家的模型目录说哪种话(`KNOWN_CATALOG_PROTOCOLS`)。
    model_catalog: str = "openai"

    @classmethod
    def from_mapping(cls, vendor: str, value: Mapping[str, object]) -> ProviderDefinition:
        vendor = vendor.strip()
        if not vendor:
            raise ValueError("Provider vendor must not be empty")
        capability_ids = tuple(str(item) for item in value.get("capability_ids", ()))
        unknown_capabilities = set(capability_ids) - set(KNOWN_CAPABILITY_IDS)
        if unknown_capabilities:
            raise ValueError(f"Provider {vendor!r} declares unknown capabilities {sorted(unknown_capabilities)!r}")
        auth_types = tuple(str(item) for item in value.get("auth", ())) or ("api_key",)
        unknown_auth = set(auth_types) - set(KNOWN_AUTH_TYPES)
        if unknown_auth:
            raise ValueError(f"Provider {vendor!r} declares unknown auth types {sorted(unknown_auth)!r}")

        raw_fields = value.get("fields", ())
        if not isinstance(raw_fields, (list, tuple)):
            raise ValueError(f"Provider {vendor!r}: fields must be a list")
        fields = tuple(
            ProviderField.from_mapping(vendor, field)
            for field in raw_fields
            if isinstance(field, Mapping)
        )
        if len(fields) != len(raw_fields):
            raise ValueError(f"Provider {vendor!r}: fields contains an invalid entry")
        field_keys = [field.key for field in fields]
        duplicates = sorted({key for key in field_keys if field_keys.count(key) > 1})
        if duplicates:
            raise ValueError(f"Provider {vendor!r} has duplicate fields {duplicates!r}")

        health_path = str(value.get("health_path") or "")
        if health_path and not health_path.startswith("/"):
            raise ValueError(f"Provider {vendor!r}: health_path must start with /")
        health_probe = str(value.get("health_probe") or "")
        model_catalog = str(value.get("model_catalog") or "openai")
        if model_catalog not in KNOWN_CATALOG_PROTOCOLS:
            raise ValueError(f"Provider {vendor!r} declares unknown model catalog {model_catalog!r}")
        return cls(
            vendor=vendor,
            label=str(value.get("label") or vendor),
            capability_ids=capability_ids,
            base_url=str(value.get("base_url") or ""),
            default_model=str(value.get("default_model") or ""),
            capabilities=str(value.get("capabilities") or ""),
            fields=fields,
            auth_types=auth_types,
            pi_provider=str(value.get("pi_provider") or ""),
            health_path=health_path,
            health_key_header=str(value.get("health_key_header") or ""),
            health_probe=health_probe,
            model_catalog=model_catalog,
        )

    def field(self, key: str) -> ProviderField | None:
        return next((field for field in self.fields if field.key == key), None)

_VENDOR_PRESETS: dict[str, dict[str, Any]] = {
    "alibaba": {
        # 平台叫**百炼**,DashScope 是它的 API 名字。此前写作「阿里云 DashScope (qwen)」——
        # 那个 (qwen) 后缀会让人以为这条连接只能配通义千问,而同一把 Key 上挂着的还有万相
        # (图像 / 视频)和 Qwen3-TTS / CosyVoice(语音)。括号里留 DashScope 是因为控制台发的 Key 就叫这个名。
        "label": "阿里云百炼 (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com",
        # 百炼同时提供对话与向量嵌入(compatible-mode 端点),此前只写了 image,于是同一把
        # DashScope Key 想配对话还得再建一个「OpenAI 兼容端点」档案 —— 而它明明就是这一家。
        "capabilities": "对话与向量嵌入(compatible-mode 端点)、图像生成(Qwen-Image)、视频生成(万相)、音乐与音效生成(Fun-Music、AudioGen,仅北京地域)、语音合成(Qwen3-TTS、CosyVoice)。同一把 DashScope Key。",
        "capability_ids": ["chat", "image", "video", "audio", "tts"],
        "fields": [
            {
                "key": "api_key",
                "label": "DashScope API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                # 同一条连接横跨四种能力,字段名不能跟着用户当前所在的设置分区变化。
                # compatible-mode 是对话/向量直接使用的地址；图像、视频和语音 Adapter 会把它
                # 归一回百炼原生 API 根。叫「对话 Endpoint」会让视频页看起来配置错了供应商。
                "label": "百炼 API Endpoint",
                "storage": "base_url",
                "default": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                "hint": "通常保持默认。对话与向量直接使用兼容模式地址；图像 / 视频 / 语音会自动归一为百炼原生 API 根。",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "bytedance": {
        "label": "火山方舟 ARK",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        # **一家就是一家**。图像(Seedream)和视频(Seedance)此前是两个 vendor,理由是
        # "一处改动不牵连另一处" —— 那在"一个档案只有一套能力、一个默认模型"的年代成立。
        # 供应商⇄模型重构之后一条连接能挂任意多个模型、各自带能力,拆分只剩代价:同一把方舟 Key
        # 要填两遍,设置页里一个账号占两行。
        "capabilities": "方舟对话、Seedream 图像生成和 Seedance 视频生成。对话使用已开通的模型或接入点 ID。",
        "capability_ids": ["chat", "image", "video"],
        # 方舟的推理接入点由账号管理，不假设有标准 OpenAI 模型目录。
        # 目录交给内置表;探活打一次只读的任务列表 —— 这是协议自带的接口，官方方舟与任何兼容它的中转都有。
        "model_catalog": "none",
        "health_path": "/contents/generations/tasks?page_num=1&page_size=1",
        "fields": [
            {
                "key": "api_key",
                "label": "方舟 API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "方舟 API Endpoint",
                "storage": "base_url",
                "default": "https://ark.cn-beijing.volces.com/api/v3",
                "hint": "通常保持默认。兼容方舟 /api/v3 协议的中转填它的 …/api/v3 地址，配它自己的 Key。",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "moonshot": {
        "label": "Kimi (Moonshot)",
        "base_url": "https://api.moonshot.cn/v1",
        "capabilities": "对话、长文本、视觉理解(不支持图像 / 视频生成)",
        "capability_ids": ["chat"],
        "fields": [
            {
                "key": "api_key",
                "label": "Moonshot API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "Moonshot Endpoint",
                "storage": "base_url",
                "default": "https://api.moonshot.cn/v1",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        # **只做对话**。此前这类档案只能选「OpenAI 兼容端点」,而那个预设为了覆盖各种自建网关
        # 声明了 chat/image/embedding —— 模型行没显式设能力时会把三样全继承下来,于是 DeepSeek
        # 的对话模型会冒到「AI 绘图」的可选项里。给它自己的预设,能力就说得准了。
        "capabilities": "对话、推理(不支持图像 / 视频生成)",
        "capability_ids": ["chat"],
        "fields": [
            {
                "key": "api_key",
                "label": "DeepSeek API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "DeepSeek Endpoint",
                "storage": "base_url",
                "default": "https://api.deepseek.com",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "minimax": {
        "label": "MiniMax",
        "base_url": "https://api.minimax.cn/v1",
        "capabilities": "对话、视觉理解、MiniMax H3 视频生成与语音合成。",
        "capability_ids": ["chat", "video", "tts"],
        "fields": [
            {
                "key": "api_key",
                "label": "MiniMax API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "MiniMax Endpoint",
                "storage": "base_url",
                "default": "https://api.minimax.cn/v1",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        # 语音合成也在这里:它的引擎 id 就是 vendor id,而拆出 openai-tts / openai-compatible-tts
        # 两个 vendor 的理由分别是"能力要分开"和"要填自定义 endpoint" —— 前者被供应商⇄模型重构
        # 消掉了(能力挂模型行),后者本来就有 base_url 字段可填。
        "capabilities": "对话、图像生成、语音合成、向量嵌入 —— 同一把 Key,自建兼容端点改 Endpoint 即可。",
        "capability_ids": ["chat", "image", "tts"],
        "fields": [
            {
                "key": "api_key",
                "label": "OpenAI API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "OpenAI Endpoint",
                "storage": "base_url",
                "default": "https://api.openai.com/v1",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "volcano": {
        "label": "火山引擎语音合成(豆包 TTS)",
        "base_url": "https://openspeech.bytedance.com",
        # 探针:合成端点没有可 GET 的只读入口(/models 是 404)—— POST 合成端点看钥匙收不收。
        "health_probe": "volcano_tts",
        # Deliberately separate from "bytedance": ARK and the speech service issue different
        # keys from different consoles, so one profile cannot serve both.
        "capabilities": "语音合成(大模型 TTS,需语音技术控制台的 API Key)",
        "capability_ids": ["tts"],
        # AK/SK are the account-level keys, and they only buy one thing here: pulling the live
        # voice list. Synthesis works without them — the built-in list is the fallback — so they
        # are optional and say so.
        "fields": [
            {
                "key": "api_key",
                "label": "语音合成 API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
                "hint": "火山语音技术的大模型 TTS API Key。",
            },
            {
                "key": "ak",
                "label": "Access Key (AK)",
                "storage": "extra",
                "secret": True,
                "hint": "选填,用于拉取账号可用音色",
            },
            {
                "key": "sk",
                "label": "Secret Key (SK)",
                "storage": "extra",
                "secret": True,
                "hint": "选填,与 AK 配对",
            },
        ],
    },
    "volcano-podcast": {
        "label": "火山引擎播客(双人对话)",
        "base_url": "wss://openspeech.bytedance.com",
        # 探针:wss 没法 GET —— 握手一次(连上即断,不合成、不计费)。
        "health_probe": "volcano_podcast",
        # A third 火山 adapter config, again not interchangeable: the podcast WebSocket authenticates
        # with appid + access token, and rejects the v3 API Key outright.
        "capabilities": "播客式双人对话音频(WebSocket,配置是 appid + Access Token,不是方舟 API Key)",
        "capability_ids": ["podcast"],
        "fields": [
            {
                "key": "api_key",
                "label": "Access Token",
                "storage": "api_key",
                "secret": True,
                "required": True,
                "hint": "播客 WebSocket 使用的 Access Token,不是方舟 API Key。",
            },
            {
                "key": "appid",
                "label": "App ID",
                "storage": "extra",
                "secret": False,
                "required": True,
                "hint": "语音技术控制台的 App ID",
            },
        ],
    },
    "volcano-music": {
        "label": "火山引擎 AI 音乐生成",
        "base_url": "https://open.volcengineapi.com",
        # 第四个火山配置,同样不能和前三个合并:音乐生成属于「音视频理解与处理」那个产品
        # (服务名 imagination),**只认账号级 AK/SK 签名** —— 方舟 Key、语音 Key、播客 Token 都不行。
        # 只对企业认证账号开放(文档 https://www.volcengine.com/docs/84992/1404661)。
        "capabilities": "人声歌曲与纯音乐 / BGM 生成(按秒后付费或资源包,需企业认证账号的 AK/SK)",
        "capability_ids": ["audio"],
        "fields": [
            {
                "key": "api_key",
                "label": "Access Key ID (AK)",
                "storage": "api_key",
                "secret": True,
                "required": True,
                "hint": "火山引擎账号的 AK(访问控制 → API 访问密钥),子账号需要「智能美化特效」权限。",
            },
            {
                "key": "sk",
                "label": "Secret Access Key (SK)",
                "storage": "extra",
                "secret": True,
                "required": True,
                "hint": "与 AK 配对的 SK。只用来给请求签名,不会发给对面。",
            },
        ],
    },
    "volcano-visual": {
        "label": "火山引擎 即梦 AI(视觉)",
        "base_url": "https://visual.volcengineapi.com",
        # 第五个火山配置:即梦 AI 的数字人 OmniHuman 1.5 属于「视觉智能」(服务名 cv、地域 cn-north-1),
        # **只认账号级 AK/SK 签名** —— 方舟 Key 不行。文档 https://www.volcengine.com/docs/85621/1829013
        # 这一句只说**能做什么**,和 HeyGen、Hedra 那两条同一种写法;要哪种密钥、要先配对象存储是配置要求,写在下面字段的提示里。
        "capabilities": "数字人:OmniHuman 1.5 说话照片(一张图 + 一段配音)",
        "capability_ids": ["video"],
        "fields": [
            {
                "key": "api_key",
                "label": "Access Key ID (AK)",
                "storage": "api_key",
                "secret": True,
                "required": True,
                "hint": "火山引擎账号级的 AK(访问控制 → API 访问密钥),方舟 API Key 不能用;账号要开通即梦 AI 的 OmniHuman。火山只从公网链接取图和音频，本地素材要先在「插件」页的「对象存储」里配好一个连接。",
            },
            {
                "key": "sk",
                "label": "Secret Access Key (SK)",
                "storage": "extra",
                "secret": True,
                "required": True,
                "hint": "与 AK 配对的 SK。只用来给请求签名,不会发给对面。",
            },
        ],
    },
    "heygen": {
        "label": "HeyGen",
        "base_url": "https://api.heygen.com",
        # 海外数字人(ADR 0028 阶段 4):说话照片(Avatar IV)和对口型。本地素材走 HeyGen 自己的直传,不用配对象存储。
        # 文档 https://developers.heygen.com/audio-to-video.md
        "capabilities": "数字人:说话照片(一张图 + 一段配音)与对口型(原片换一段新配音)",
        "capability_ids": ["video"],
        "fields": [
            {
                "key": "api_key",
                "label": "API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
                "hint": "HeyGen 开发者后台(app.heygen.com/developers)里创建。按 API 用量计费,和网页版订阅的额度分开。",
            },
        ],
    },
    "hedra": {
        "label": "Hedra",
        "base_url": "https://api.hedra.com/v3",
        # 海外数字人(ADR 0028 阶段 4):Character-3 说话照片,音频最长 10 分钟。图和音频先传到 Hedra 自己的临时存储。
        # 文档 https://www.hedra.com/docs/api-reference/v3/run-a-model/run-hedra-character-3-hedra-character-3.md
        "capabilities": "数字人:Character-3 说话照片(一张图 + 一段配音,最长 10 分钟)",
        "capability_ids": ["video"],
        "fields": [
            {
                "key": "api_key",
                "label": "API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
                "hint": "Hedra 开发者后台(hedra.com/develop/api-keys)里创建,形如 key_id:secret。API 钱包是预付的,和 Studio 的余额分开,先充值再用。",
            },
        ],
    },
    "openai-compatible": {
        "label": "OpenAI 兼容端点",
        "base_url": "",
        "capabilities": "任意 OpenAI 兼容端点:对话、图像生成与向量嵌入。",
        "capability_ids": ["chat", "image"],
        "fields": [
            {
                "key": "api_key",
                "label": "Bearer Token / API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "兼容 Endpoint",
                "storage": "base_url",
                "required": True,
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "创建连接时可以先加入一个模型；留空也能保存，之后在模型列表里添加。",
            },
        ],
    },
    "google": {
        # 对话由 pi 的**原生** Gemini Provider 承载(`pi_provider`),不走 Gemini 的 OpenAI 兼容层:Gemini 3 在多轮
        # 工具调用里要把每次函数调用带回来的思考签名(thoughtSignature)原样发回去,兼容层把它丢了,第二步起
        # 整轮 400「Function call is missing a thought_signature」。视频(Gemini Omni)/ Lyria 仍由后端自己的 Adapter 直连。
        #
        # **只收 API Key,没有订阅登录。**Gemini 订阅(Google AI Pro / Ultra,即 Gemini CLI / Antigravity 的那种
        # 登录)自 2026-03 起明确禁止第三方使用 —— 这里不提供、也不该加。
        "label": "Google AI Studio(Gemini / Omni / Lyria)",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "capabilities": "对话(Gemini)、图像生成与编辑(Nano Banana)、视频生成(Gemini Omni)与音乐生成(Lyria)。"
        "Gemini 订阅(Google AI Pro/Ultra)不能给第三方用,这里填 AI Studio 的 API Key。",
        "capability_ids": ["chat", "image", "video", "audio"],
        "auth": ["api_key"],
        "pi_provider": "google",
        "model_catalog": "gemini",
        "fields": [
            {
                "key": "api_key",
                "label": "Gemini API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "Generative Language Endpoint",
                "storage": "base_url",
                "default": "https://generativelanguage.googleapis.com/v1beta",
                "hint": "通常保持默认。Gemini 对话、Omni 视频、Lyria 共用这一个地址。",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
    "elevenlabs": {
        "label": "ElevenLabs",
        "base_url": "https://api.elevenlabs.io/v1",
        "capabilities": "使用 ElevenLabs 预置音色合成多语言配音。",
        "capability_ids": ["tts"],
        "model_catalog": "elevenlabs",
        "fields": [
            {"key": "api_key", "label": "ElevenLabs API Key", "storage": "api_key", "secret": True, "required": True},
            {
                "key": "base_url", "label": "ElevenLabs Endpoint",
                "storage": "base_url", "default": "https://api.elevenlabs.io/v1",
            },
        ],
    },
    "replicate": {
        "label": "Replicate",
        "base_url": "https://api.replicate.com/v1",
        "capabilities": "图像、视频与音频生成",
        "capability_ids": ["image", "video", "audio"],
        "model_catalog": "none",
        "health_path": "/account",
        "fields": [
            {"key": "api_key", "label": "Replicate API Token", "storage": "api_key", "secret": True, "required": True},
        ],
    },
    "bfl": {
        "label": "Black Forest Labs (BFL)",
        "base_url": "https://api.bfl.ai/v1",
        "capabilities": "使用 FLUX 3.1 Image 根据文字生成图片。",
        "capability_ids": ["image"],
        "model_catalog": "none",
        "health_path": "/credits",
        "health_key_header": "x-key",
        "fields": [
            {"key": "api_key", "label": "BFL API Key", "storage": "api_key", "secret": True, "required": True},
        ],
    },
    "stability": {
        "label": "Stability AI",
        "base_url": "https://api.stability.ai",
        "capabilities": "使用 Stable Audio 2.5 和 3.0 从文字生成音乐和音效。",
        "capability_ids": ["audio"],
        "model_catalog": "none",
        "fields": [
            {"key": "api_key", "label": "Stability AI API Key", "storage": "api_key", "secret": True, "required": True},
        ],
    },
    "fal": {
        "label": "fal.ai",
        "base_url": "https://queue.fal.run",
        "capabilities": "文生图、文生视频、音乐与音效",
        "capability_ids": ["image", "video", "audio"],
        "model_catalog": "none",
        "fields": [
            {"key": "api_key", "label": "fal.ai API Key", "storage": "api_key", "secret": True, "required": True},
        ],
    },
    "evolink": {
        "label": "Evolink AI",
        "base_url": "https://api.evolink.ai/v1",
        "health_path": "/models",
        "capabilities": "统一图像/视频/音乐生成网关：Seedance、Kling、Gemini Omni、Hailuo、WAN、GPT Image、Gemini、Seedream、Suno 等共用一把 Key。",
        "capability_ids": ["image", "video", "audio"],
        "fields": [
            {
                "key": "api_key",
                "label": "Evolink API Key",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "base_url",
                "label": "Evolink Endpoint",
                "storage": "base_url",
                "default": "https://api.evolink.ai/v1",
                "hint": "通常保持默认；素材会自动上传到 Evolink Files API，生成结果会立即下载回本地素材库。",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；保存后可从模型列表选择不同引擎。",
            },
        ],
    },
    # ── 订阅计划(OAuth)────────────────────────────────────────────────────────
    # 这一组刻意只声明「是哪家 + 能力」:端点、模型目录、授权流程都取自 pi 的同名 Provider。
    # fields 为空是对的 —— 用户要做的是点「登录」,不是找一把 Key 粘进来。
    "anthropic": {
        "label": "Anthropic Claude(Pro/Max 订阅或 API Key)",
        "capabilities": "对话。可用 Claude Pro/Max 订阅登录,也可填 Anthropic API Key。",
        "capability_ids": ["chat"],
        "auth": ["oauth", "api_key"],
        "pi_provider": "anthropic",
        "fields": [],
    },
    "kimi-coding": {
        "label": "Kimi Code(订阅)",
        "capabilities": "对话。走 Kimi Code 订阅计划,设备码授权。",
        "capability_ids": ["chat"],
        "auth": ["oauth", "api_key"],
        "pi_provider": "kimi-coding",
        "fields": [],
    },
    "openai-codex": {
        "label": "OpenAI Codex(ChatGPT Plus/Pro 订阅)",
        "capabilities": "对话。用 ChatGPT 账号授权,不需要 API Key。",
        "capability_ids": ["chat"],
        "auth": ["oauth"],
        "pi_provider": "openai-codex",
        "fields": [],
    },
    "github-copilot": {
        "label": "GitHub Copilot",
        "capabilities": "对话。用 GitHub 账号授权,模型随订阅档位变化。",
        "capability_ids": ["chat"],
        "auth": ["oauth", "api_key"],
        "pi_provider": "github-copilot",
        "fields": [],
    },
    "xai": {
        "label": "xAI Grok(SuperGrok / X Premium 或 API Key)",
        "capabilities": "对话。",
        "capability_ids": ["chat"],
        "auth": ["oauth", "api_key"],
        "pi_provider": "xai",
        "fields": [],
    },
    "openrouter": {
        "label": "OpenRouter",
        "capabilities": "对话。一个账号聚合数百个模型;可 OAuth 授权,也可填 API Key。",
        "capability_ids": ["chat"],
        "auth": ["oauth", "api_key"],
        "pi_provider": "openrouter",
        "fields": [],
    },
    "kuaishou": {
        "label": "快手 (Kling)",
        "base_url": "https://api.klingai.com",
        "capabilities": "视频生成与音效生成(可灵 Kling:文生音效、视频生音效)",
        "capability_ids": ["video", "audio"],
        "fields": [
            {
                "key": "api_key",
                "label": "Access Key / Bearer Token",
                "storage": "api_key",
                "secret": True,
                "required": True,
            },
            {
                "key": "secret_key",
                "label": "Secret Key",
                "storage": "extra",
                "secret": True,
                "hint": "官方 Kling 使用 Access Key + Secret Key:上面的 API Key 填 Access Key。第三方兼容端点可只填 Bearer API Key。",
            },
            {
                "key": "base_url",
                "label": "Kling Endpoint",
                "storage": "base_url",
                "default": "https://api.klingai.com",
            },
            {
                "key": "default_model",
                "label": "初始模型(可选)",
                "storage": "default_model",
                "hint": "仅在创建连接时先加入一个模型；它不是默认模型，保存后请在模型列表中管理。",
            },
        ],
    },
}


def _chat_definition(endpoint: ChatEndpoint) -> ProviderDefinition:
    """通用对话连接的表单、鉴权和目录使用同一份定义。"""
    abilities = ("chat", "tts") if endpoint.speech else ("chat",)
    key_label = "API Key (可选)" if endpoint.local else f"{endpoint.label} API Key"
    hint = "手动填写已开通的模型 ID。" if endpoint.manual_models else "可在保存后从模型目录中选择。"
    description = "对话与语音合成" if "tts" in abilities else "对话"
    return ProviderDefinition(
        vendor=endpoint.vendor,
        label=endpoint.label,
        base_url=endpoint.url,
        capability_ids=abilities,
        capabilities=description,
        model_catalog="none" if endpoint.manual_models else "openai",
        fields=(
            ProviderField("api_key", key_label, storage="api_key", secret=True, required=not endpoint.local),
            ProviderField(
                "base_url", "API Endpoint", storage="base_url", required=not endpoint.url,
                default=endpoint.url, hint=endpoint.endpoint_hint,
            ),
            ProviderField("default_model", "初始模型(可选)", storage="default_model", hint=endpoint.model_hint or hint),
        ),
    )


# 两个云端目录分别取决于地区和账户授权。只提供手填模型，不请求伪造的 /models 或拿付费对话探活。
_NATIVE_CLOUD_CHAT = (
    ProviderDefinition(
        vendor="amazon-bedrock",
        pi_provider="amazon-bedrock",
        label="Amazon Bedrock (Converse)",
        base_url="https://bedrock-runtime.us-east-1.amazonaws.com",
        capabilities="原生 Converse 流式对话。请填写 Bedrock API Key 和已获授权的模型或推理配置 ID。",
        capability_ids=("chat",),
        model_catalog="none",
        fields=(
            ProviderField("api_key", "Bedrock API Key", storage="api_key", secret=True, required=True),
            ProviderField("region", "AWS Region", default="us-east-1", required=True,
                          hint="填写调用 Bedrock 的 AWS 区域，例如 us-west-2。"),
            ProviderField("default_model", "模型或推理配置 ID", storage="default_model",
                          hint="请从 Bedrock 控制台复制支持 ConverseStream 的 ID，并确认本区域可用。"),
        ),
    ),
    ProviderDefinition(
        vendor="google-vertex",
        pi_provider="google-vertex",
        label="Google Vertex AI (Express)",
        base_url="https://aiplatform.googleapis.com",
        capabilities="使用 Google Cloud Express 模式密钥通过 Vertex AI 全球端点调用 Gemini 对话模型。",
        capability_ids=("chat",),
        model_catalog="none",
        fields=(
            ProviderField("api_key", "Vertex AI Express API Key", storage="api_key", secret=True, required=True),
            ProviderField("default_model", "Gemini 模型 ID", storage="default_model",
                          hint="填写 Express 模式下可用的 Gemini 对话模型短名，不带项目或位置路径。"),
        ),
    ),
)


_PROVIDER_DEFINITIONS = (
    *(ProviderDefinition.from_mapping(vendor, preset) for vendor, preset in _VENDOR_PRESETS.items()),
    *(_chat_definition(endpoint) for endpoint in CHAT_ENDPOINTS),
    *_NATIVE_CLOUD_CHAT,
)
_PROVIDER_DEFINITIONS_BY_VENDOR = {definition.vendor: definition for definition in _PROVIDER_DEFINITIONS}


def provider_definitions() -> tuple[ProviderDefinition, ...]:
    """Return Provider definitions in their intentional UI order."""
    return _PROVIDER_DEFINITIONS


def provider_definition(vendor: str) -> ProviderDefinition | None:
    """Look up a known Provider without manufacturing metadata for unknown ids."""
    return _PROVIDER_DEFINITIONS_BY_VENDOR.get(vendor)


#: 下面两个只读预设(不碰库),providers.models 要用。住在这里而不是 selection:models 只该依赖预设,
#: 不该为两个纯函数依赖「挑连接」的那一层。
def capability_ids_for_vendor(vendor: str) -> list[str]:
    """Runnable capability ids exposed by one configured profile.

    This is the providers Module's capability Interface: the UI, defaults, and
    validation all ask here instead of re-reading a free-form capability string.
    """
    definition = provider_definition(vendor)
    return list(definition.capability_ids) if definition else []


def served_by_pi(vendor: str) -> bool:
    """这家的对话由 pi 的原生 Provider 承载:端点、协议细节、模型元数据都在 pi 那边,后端不直连。

    订阅授权(OAuth)的几家一律是;API Key 连接在预设点名了 pi Provider 时也是(Google Gemini)。
    **判据看预设,不看鉴权方式** —— 此前各处问的是 `auth_type == "oauth"`,那只在「pi 承载 = 订阅」的年代成立。
    这类连接走智能体(`agent`)与无工具网关(`gateway`),不走后端的 OpenAI 兼容直连(`direct`)。
    """
    definition = provider_definition(vendor)
    return bool(definition and definition.pi_provider)


def catalog_protocol(vendor: str) -> str:
    """这家的模型目录说哪种话(`KNOWN_CATALOG_PROTOCOLS`);认不出的 vendor 按 OpenAI 兼容。"""
    definition = provider_definition(vendor)
    return definition.model_catalog if definition else "openai"


def normalize_capability_ids(values: list[str] | None) -> list[str] | None:
    """把用户传入的能力覆盖收敛成"已知能力、去重保序"的列表;None 透传(表示沿用 vendor 默认)。"""
    if values is None:
        return None
    seen: list[str] = []
    for value in values:
        if value in KNOWN_CAPABILITY_IDS and value not in seen:
            seen.append(value)
    return seen
