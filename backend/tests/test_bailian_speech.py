"""阿里云百炼 · 语音(Qwen3-TTS 与 CosyVoice):回包、音色表、语速,以及它们在引擎目录里的样子。"""

from __future__ import annotations

import pytest

from app.ai.providers.adapters.alibaba.dashscope.speech import BailianSpeechAdapter, extract_bailian_audio_url


# ---------------- Qwen3-TTS ----------------


def test_语音回包取的是audio_url() -> None:
    """同一家:图像走 output.results[].url,语音走 output.audio.url —— 别串了。"""
    assert extract_bailian_audio_url({"output": {"audio": {"url": "https://oss/a.wav"}}}) == "https://oss/a.wav"


def test_语音也认choices那种形状() -> None:
    payload = {"output": {"choices": [{"message": {"content": [{"audio": {"url": "https://oss/a.wav"}}]}}]}}
    assert extract_bailian_audio_url(payload) == "https://oss/a.wav"


def test_没有地址就是空串_由调用方报错() -> None:
    assert extract_bailian_audio_url({"output": {}}) == ""


def test_没有key直接拒绝_而不是发一个必然失败的请求() -> None:
    with pytest.raises(Exception) as err:
        BailianSpeechAdapter(api_key="")
    assert "Key" in str(err.value)


def test_引擎id就是vendor_id() -> None:
    """domain/voices/voices.py 拿 engine 去 resolve_connection,对不上就找不到那份凭据。"""
    from app.domain.providers.presets import provider_definition

    definition = provider_definition(BailianSpeechAdapter.engine_id)
    assert definition is not None
    assert "tts" in definition.capability_ids


def test_档案填的是对话端点时_语音要归一到原生根() -> None:
    """真机踩到的:百炼档案的 base_url 往往填的是对话用的 compatible-mode 端点。

    直接往后拼会得到 `…/compatible-mode/v1/api/v1/services/…` —— 一个必然 404 的地址。
    图像、语音、音频从同一处取根地址(dashscope.connection.native_base)。
    """
    from app.ai.providers.adapters.alibaba.dashscope.connection import DASHSCOPE_BASE, native_base

    assert native_base("https://dashscope.aliyuncs.com/compatible-mode/v1") == DASHSCOPE_BASE
    assert native_base("") == DASHSCOPE_BASE
    # 自定义代理原样放行 —— 剥后缀是为了认出那一种已知形状,不是去猜别人的地址。
    assert native_base("https://my-proxy.internal/dashscope") == "https://my-proxy.internal/dashscope"


def test_构造签名要收voice() -> None:
    """build_speech_adapter 的兜底分支是 cls(api_key=…, voice=…, model=…, base_url=…),
    少收一个参数就是 TypeError —— 而那条路径只有真去合成时才会走到。"""
    from app.ai.providers import build_speech_adapter

    engine = build_speech_adapter("alibaba", api_key="k", voice="Serena")
    assert isinstance(engine, BailianSpeechAdapter)
    assert engine._default_voice == "Serena"


def test_音色跟着模型族走_日期快照沿用() -> None:
    """键按前缀匹配，所以带日期的快照沿用同族音色(实测 qwen3-tts-flash-2025-11-27 + Ryan 能合成)。"""
    assert "Ryan" in BailianSpeechAdapter.voices_for("qwen3-tts-flash")
    assert BailianSpeechAdapter.voices_for("qwen3-tts-flash-2026-11-01") == BailianSpeechAdapter.voices_for("qwen3-tts-flash")


def test_下线的上一代不再认() -> None:
    """`qwen-tts` 已于 2026-10-10 下线:它不再是默认模型，也不再落进 Qwen3-TTS 那张音色表。"""
    assert BailianSpeechAdapter.DEFAULT_MODEL == "qwen3-tts-flash"
    assert BailianSpeechAdapter.voices_for("qwen-tts") == ()
    assert BailianSpeechAdapter(api_key="k")._model == "qwen3-tts-flash"


def test_没给模型按引擎自己的默认模型列音色() -> None:
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter

    assert BailianSpeechAdapter.voices_for("") == BailianSpeechAdapter.voices_for("qwen3-tts-flash")
    assert CosyVoiceSpeechAdapter.voices_for("") == CosyVoiceSpeechAdapter.voices_for("cosyvoice-v2")


def test_认不出的模型回空_由界面退回填id() -> None:
    """模型是开放集合(instruct / vd / vc 变体),而百炼没有列音色的接口。

    回空 → 前端那条 `voiceChoices.length === 0 && needs_voice_id` 分支渲染输入框。
    给一个**猜出来的**下拉比让用户自己填更糟:选项看着像是对的,发出去才知道不存在。
    """
    assert BailianSpeechAdapter.voices_for("qwen3-tts-vd-2026-01-26") == ()
    # v3-plus 即使用 _v3 音色也回 418(多半账号未开通);v3.5-* 文档写明不支持系统音色;v1 不支持 http call。
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter

    for model in ("cosyvoice-v1", "cosyvoice-v3-plus", "cosyvoice-v3.5-flash"):
        assert CosyVoiceSpeechAdapter.voices_for(model) == (), model


