"""AI 供应商瞬断/限流/过载时自动重试,4xx 立即失败;最大重试次数可在设置页配置。

背景:供应商偶发连不上、限流、网关 5xx 等瞬时失败,旧实现一次就把整条工作流判失败(真丢过一条,
28 秒后同参数重试即成功)。这里锁定重试语义 + 可配置次数。

**回答可能丢了就不再重发非幂等请求**(读超时、读到一半断线、对面不按协议挂掉):请求已经送到,
对方做没做不知道、多半在做并且会扣钱 —— 重发一次就是再付一次全价。连不上、没写出去、连接池等不到
这类「根本没出门」的失败照旧重发。

重试现在做在传输层(core/http_retry.RetryingClient),**所有 AI 出站调用共用** —— 生图、
生视频、语音、向量化此前一次都不重试,而设置页那句话读起来管的是全部。所以打桩点也从
`httpx.post` 迁到了传输:绕过 RetryingClient 的打桩等于把被测逻辑一起绕过去。
"""

from __future__ import annotations

import inspect
import re

import httpx
import pytest

from app.core.db import SessionLocal
from app.db.models import AiRuntimeConfig
from app.domain.ai_chat import AiChatError, ChatTarget, chat
from app.core import http_retry
from app.domain import ai_runtime
from tests.util import fresh_client, module_time


def _target() -> ChatTarget:
    return ChatTarget(base_url="https://provider.test", api_key="key", model="m")


def _req() -> httpx.Request:
    return httpx.Request("POST", "https://provider.test/chat/completions")


def _ok() -> httpx.Response:
    return httpx.Response(200, request=_req(), json={"choices": [{"message": {"content": "ok"}}]})


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(http_retry, "time", module_time(sleep=lambda *a, **k: None))  # 别在测试里真退避


def _install(monkeypatch, handler) -> None:
    """把 RetryingClient 的传输换成 MockTransport。handler 抛异常即模拟连接层错误。"""
    transport = httpx.MockTransport(handler)
    real = http_retry.RetryingClient

    def patched(*args, **kwargs):
        kwargs["transport"] = transport
        return real(*args, **kwargs)

    # 只打 http_retry 一处就够:LLM 节点现在经 domain/ai_chat 走 http_retry.post,
    # 而 http_retry.post 是在自己的模块命名空间里 new 的 RetryingClient。
    monkeypatch.setattr(http_retry, "RetryingClient", patched)


def test_transient_disconnect_then_succeeds(monkeypatch):
    """连不上(请求根本没出门)这种瞬断照旧重试 —— 回答丢了的那些不重发,见下面那条。"""
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ConnectError("connection refused", request=_req())
        return _ok()

    _install(monkeypatch, handler)
    text = chat(_target(), [{"role": "user", "content": "hi"}], max_retries=3)
    assert calls["n"] == 3  # 前 2 次瞬断,第 3 次成功(在 3 重试=4 次尝试的额度内)
    assert text == "ok"


