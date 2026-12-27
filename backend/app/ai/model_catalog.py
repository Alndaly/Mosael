"""供应商端点上的模型目录:打一次 `/models`,拿到 id 与上下文/输出上限。

**目录协议**(`protocol`,由供应商预设的 `model_catalog` 声明):OpenAI 兼容的 `GET /models` 回
`{"data": [{"id": …}]}`、Bearer 鉴权;Gemini 原生的 `GET /v1beta/models` 回 `{"models": [{"name": "models/…",
"inputTokenLimit", "outputTokenLimit", "supportedGenerationMethods"}], "nextPageToken"}`、`x-goog-api-key` 鉴权,
而且同一份清单里混着 Veo、Imagen、向量、语音这些不是对话的模型(见 ai/gemini_models)。把 AI Studio 的 Key
当 Bearer 发过去,Google 回 401「Expected OAuth 2 access token」—— 目录恒空,探活说「凭据被拒」。

ElevenLabs 使用 `xi-api-key` 和顶层数组，只收录标记为可语音合成的模型。

还有一种是**没有**(`NO_CATALOG`):例如使用账号专属部署名的服务。
去问只会拿到 404,再被界面说成「目录取不到」—— 可这不是故障，是这种协议本来就不列。这类连接使用内置候选或手动填写型号。

为什么单独成模块:这份数据有**两个消费方** —— 设置页的模型选择器,和智能体启动一轮前需要
知道的 contextWindow / maxTokens。同一个 HTTP 响应各取一次是「同一效果两条链路」的经典形态,
所以放在这里一处实现、带短 TTL 缓存(一轮对话不该为了拿元数据再打一次网络)。

**端点没给的字段一律留空,不猜。**曾经智能体侧硬编 `contextWindow: 128000`,配 8k 上下文的
本地模型时会以为还有 128k 可用,请求直到服务端才被拒。留空比编一个大数安全:调用方可以选择
一个保守回退,但没法从一个编出来的数里recover。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

import httpx

from app.ai.gemini_models import is_chat_model as is_gemini_chat_model
from app.core.http_retry import RetryingClient, auth_headers
from app.core.outbound_guard import OutboundBlocked

#: 目录变动很慢(供应商上新模型),但也不能永不刷新。
_TTL_SECONDS = 300
_FETCH_TIMEOUT = 8
#: 端点不可达时也记一笔,时长短得多。**不记的话每一次都要等满 _FETCH_TIMEOUT** ——
#: 而调用方里有"每轮对话都要问一次"的那种,于是配了个连不通的地址,每句话都先卡八秒。
#: 短是因为端点恢复了不该等五分钟才发现。
_FAILURE_TTL_SECONDS = 60
#: Gemini 的目录分页(每页上限 1000)。翻这么多页还没完说明回包不对,不再追。
_GEMINI_MAX_PAGES = 5


@dataclass(frozen=True)
class CatalogModel:
    id: str
    context_window: int | None = None
    max_output_tokens: int | None = None
    #: 单价,**`currency` / 百万 token**。端点没给就是 None(多数 OpenAI 兼容端点不报价)。
    #: 单位刻意统一成「每百万」:计价规则表里本来就有 million_* 系列,换算一次即可对上。
    input_cost: float | None = None
    output_cost: float | None = None
    cache_read_cost: float | None = None
    cache_write_cost: float | None = None
    #: 上面那几个价是什么币种。OpenRouter 与 pi 的 ModelCost 都按美元报,缺省就是它;MosaelCloud 网关报的是积分
    #: (`pricing.currency: CREDITS`)—— 不带币种的话,积分会被当成美元写进计价规则。
    currency: str = "USD"
    #: 端点给的显示名(OpenRouter、MosaelCloud 的 `name`);没给是空串,界面用 id。
    name: str = ""
    #: MosaelCloud 的任务形态;普通端点缺省是 stream。job 模型不进聊天目录。
    interaction: str = "stream"
    #: MosaelCloud 的能力声明与计量分量,供 job 客户端使用;普通端点为空。
    capability: dict = field(default_factory=dict)
    price_components: dict[str, int] = field(default_factory=dict)
    #: MosaelCloud 说这个模型收什么(ADR 0116):和内置目录同形的生成参数描述符,由 Cloud 从通道背后的工作流推出来。
    #: None = Cloud 说不上来,按「不认识的模型」处理(ADR 0015 的兜底)。
    parameters: dict | None = None


@dataclass(frozen=True)
class CatalogProblem:
    """目录**为什么没取到**。取不到时 `fetch_models` 照旧回空列表(调用方自行回退),原因另记一笔,
    给等着结果的人看 —— 设置页「添加模型」的下拉只剩寥寥几项时,用户要知道是密钥被拒、地址不对,
    还是这个端点本来就不列目录,而不是以为它只有这几个模型。

    `kind` 只有这几种:
      - `unauthorized`:401 / 403,密钥无效、过期或没权限;
      - `not_found`:404,地址不对,或端点没有实现目录接口;
      - `http_error`:其余非 2xx(`status` 带着状态码);
      - `unreachable`:连不上 / 超时;
      - `blocked`:出站检查拦下了这个地址(见 core/outbound_guard);
      - `unreadable`:回了 2xx,但回包不是一份能读的目录。
    """

    kind: str
    status: int | None = None


def _problem_of(exc: Exception) -> CatalogProblem:
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status in (401, 403):
            return CatalogProblem("unauthorized", status)
        if status == 404:
            return CatalogProblem("not_found", status)
        return CatalogProblem("http_error", status)
    if isinstance(exc, OutboundBlocked):
        return CatalogProblem("blocked")
    if isinstance(exc, httpx.TransportError):
        return CatalogProblem("unreachable")
    return CatalogProblem("unreadable")


#: 缓存键:(端点, 钥匙, 说哪种话)。同一个地址按两种说法问出来的是两份目录,不能互相顶替。
_CacheKey = tuple[str, str, str]
#: (取到的时刻, 模型, 这次是不是取成功了)。第三项决定用哪个 TTL —— 失败也要记,
#: 否则连不通的端点会被反复重试。
#: 值是 (取的时刻, 目录, 没取到的原因);原因为 None 就是取到了。
_cache: dict[_CacheKey, tuple[float, list[CatalogModel], CatalogProblem | None]] = {}
_cache_lock = threading.Lock()
#: 正在后台刷新的键。去重用:同一个端点没必要同时有十个线程去问。
_refreshing: set[_CacheKey] = set()


#: 这家的协议里没有列模型的接口:不问、不缓存、也就没有「取不到」可说(见模块说明)。
NO_CATALOG = "none"


def catalog_headers(protocol: str, api_key: str | None) -> dict[str, str]:
    """问目录(以及探活)时带的鉴权头。空钥匙一律不发头(见 core/http_retry.auth_headers)。"""
    if protocol == "elevenlabs":
        key = (api_key or "").strip()
        return {"xi-api-key": key} if key else {}
    if protocol == "gemini":
        key = (api_key or "").strip()
        return {"x-goog-api-key": key} if key else {}
    return auth_headers(api_key)


def _positive_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _per_million(value: object) -> float | None:
    """OpenRouter 一类端点在 `pricing` 里给的是**每 token** 的美元价,而且是字符串。

    换算成每百万,和计价规则表的 million_* 单位对齐。负数/非数字/空串一律当没给。
    """
    if isinstance(value, bool) or value is None:
        return None
    try:
        amount = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return amount * 1_000_000 if amount >= 0 else None


def parse_openai_catalog(rows: object) -> list[CatalogModel]:
    """OpenAI 兼容 `/models` 回包里的 `data` → 目录。MosaelCloud 的连接取自己的目录时也用这一份(见 domain/cloud_connection)。"""
    if not isinstance(rows, list):
        return []
    models: dict[str, CatalogModel] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        model_id = str(row.get("id") or "").strip()
        if not model_id or model_id in models:
            continue
        pricing = row.get("pricing") if isinstance(row.get("pricing"), dict) else {}
        models[model_id] = CatalogModel(
            id=model_id,
            # 字段名各家不一:OpenRouter 用 context_length,部分网关用 context_window,vLLM(以及照它写的
            # SGLang)用 max_model_len —— 那是服务端**真正按它拒请求**的长度(--max-model-len),不是模型
            # 训练时的上限,所以可以直接当窗口用。本机端点里只有它说得出这个数:Ollama 与 LM Studio 的 /v1/models
            # 只给 id;llama.cpp 给的 meta.n_ctx_train 是训练窗口,服务实际开的 -c 可以小得多,不收(宁可报小)。
            context_window=_positive_int(
                row.get("context_length") or row.get("context_window") or row.get("max_model_len")
            ),
            max_output_tokens=_positive_int(row.get("max_output_tokens") or row.get("max_tokens")),
            input_cost=_per_million(pricing.get("prompt")),
            output_cost=_per_million(pricing.get("completion")),
            cache_read_cost=_per_million(pricing.get("input_cache_read")),
            cache_write_cost=_per_million(pricing.get("input_cache_write")),
            currency=str(pricing.get("currency") or "USD").strip().upper()[:8] or "USD",
            name=str(row.get("name") or "").strip()[:160],
            interaction=str(row.get("interaction") or "stream"),
            capability=row.get("capability") if isinstance(row.get("capability"), dict) else {},
            price_components={
                str(key): int(value)
                for key, value in (pricing.get("components") or {}).items()
                if isinstance(value, int) and not isinstance(value, bool)
            } if isinstance(pricing.get("components"), dict) else {},
            parameters=row.get("parameters") if isinstance(row.get("parameters"), dict) else None,
        )
    return [models[key] for key in sorted(models)]


def _parse_gemini(rows: list) -> list[CatalogModel]:
    """Gemini 原生目录里的**对话**模型。

    两道筛:支持 `generateContent`(Imagen 的 predict、实时模型的 bidiGenerateContent 都不算),且名字是对话模型
    (`ai/gemini_models.is_chat_model` —— 出图、念字、转写这些也支持 generateContent)。`inputTokenLimit` 就是
    服务端按它拒请求的输入上限,当窗口用。
    """
    models: dict[str, CatalogModel] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        model_id = str(row.get("name") or "").strip().removeprefix("models/")
        methods = row.get("supportedGenerationMethods")
        if not model_id or model_id in models or not isinstance(methods, list):
            continue
        if "generateContent" not in methods or not is_gemini_chat_model(model_id):
            continue
        models[model_id] = CatalogModel(
            id=model_id,
            context_window=_positive_int(row.get("inputTokenLimit")),
            max_output_tokens=_positive_int(row.get("outputTokenLimit")),
        )
    return [models[key] for key in sorted(models)]


def _fetch_gemini(base: str, api_key: str) -> list[CatalogModel]:
    rows: list = []
    page_token = ""
    for _ in range(_GEMINI_MAX_PAGES):
        params: dict[str, str | int] = {"pageSize": 1000}
        if page_token:
            params["pageToken"] = page_token
        with RetryingClient(timeout=_FETCH_TIMEOUT, max_retries=0) as client:
            resp = client.get(f"{base}/models", headers=catalog_headers("gemini", api_key), params=params)
        resp.raise_for_status()
        body = resp.json()
        rows.extend(body.get("models") or [])
        page_token = str(body.get("nextPageToken") or "")
        if not page_token:
            break
    return _parse_gemini(rows)


def fetch_models(
    base_url: str, api_key: str, *, protocol: str = "openai", use_cache: bool = True
) -> list[CatalogModel]:
    """列出该端点的模型。**取不到时返回空列表** —— 调用方自行决定回退。"""
    base = (base_url or "").rstrip("/")
    if not base or protocol == NO_CATALOG:
        return []
    key = (base, api_key or "", protocol)
    if use_cache:
        fresh = _fresh(key)
        if fresh is not None:
            return fresh
    try:
        if protocol == "gemini":
            models = _fetch_gemini(base, api_key)
        else:
            #: 连接里填的地址:过出站检查(core/outbound_guard);本机端点永远直连,不被送进代理。
            with RetryingClient(timeout=_FETCH_TIMEOUT, max_retries=0) as client:
                resp = client.get(f"{base}/models", headers=catalog_headers(protocol, api_key))
            resp.raise_for_status()
            payload = resp.json()
            if protocol == "elevenlabs":
                # ElevenLabs 返回顶层数组，声音转换、转写等型号不能作为 TTS 候选。
                if not isinstance(payload, list):
                    raise ValueError("Expected an ElevenLabs model list")
                models = [
                    CatalogModel(id=row["model_id"].strip())
                    for row in payload
                    if isinstance(row, dict) and row.get("can_do_text_to_speech") is True
                    and isinstance(row.get("model_id"), str) and row["model_id"].strip()
                ]
            else:
                models = parse_openai_catalog(payload.get("data"))
    except Exception as exc:  # noqa: BLE001 - 端点不可达/不实现 /models 都只是「没有目录」,不是错误;原因记下来给界面说
        with _cache_lock:
            _cache[key] = (time.monotonic(), [], _problem_of(exc))
        return []
    with _cache_lock:
        _cache[key] = (time.monotonic(), models, None)
    return models


def catalog_problem(base_url: str, api_key: str, *, protocol: str = "openai") -> CatalogProblem | None:
    """这个端点上一次取目录**为什么没取到**;取到了、还没取过、或没填地址都是 None。只看缓存,不发请求 ——
    调用方先 `fetch_models` 一次(设置页本来就要),再来问原因。"""
    base = (base_url or "").rstrip("/")
    if not base or protocol == NO_CATALOG:
        return None
    with _cache_lock:
        hit = _cache.get((base, api_key or "", protocol))
    return hit[2] if hit is not None else None


def _fresh(key: _CacheKey) -> list[CatalogModel] | None:
    """缓存里还没过期的那份;没有就 None。失败记录的有效期短得多(见 _FAILURE_TTL_SECONDS)。"""
    with _cache_lock:
        hit = _cache.get(key)
    if hit is None:
        return None
    stamped, models, problem = hit
    ttl = _TTL_SECONDS if problem is None else _FAILURE_TTL_SECONDS
    return models if time.monotonic() - stamped < ttl else None


def cached_models(
    base_url: str, api_key: str, *, protocol: str = "openai"
) -> list[CatalogModel] | None:
    """**只看缓存,绝不在调用方线程里发请求**;缺了就在后台去取,并返回 None。

    `None` 和 `[]` 是两回事:`[]` 是「问过了,这个端点没列出模型」,`None` 是「还没问到」。
    调用方据此选保守回退,而不是把"不知道"当成"没有"。

    给的是**对话启动**这类路径用的:那里要的只是上下文窗口这种可选元数据(端点没列出来时
    本来就留空由下游回退),而一次问不通的目录请求要等满 _FETCH_TIMEOUT —— 让每一句话都先
    卡八秒去拿一个可有可无的数,不值当。设置页的模型选择器仍然用 `fetch_models`:
    那里用户正等着结果,阻塞才是对的。
    """
    base = (base_url or "").rstrip("/")
    if not base or protocol == NO_CATALOG:
        return []
    key = (base, api_key or "", protocol)
    fresh = _fresh(key)
    if fresh is not None:
        return fresh
    _refresh_soon(key)
    return None


def _refresh_soon(key: _CacheKey) -> None:
    """在后台把这个端点的目录取回来。同一个键同时只有一个在跑。"""
    with _cache_lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    def run() -> None:
        try:
            fetch_models(key[0], key[1], protocol=key[2], use_cache=False)
        except Exception:  # noqa: BLE001 — 后台刷新失败只是"还是没有目录"
            pass
        finally:
            with _cache_lock:
                _refreshing.discard(key)

    threading.Thread(target=run, daemon=True, name="model-catalog-refresh").start()


def cached_model(
    base_url: str, api_key: str, model_id: str, *, protocol: str = "openai"
) -> CatalogModel | None:
    """目录里这一个模型的元数据。取不到(还没问到 / 端点没列出它)一律 None ——
    自定义名、私有部署、别名模型都很常见,那不是错误。"""
    target = (model_id or "").strip()
    if not target:
        return None
    models = cached_models(base_url, api_key, protocol=protocol)
    if not models:
        return None
    return next((m for m in models if m.id == target), None)


def clear_cache() -> None:
    """测试用;生产不需要 —— TTL 到了自然刷新。"""
    with _cache_lock:
        _cache.clear()
        _refreshing.clear()