def test_引擎目录声明了要能填音色id() -> None:
    from app.domain.voices.engine_catalog import describe_engines

    entry = next(e for e in describe_engines(None) if e["id"] == "builtin:alibaba")
    assert entry["needs_voice_id"] is True, "认不出的模型会得到一个空下拉,而不是输入框"
    #: Qwen3-TTS 家族没有语速参数:宿主合成之后变速,界面标成「后处理」。
    assert entry["speed_control"] == "stretch"


# ---------------- CosyVoice:同一个引擎里的第二套 API ----------------


def test_cosyvoice走另一个端点和另一种请求体() -> None:
    """百炼的语音有两套 API,按模型分派 —— 混用会得到 `url error` 或 `task can not be null`。

    · Qwen3-TTS → 多模态生成端点,音色在 input.voice
    · CosyVoice → /api/v1/services/audio/tts/SpeechSynthesizer,音色在 parameters.voice
    """
    from app.ai.providers import SpeechSynthesisRequest

    qwen_payload, qwen_path = BailianSpeechAdapter(api_key="k", model="qwen3-tts-flash")._request_for(
        SpeechSynthesisRequest(text="嗨", voice="Cherry")
    )
    assert qwen_path.endswith("/multimodal-generation/generation")
    assert qwen_payload["input"]["voice"] == "Cherry"
    assert "parameters" not in qwen_payload, "Qwen3-TTS 没有 parameters,多塞会被拒"

    cosy_payload, cosy_path = BailianSpeechAdapter(api_key="k", model="cosyvoice-v2")._request_for(
        SpeechSynthesisRequest(text="嗨", voice="longwan_v2")
    )
    assert cosy_path.endswith("/audio/tts/SpeechSynthesizer")
    assert cosy_payload["parameters"]["voice"] == "longwan_v2", "CosyVoice 的音色在 parameters 里"
    assert "voice" not in cosy_payload["input"]


def test_语速只发给收得住的那一族() -> None:
    """真机实测:CosyVoice 的 rate=1.5 把 2.25 秒的句子变成 1.50 秒,正好 1.5 倍(真变速)。
    Qwen3-TTS 没有这个参数,发过去只会被拒或忽略。"""
    from app.ai.providers import SpeechSynthesisRequest

    cosy, _ = BailianSpeechAdapter(api_key="k", model="cosyvoice-v2")._request_for(SpeechSynthesisRequest(text="嗨", speed=1.5))
    assert cosy["parameters"]["rate"] == 1.5

    qwen, _ = BailianSpeechAdapter(api_key="k", model="qwen3-tts-flash")._request_for(SpeechSynthesisRequest(text="嗨", speed=1.5))
    assert "parameters" not in qwen, "把语速发给了收不住它的那一族"


def test_语速是1时不发这个参数() -> None:
    """1.0 是"引擎自然语速"。显式发 1.0 和不发在语义上一样,但少一个字段就少一处能出错的地方。"""
    from app.ai.providers import SpeechSynthesisRequest

    cosy, _ = BailianSpeechAdapter(api_key="k", model="cosyvoice-v2")._request_for(SpeechSynthesisRequest(text="嗨", speed=1.0))
    assert "rate" not in cosy["parameters"]


def test_支持语速这件事按模型判_不是整个引擎() -> None:
    assert BailianSpeechAdapter.supports_speed_for("cosyvoice-v2") is True
    assert BailianSpeechAdapter.supports_speed_for("cosyvoice-v3-flash") is True
    assert BailianSpeechAdapter.supports_speed_for("qwen3-tts-flash") is False
    assert BailianSpeechAdapter.supports_speed_for("") is False, "取不到模型时按不支持处理(保守的那一侧)"


def test_cosyvoice音色按主版本分表_跨版本不通用() -> None:
    """id 是 `<名字>_v<主版本>`,把 v2 的 id 发给 v3 会得到 `Engine return error code: 418`。

    两张表逐个真机验证过(2026-08-24),不是照文档抄的 —— v3-flash 比 v2 多出 8 个。
    """
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter

    v2 = CosyVoiceSpeechAdapter.voices_for("cosyvoice-v2")
    v3 = CosyVoiceSpeechAdapter.voices_for("cosyvoice-v3-flash")
    assert len(v2) == 14 and len(v3) == 22
    assert all(v.endswith("_v2") for v in v2), f"v2 表里混进了别的版本:{v2}"
    assert all(v.endswith("_v3") for v in v3), f"v3 表里混进了别的版本:{v3}"
    assert not set(v2) & set(v3), "两版的 id 不该有交集"
    # 日期快照沿用同族。
    assert CosyVoiceSpeechAdapter.voices_for("cosyvoice-v3-flash-2025-09-01") == v3