def test_gives_up_after_max_retries(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("boom", request=_req())

    _install(monkeypatch, handler)
    with pytest.raises(AiChatError) as ei:
        chat(_target(), [{"role": "user", "content": "hi"}], max_retries=3)
    assert calls["n"] == 4  # 首次 + 3 次重试
    assert "网络/连接" in str(ei.value) and "重试 3 次" in str(ei.value)


def test_zero_retries_fails_immediately(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        raise httpx.ConnectError("boom", request=_req())

    _install(monkeypatch, handler)
    with pytest.raises(AiChatError) as ei:
        chat(_target(), [{"role": "user", "content": "hi"}], max_retries=0)
    assert calls["n"] == 1  # 关掉重试就只尝试一次
    assert "重试" not in str(ei.value)  # 不显示「已重试 N 次」


def test_4xx_not_retried(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(400, request=_req(), json={"error": {"message": "bad request"}})

    _install(monkeypatch, handler)
    with pytest.raises(AiChatError) as ei:
        chat(_target(), [{"role": "user", "content": "hi"}], max_retries=3)
    assert calls["n"] == 1  # 4xx 是请求本身的问题,立即失败不重试
    assert "400" in str(ei.value)


def test_5xx_retried_then_succeeds(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(503, request=_req(), json={"error": {"message": "overloaded"}})
        return _ok()

    _install(monkeypatch, handler)
    assert chat(_target(), [{"role": "user", "content": "hi"}], max_retries=3) == "ok"
    assert calls["n"] == 2


def test_configured_max_retries_reads_setting_and_clamps():
    fresh_client()  # 建库建表
    with SessionLocal() as db:
        assert ai_runtime.configured_max_retries(db) == 3  # 无行 → 缺省 3
        db.add(AiRuntimeConfig(id="default", max_retries=5))
        db.commit()
        assert ai_runtime.configured_max_retries(db) == 5
    with SessionLocal() as db:
        row = db.get(AiRuntimeConfig, "default")
        row.max_retries = 99  # 超范围
        db.commit()
        assert ai_runtime.configured_max_retries(db) == http_retry.MAX_RETRIES_CAP  # 夹到上限 10


def test_settings_endpoint_roundtrip():
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})  # 拥有工作区 → 满足 ensure_instance_admin
    assert client.get("/api/settings/ai-runtime").json()["max_retries"] == 3
    assert client.put("/api/settings/ai-runtime", json={"max_retries": 6}).json()["max_retries"] == 6
    assert client.get("/api/settings/ai-runtime").json()["max_retries"] == 6
    assert client.put("/api/settings/ai-runtime", json={"max_retries": 20}).status_code == 422  # 超范围拒绝


def test_重试对所有_AI_出站调用生效(monkeypatch):
    """这条锁的是本次改动的**要点**:重试原本只做在工作流 LLM 节点的 chat/completions 上,
    而设置页那句「AI 供应商…自动重试」读起来管的是全部 —— 生图、生视频、语音、向量化
    一次都不重试。现在同一个传输层被这些适配器共用,任何一处改回自己 new httpx.Client
    都会让这条红。"""
    import importlib

    from app.domain import ai_chat
    from app.core.http_retry import RetryingClient

    # **适配器不手写清单,自己走一遍目录。** 手写的话新加一家不会自动进来 —— 而"新加的那一家
    # 忘了走重试"正是这条测试要防的事,清单漏了它就等于这道闸对新代码不生效。
    # (2026-08-25 按能力重组目录时,手写清单里的路径也确实全部失效过一次。)
    import pkgutil

    import app.ai.providers.adapters as adapters_pkg

    modules = [
        name
        for _, name, is_pkg in pkgutil.walk_packages(adapters_pkg.__path__, f"{adapters_pkg.__name__}.")
        # contracts 只定义 Interface、registry 只装配,都不拥有 HTTP 传输。只扫描 Adapter
        # Implementation,再显式补上共享媒体传输 Seam 和不在 providers 下的 AI 调用方。
        if not is_pkg
    ] + [
        "app.ai.media_transfer",
        "app.domain.generation.prompt_optimizer",
        "app.domain.workflows.ai_edit",
        "app.domain.analysis.service",
        "app.domain.workflows.executors.ai",
    ]
    #: 不发 HTTP 的适配器 —— 豁免要**逐个写清楚理由**,而不是放宽判据。
    #: 放宽的话下一个真绕过重试的也会一起溜过去。
    NO_HTTP = {
        # Edge 走 edge_tts 库(它自己开 WebSocket),这个模块里没有一次 HTTP 调用可以被包起来。
        "app.ai.providers.adapters.microsoft.edge_speech",
        # 火山播客走供应商要求的有状态 WebSocket 协议；HTTP 重试客户端不适用于长连接帧流。
        "app.ai.providers.adapters.bytedance.volcano.podcast",
        # 纯二进制编解码 Module，不执行网络 I/O。
        "app.ai.providers.adapters.bytedance.volcano.podcast_protocol",
        # 火山 OpenAPI 的 AK/SK 签名:纯 HMAC 计算,请求由调用方(音乐 Adapter、音色列表)用自己的客户端发。
        "app.ai.providers.adapters.bytedance.volcano.openapi_sign",
        # 分离跑在**本机**:这几个模块起的是引擎自己那个 venv 的子进程,一次 HTTP 都不发。
        # (权重下载发生在子进程里,由 demucs / audio-separator 自己做,不经过这一层。)
        "app.ai.providers.adapters.local.local_separation",
        "app.ai.providers.adapters.local.demucs_separation",
        "app.ai.providers.adapters.local.roformer_separation",
        # 内置降噪调的是随应用带的 ffmpeg,纯本机。
        "app.ai.providers.adapters.local.ffmpeg_denoise",
        # RNNoise 也是 ffmpeg(arnndn 滤镜 + 打包的模型文件),纯本机。
        "app.ai.providers.adapters.local.rnnoise_denoise",
        # DeepFilterNet 起的是本机二进制。下载那一步在 runtime/denoise_models,走的是
        # media_transfer.download_to_path(RetryingClient),不在这个模块里。
        "app.ai.providers.adapters.local.deepfilter_denoise",
        # 同步生成接口的超时取值(几个数),请求由各家适配器自己的 RetryingClient 发。
        "app.ai.providers.adapters.shared.sync_calls",
        # OpenAI 念字走 Realtime:一条有状态的 WebSocket 对话(websockets 库),HTTP 重试客户端不适用于长连接帧流。
        "app.ai.providers.adapters.openai.speech",
        # 可灵 4.0 只拼请求体，提交和查询在 video.py 那个连接上发。
        "app.ai.providers.adapters.kuaishou.kling.v4",
    }

    #: **不自己建连接**的模块 —— 请求是拿调用方给的 client 发的,而那个 client 就是
    #: RetryingClient。豁免的理由和 NO_HTTP 不一样(那些是压根不发 HTTP),所以分开列:
    #: 判据也不同 —— 这些模块只要不 import httpx,就不可能绕开调用方给的那个 client。
    BORROWS_CLIENT = {
        # 可灵的主体库:建主体是生成流程里的一步,用的是 kling.py 已经开好的那个连接
        # (同一个 base_url、同一份 JWT 鉴权)。自己再开一个等于把鉴权逻辑抄第二遍。
        "app.ai.providers.adapters.kuaishou.kling.elements",
        # 可灵数字人与对口型:只拼请求体、挑人脸,提交和查询都在 video.py 那个连接上发。
        "app.ai.providers.adapters.kuaishou.kling.avatar",
        # 共用的轮询循环:拿各家适配器开好的那个 client 去 GET。
        "app.ai.providers.adapters.shared.polling",
        # 音频产出落盘:下载走 media_transfer.download_to_path(RetryingClient)。
        "app.ai.providers.adapters.shared.audio_files",
        # 三家只负责组装请求和解析音频，共用 shared.speech.WavSpeechAdapter._post 的 RetryingClient。
        "app.ai.providers.adapters.elevenlabs.speech",
        "app.ai.providers.adapters.minimax.speech",
        "app.ai.providers.adapters.siliconflow.speech",
    }

    #: **只加工别人抛出的 httpx 异常**的模块:要 httpx 是为了异常类型,自己不建连接、不发请求。
    #: 判据是源码里没有任何建连接 / 发请求的写法 —— 哪天它开始自己发了,这条豁免就当场失效。
    HANDLES_HTTP_ERRORS = {
        # HTTP 失败 → 带文案 key 的错误(按状态码归类、带脱敏的回包原文)。
        "app.ai.providers.adapters.shared.errors",
        # 火山方舟的失败(内容审核码)→ 人话:读调用方抛出的 httpx 异常里的回包。
        "app.ai.providers.adapters.bytedance.ark.errors",
    }
    sends = re.compile(r"httpx\.(Client|AsyncClient|get|post|put|patch|delete|request|stream)\b")

    missing = []
    for name in modules:
        if name in BORROWS_CLIENT:
            module = importlib.import_module(name)
            assert not hasattr(module, "httpx"), f"{name} 自己发 HTTP 了,豁免不再成立"
            continue
        if name in HANDLES_HTTP_ERRORS:
            module = importlib.import_module(name)
            assert not sends.search(inspect.getsource(module)), f"{name} 自己发 HTTP 了,豁免不再成立"
            continue
        if name in NO_HTTP:
            module = importlib.import_module(name)
            assert not hasattr(module, "httpx"), f"{name} 开始发 HTTP 了,豁免不再成立"
            continue
        module = importlib.import_module(name)
        uses_client = getattr(module, "RetryingClient", None) is RetryingClient
        uses_helpers = getattr(module, "http_retry", None) is not None
        # 对话类调用统一经 domain/ai_chat,而 ai_chat 自己走 http_retry —— 也算接上了。
        uses_chat = getattr(module, "chat", None) is ai_chat.chat
        if not (uses_client or uses_helpers or uses_chat):
            missing.append(name)
    assert missing == [], f"这些模块绕过了统一重试:{missing}"


def test_设置写入即时生效不必重启(monkeypatch):
    """次数存进程级状态(调用点散在十几个适配器里,不少拿不到 db 会话)。
    与出站代理同一套做法:改完立刻生效。"""
    client = fresh_client()
    client.post("/api/workspaces", json={"name": "W"})  # 拥有工作区 → 满足 ensure_instance_admin
    original = http_retry.current_max_retries()
    try:
        response = client.put("/api/settings/ai-runtime", json={"max_retries": 7})
        assert response.status_code == 200
        assert http_retry.current_max_retries() == 7
    finally:
        http_retry.set_max_retries(original)


def test_次数夹在合法区间():
    original = http_retry.current_max_retries()
    try:
        http_retry.set_max_retries(-5)
        assert http_retry.current_max_retries() == 0  # 0 = 不重试
        http_retry.set_max_retries(99)
        assert http_retry.current_max_retries() == 10
    finally:
        http_retry.set_max_retries(original)


def test_地址空着时给人话而不是_httpx_那句协议错误() -> None:
    """不拦的话拼出来的是 "/chat/completions",httpx 抛「missing an 'http://' protocol」——
    用户看到这句,完全想不到要去设置里补一个服务地址。"""
    import pytest as _pytest

    from app.core.db import SessionLocal
    from app.db.models import ProviderProfile
    from app.domain.providers import models as provider_models
    from app.domain.ai_chat import AiChatError, target_for
    from app.domain.providers.credentials import ResolvedConnection
    from tests.util import fresh_client

    client = fresh_client()
    profile_id = client.post(
        "/api/settings/providers", json={"vendor": "openai", "name": "没填地址的连接", "api_key": "k"}
    ).json()["id"]
    with SessionLocal() as db:
        provider_models.upsert(db, db.get(ProviderProfile, profile_id), "some-chat-model", source="manual")
        db.commit()
        blank = ResolvedConnection(
            id=profile_id, name="没填地址的连接", vendor="openai", base_url="", auth_type="api_key", enabled=True, api_key="k"
        )
        with _pytest.raises(AiChatError, match="服务地址"):
            target_for(db, blank, model="some-chat-model")


def test_订阅连接不报_去填服务地址_而是说清只有智能体能用() -> None:
    """OAuth 订阅连接(Kimi Code 这类)没有服务地址可填 —— 端点在 pi 的 Provider 定义里,
    后端只递身份。指人去设置里填地址是把他引向走不通的修复路径:填了也没有 api_key。"""
    import pytest as _pytest

    from app.core.db import SessionLocal
    from app.db.models import ProviderProfile
    from app.domain.providers import models as provider_models
    from app.domain.ai_chat import AiChatError, target_for
    from app.domain.providers.credentials import ResolvedConnection
    from tests.util import fresh_client

    client = fresh_client()
    profile_id = client.post(
        "/api/settings/providers", json={"vendor": "openai", "name": "订阅连接", "api_key": "k"}
    ).json()["id"]
    with SessionLocal() as db:
        provider_models.upsert(db, db.get(ProviderProfile, profile_id), "some-chat-model", source="manual")
        db.commit()
        oauth_profile = ResolvedConnection(
            id=profile_id, name="订阅连接", vendor="kimi-coding", base_url="",
            auth_type="oauth", enabled=True, oauth_credential={"access_token": "x"},
        )
        with _pytest.raises(AiChatError, match="订阅授权"):
            target_for(db, oauth_profile, model="some-chat-model")


def test_订阅连接的报错按请求方语言翻译() -> None:
    from app.core.i18n import t

    assert "订阅授权" in t("aiChat_agentOnly", "zh", name="X")
    assert "subscription" in t("aiChat_agentOnly", "en", name="X")


def test_读超时不重发付费的_POST_连不上照旧重发_GET_读超时也照旧重发(monkeypatch):
    """读超时 = 请求已经送到、对方在做。重发一次大 JSON 的对话就是再付一次全价 —— 此前最多再发 3 次。"""
    calls: list[str] = []

    def handler(request):
        calls.append(request.method)
        raise httpx.ReadTimeout("slow", request=request)

    _install(monkeypatch, handler)
    with pytest.raises(AiChatError):
        chat(_target(), [{"role": "user", "content": "hi"}], max_retries=3)
    assert calls == ["POST"], "读超时的 POST 被重发了"

    calls.clear()
    with http_retry.RetryingClient(max_retries=2) as client, pytest.raises(httpx.ReadTimeout):
        client.get("https://provider.test/models")
    assert calls == ["GET"] * 3, "幂等的 GET 读超时照旧重发"
    #: 请求根本没出门(连不上)的照旧重发 —— 见 test_gives_up_after_max_retries。


@pytest.mark.parametrize("error", [httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError])
def test_回答可能丢了_非幂等请求一次都不重发_GET照旧(monkeypatch, error):
    """读超时、读到一半连接断掉、对面没按协议回完就挂 —— 三件事都是「请求送到了,回答没到」。

    此前只挡了读超时:供应商回半截就断(`Server disconnected without sending a response`)时会再发最多 3 次,
    一次生成提交变成四次全价调用,而用户只看到一个失败。这三类都按「回答丢了」处理。
    """
    calls: list[str] = []

    def handler(request):
        calls.append(request.method)
        raise error("lost", request=request)

    _install(monkeypatch, handler)
    with pytest.raises(AiChatError):
        chat(_target(), [{"role": "user", "content": "hi"}], max_retries=3)
    assert calls == ["POST"], f"{error.__name__} 之后又发了一遍付费的 POST"

    calls.clear()
    with http_retry.RetryingClient(max_retries=2) as client, pytest.raises(error):
        client.get("https://provider.test/models")
    assert calls == ["GET"] * 3, f"幂等的 GET 遇到 {error.__name__} 照旧重发"


@pytest.mark.parametrize("error", [httpx.ConnectError, httpx.WriteError, httpx.PoolTimeout])
def test_没出门或没写全的失败_非幂等请求照旧重发(monkeypatch, error):
    """连不上(ConnectError)、没写出去(WriteError)、连接池等不到(PoolTimeout):对方没可能做过这一次,重发安全。"""
    calls: list[str] = []

    def handler(request):
        calls.append(request.method)
        raise error("boom", request=request)

    _install(monkeypatch, handler)
    with pytest.raises(error):
        http_retry.post("https://provider.test/submit", json={"x": 1}, max_retries=2)
    assert calls == ["POST"] * 3


def test_要一大份_JSON_的对话节点按_max_tokens_放宽等待_读超时只付一次(monkeypatch):
    from app.db.models import Workflow
    from app.domain.workflows.errors import WorkflowDomainError
    from app.domain.workflows.executors import ai as ai_nodes
    from tests.util import acting_as, add_provider

    client = fresh_client()
    workspace_id = client.post("/api/workspaces", json={"name": "W"}).json()["id"]
    waited: list[float] = []

    def handler(request):
        waited.append(request.extensions["timeout"]["read"])
        raise httpx.ReadTimeout("still writing", request=request)

    _install(monkeypatch, handler)
    with SessionLocal() as db:
        profile = add_provider(db, name="P", vendor="openai", base_url="https://example.test/v1", api_key="sk",
                               model="m", capability_ids=["chat"])
        workflow = Workflow(workspace_id=workspace_id, name="W", graph={"nodes": [], "edges": []})
        db.add(workflow)
        db.flush()
        with acting_as(db), pytest.raises(WorkflowDomainError):
            ai_nodes.llm(db, workflow, {"profile_id": profile.id, "prompt": "分镜", "max_tokens": "16000"})
    assert len(waited) == 1, "读超时之后又付了一次"
    assert waited[0] >= 16000 / ai_nodes.LLM_SLOW_TOKENS_PER_SECOND, "一份 16000 token 的回答,120 秒写不完"