def test_v3plus不会误配到v3flash的表() -> None:
    """前缀匹配最怕这种:`cosyvoice-v3-plus` 和 `cosyvoice-v3-flash` 前 13 个字符一样。
    误配的话用户会拿到一张看着合法、发出去全是 418 的音色表。"""
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter

    assert CosyVoiceSpeechAdapter.voices_for("cosyvoice-v3-plus") == ()


def test_播客音色不能显示成原始id() -> None:
    """真机截图抓到的回归:固定音色改从 describe_engines(None) 出之后,标签丢了 ——
    engine 目录里的 voices 是纯 id,而 (id, 名字) 成对的表在别处。只查 edge 的话,
    播客那四个会显示成 `zh_male_dayixiansheng_v2_saturn_bigtts`。"""
    from app.ai.providers.adapters.microsoft.edge_speech import EDGE_BUILTIN_VOICES
    from app.ai.providers.adapters.bytedance.volcano.speech import PODCAST_SPEAKERS, VOLCANO_BUILTIN_VOICES

    from app.ai.providers import builtin_voice_labels

    labels = builtin_voice_labels()
    for voice in (*EDGE_BUILTIN_VOICES, *PODCAST_SPEAKERS, *VOLCANO_BUILTIN_VOICES):
        assert labels.get(voice.id) == voice.label != voice.id, f"{voice.id} 会显示成原始 id"


# ---------------- 两个引擎、一条连接、一把钥匙 ----------------


def test_两个引擎共用同一条连接的凭据() -> None:
    """和火山那两条的差别在**钥匙**:火山 TTS 与播客来自两个控制台、两把 Key,所以是两个
    vendor;百炼这两套共用一把 DashScope Key,拆 vendor 会让用户把同一把钥匙填两遍
    (bytedance 当年就是这么拆的,后来合了)。所以只拆引擎,凭据仍指向 alibaba。"""
    from app.ai.providers import connection_vendor_for_speech_engine
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter

    assert connection_vendor_for_speech_engine(CosyVoiceSpeechAdapter.engine_id) == "alibaba"
    assert connection_vendor_for_speech_engine("alibaba") == "alibaba"
    # 别的引擎照旧:引擎 id 就是 vendor id(ai 层说裸名,能力表里的 builtin: 前缀在 voices.speech 摘掉)。
    assert connection_vendor_for_speech_engine("volcano") == "volcano"
    assert connection_vendor_for_speech_engine("openai") == "openai"


def test_模型按族筛_免得把qwen的模型发去cosyvoice() -> None:
    """一条连接下可以同时挂 qwen3-tts-flash 和 cosyvoice-v2。不筛的话切到 CosyVoice 引擎会把
    qwen 的模型名发去 CosyVoice 的端点,得到一句看不懂的 `url error`。"""
    from app.ai.providers.adapters.alibaba.dashscope.speech import BailianSpeechAdapter as B, CosyVoiceSpeechAdapter as C

    assert B.MODEL_PREFIXES == ("qwen3-tts",)
    assert C.MODEL_PREFIXES == ("cosyvoice",)
    # 两族不重叠 —— 重叠的话筛选就形同虚设。
    for prefix in C.MODEL_PREFIXES:
        assert not prefix.startswith(B.MODEL_PREFIXES)


def test_两个引擎各自的音色和语速() -> None:
    """面板上显示什么,不该取决于用户在这条连接下当前恰好配了哪个模型 —— 这正是分开列的理由。"""
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter
    from app.domain.voices.engine_catalog import describe_engines

    entries = {e["id"]: e for e in describe_engines(None)}
    assert entries["builtin:alibaba"]["speed_control"] == "stretch"
    assert entries[f"builtin:{CosyVoiceSpeechAdapter.engine_id}"]["speed_control"] == "native"
    # 音色两边完全不同,混用会被拒。
    assert not set(entries["builtin:alibaba"]["voices"]) & set(entries[f"builtin:{CosyVoiceSpeechAdapter.engine_id}"]["voices"])


def test_cosyvoice引擎默认就是能用的模型() -> None:
    """这条连接还没配任何 cosyvoice 模型时,引擎也该能跑 —— 回落到 DEFAULT_MODEL,
    而不是把空模型名发出去。"""
    from app.ai.providers.adapters.alibaba.dashscope.speech import CosyVoiceSpeechAdapter

    assert CosyVoiceSpeechAdapter(api_key="k")._model == "cosyvoice-v2"
    assert CosyVoiceSpeechAdapter.voices_for(CosyVoiceSpeechAdapter.DEFAULT_MODEL), "默认模型没有音色"
