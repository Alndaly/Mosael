"""翻译是一项**宿主能力**(ADR 0032 第三步),两个内置提供方加上插件:

- `builtin:google`:Google 免费(非官方)端点 —— 不要密钥,字幕过一遍够用,但逐句直译、不看上下文;没定默认时用它;
- `builtin:chat`:用户连接上的对话模型 —— 慢、要花钱,但读的是整句。可以带「哪条连接 / 哪个模型」两个参数
  (工作流节点、画板里的那两格),不带就用第一条可用的对话连接;
- 认领 `translation` 的插件连接:协议是一批句子进、同样条数的译文出(见 translate_many)。

挑哪一家走能力表那一份挑法(`capabilities.pick`),所以工作流翻译节点、剪辑页字幕翻译、配音流水线拿到的是同一组
选择。此前是 `engine: google | ai` 写死在节点、接口的正则和字幕面板里,插件插不进来。
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
import time
from typing import Literal

import httpx

from app.core.i18n import LocalizedError, tr, fragment
from app.domain import capabilities
from app.domain.capabilities import Builtin, Capability, CapabilityUnavailable, Provider, Use, register_use
from mosael_formats.plugin_manifest import TRANSLATION
from app.core.usage_scope import run_in_scope
from app.domain.ai_chat import AiChatError, ChatTarget, chat, target_for
from app.core import http_retry
from app.domain.billing.usage import BillableCall, billable, once
from app.domain.permissions import ensure_workspace_member
from app.domain.plugins import tools as plugins_tools
from app.domain.plugins.errors import PluginDomainError
from app.domain.plugins.runtime import PluginRuntimeError
from app.domain.providers import credentials as provider_credentials, selection as providers_selection
from app.domain.providers.chat_connection import default_chat_connection, runner_choice
from app.domain.providers.models import models_for_capability

logger = logging.getLogger(__name__)

#: 调用方在哪条执行通道上(见 ai_chat.target_for 的 surface)。
ChatSurface = Literal["direct", "automation"]

_GOOGLE_URL = "https://translate.googleapis.com/translate_a/single"
_TIMEOUT = 30
#: 连接超时单独收紧。Google 免费端点在部分网络里是个黑洞:域名解析得出、TCP 却不回,要等满
#: 整档超时才报错 —— 一条字幕轨的第一句就能让界面静默一分钟,用户只看到「翻译中 0/N」。
#: 连不上和答得慢是两件事:连上之后仍在传的那一段照旧按 _TIMEOUT / _TIMEOUT * 2 等。
_CONNECT_TIMEOUT = 10
# AI 供应商的字幕请求有限并发；Google 免费端点走下面的单通道节流。
_MAX_PARALLEL = 8
#: 并发翻译时,多久问一次调用方「还要不要」。
_STOP_POLL_SECONDS = 0.5
# 免费端点会按客户端标识、出口或突发频率拒绝请求。请求本身通常比这个间隔慢，但本地代理
# 命中快速链路时仍要把起始时间摊开；它不是供应商 API，不能把并发当成稳定能力。
_GOOGLE_MIN_INTERVAL_SECONDS = 0.35
#: 批量里一句撞上 Google 的 5xx,同一句最多再试这么多次(退避见 http_retry.backoff_seconds)。
#: 免费端点偶发 500 / 503 是常态;此前批量路径一次都不重试,一整条几百句的字幕轨被一句瞬时的 500 整批打回。
_GOOGLE_SERVER_ERROR_RETRIES = 3

# Target languages surfaced in the UI (google codes; the AI path takes the same codes as hints).
LANGUAGES: tuple[tuple[str, str], ...] = (
    ("en", "English"),
    ("zh-CN", "简体中文"),
    ("zh-TW", "繁體中文"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("fr", "Français"),
    ("de", "Deutsch"),
    ("es", "Español"),
    ("ru", "Русский"),
)
_LANG_NAMES = dict(LANGUAGES)


class TranslateError(LocalizedError, RuntimeError):
    """带 key 的错误。

    领域里不拼句子 —— 存 key + 参数,出口(路由)按请求方语言翻。上游 AiChatError 用
    `TranslateError.relay` 转述,**带着它的 key 和参数** —— 此前是 `TranslateError(str(exc))`,
    上游那句话在转述那一刻就翻成了缺省语言的字。
    """


class TranslationStopped(TranslateError):
    """调用方说这一批不要了(见 translate_many 的 `stop`)。不是翻译出了错 —— 调用方据此按「在停」处理。"""


class TranslateProviderUnavailable(CapabilityUnavailable, TranslateError):
    """挑不出能用的翻译实现。仍是 TranslateError —— 翻译的调用方照样接得住。"""


GOOGLE = "builtin:google"
CHAT = "builtin:chat"


def _chat_ready(db, owner_user_id: str | None) -> tuple[str, ...]:
    """对话模型那一家要**这个人**有一个启用着的对话模型 —— 钥匙归人。此前只看「有没有随便一条启用的连接」,
    只接了生图连接的人也算齐了。用哪一个(点名的,或他的默认)到翻译时再解析(resolve_ai_chat_target)。"""

    #: 没有主人(系统任务、单元测试)就没有「他的连接」—— 连接归人。
    if db is None or not owner_user_id:
        return (tr("translateHint_noChatConnection"),)
    for model in models_for_capability(db, "chat", user_id=owner_user_id, surface="automation"):
        if provider_credentials.resolve_connection(db, model.profile, owner_user_id) is not None:
            return ()
    return (tr("translateHint_noChatConnection"),)


def _default_chat_ready(db, owner_user_id: str | None) -> tuple[str, ...]:
    """设置页用于普通字幕翻译。按实际直连路径检查选中的默认模型，不提交请求。"""
    if db is None or not owner_user_id:
        return (tr("translateHint_noChatConnection"),)
    try:
        resolve_ai_chat_target(db, None, owner_user_id)
    except TranslateError as exc:
        return (str(exc),)
    return ()

CAPABILITY = Capability(
    name=TRANSLATION,
    label_key="capability_translation",
    description_key="capability_translation_desc",
    error=TranslateProviderUnavailable,
    unknown_key="translateErr_unknownProvider",
    #: 一家能用的都没有时换一句:下一步是「去接一个」,不是「换成其中一家」。
    unknown_none_key="translateErr_unknownProviderNone",
    incomplete_key="translateErr_providerNotReady",
    builtins=(
        Builtin(id=GOOGLE, name_key="translateEngine_google"),
        #: 要花钱,不替他自动挑;定成默认或点名才用。
        Builtin(id=CHAT, name_key="translateEngine_chat", ready=_chat_ready, automatic=False,
                default_ready=_default_chat_ready),
    ),
    #: 文字交给插件(多半是云端、多半计费)必须是他自己定过的。
    auto_single=False,
    #: ADR 0032 之前写出去的老 id(老工作流、老画板、智能体工具参数、第三方客户端):`google` / `ai`。
    #: 改名之后它们仍在路上 —— 在一个地方按别名认回来(见 capabilities.canonical_id),不在每个调用点
    #: 各认一遍,更不把旧 id 注册成第二家引擎(下拉里会出现两个同一家的选项)。
    aliases=(("google", GOOGLE), ("ai", CHAT)),
)


def register_uses() -> None:
    """宿主界面上用到翻译的入口(ADR 0032 §4)。工作流节点由注册表现扫。"""

    register_use(Use(TRANSLATION, "app", fragment("capUse_subtitleTranslate")))
    register_use(Use(TRANSLATION, "agent", fragment("capUse_agentTool", tool="translate_text")))


def language_label(code: str) -> str:
    return _LANG_NAMES.get(code, code)


def same_language(source: str, target: str, *, spoken: bool = False) -> bool:
    """识别出的原文语言(转写给的,`zh`、`en`、`ja`……)和目标语言(`zh-CN`、`en`……)是不是同一种。

    主语言相同就算同一种;中文另看简繁 —— 简体原文译成繁体(`zh` → `zh-TW`)是一次真的转换,**只做字幕时**不拦。
    `spoken`:译文是要念出来的(译配)。简繁念出来是同一种话,换一遍字再逐句配音,配出来的和原声说的一样 ——
    白花翻译和配音的钱,所以算同一种。
    认不出原文语言(空串)就不算,不拦。
    """
    def norm(code: str) -> str:
        return str(code or "").strip().lower().replace("_", "-")

    def traditional(code: str) -> bool:
        return any(tag in code.split("-") for tag in ("tw", "hk", "mo", "hant"))

    src, dst = norm(source), norm(target)
    if not src or not dst:
        return False
    if src.split("-")[0] != dst.split("-")[0]:
        return False
    return spoken or src.split("-")[0] != "zh" or traditional(src) == traditional(dst)


def resolve_ai_chat_target(
    db, profile_id: str | None, user_id: str | None, model: str = "", *, surface: ChatSurface = "direct"
) -> ChatTarget:
    """`surface` 是调用方所在的执行通道(见 ai_chat.target_for):工作流节点是 automation ——
    订阅授权的连接经网关可用,和 LLM 节点一样;界面上的翻译接口是 direct。"""

    #: 钉着的是别人的连接(别的成员建的图):换成他自己的默认,见 runner_choice。
    profile_id, model, pinned_by_other = runner_choice(db, profile_id, model, user_id=user_id)
    #: 没点名连接:他的默认对话模型所在的那条(和 LLM 节点同一个挑法,见 default_chat_connection)。此前是
    #: 最早建的那条启用连接 —— 不管它会不会对话,官方译配模板又没写连接,于是翻译跑到了一条生图连接上。
    profile = (
        providers_selection.find_enabled_connection(db, "", profile_id, owner_user_id=user_id)
        if profile_id
        else default_chat_connection(db, owner_user_id=user_id, surface=surface)
    )
    if profile is None or not profile.enabled:
        raise TranslateError("translateErr_pinnedNotYours" if pinned_by_other else "translateErr_noProvider")
    resolved = provider_credentials.resolve_connection(db, profile, user_id)
    if resolved is None:
        raise TranslateError("translateErr_noCredential", name=profile.name)
    try:
        # model 留空 = 按这条连接的 chat 能力解析(target_for 自己做)。给了就用给的那个:
        # 一条连接上常常有好几个模型,而"用哪个模型翻译"和"用哪条连接"是两个问题。
        return target_for(db, resolved, model=model, surface=surface)
    except AiChatError as exc:
        raise TranslateError.relay(exc) from exc


def ai_translate_with(
    chat_target: ChatTarget,
    text: str,
    target: str,
    client: httpx.Client | None = None,
    call: BillableCall | None = None,
) -> str:
    if not text.strip():
        return ""
    prompt = (
        f"Translate the following text into {language_label(target)} ({target}). "
        f"Output only the translation, no explanations or quotes.\n\n{text}"
    )
    try:
        return chat(
            chat_target,
            [{"role": "user", "content": prompt}],
            temperature=0.2,
            timeout=_TIMEOUT * 2,
            client=client,
            call=call,
            label="AI 翻译",
        ).strip()
    except AiChatError as exc:
        raise TranslateError.relay(exc) from exc


def translate(
    db,
    text: str,
    target: str,
    *,
    user_id: str | None,
    engine: str = "",
    profile_id: str | None = None,
    model: str = "",
    surface: ChatSurface = "direct",
) -> str:
    """翻一句。`engine` 是提供方 id,空 = 按这个人的默认;`profile_id` / `model` 只对 `builtin:chat` 有意义。

    **AI 那条就是只有一句的批量。** 此前它另有一份 `ai_translate`:解析目标、调 chat —— 唯独
    没带记账,于是工作流翻译节点的每一次 AI 调用在账上都是隐身的,而批量那条一直记着。
    同一件事两份实现,漏的那一份不会报错。现在记账、连接解析只在 translate_many 里。
    """
    return translate_many(
        db, [text], target, user_id=user_id, engine=engine, profile_id=profile_id, model=model, surface=surface
    )[0]


def _timeout(read: float) -> httpx.Timeout:
    """读/写/池按调用点给,连接单独收紧(见 _CONNECT_TIMEOUT)。"""
    return httpx.Timeout(read, connect=_CONNECT_TIMEOUT)


def google_translate(text: str, target: str, source: str = "auto", client: httpx.Client | None = None) -> str:
    """Free Google translate. Returns the translation, or "" for empty input.

    **没给 client 时自己开一个会重试的。** 批量那条路(`translate_many`)一直用
    `RetryingClient`,而逐句那条(工作流的翻译节点,一句一次调用)走的是裸 `httpx.get` ——
    于是同一个 429,在批量里退避重试、在节点里当场失败。设置页那句「连接断开/超时/限流时
    自动重试」管的是所有 AI 调用,这里漏了一条缝。免费端点按 IP 限流,而一条字幕轨就是
    几十上百次调用,正好是最需要重试的地方。
    """
    if not text.strip():
        return ""
    own = client is None
    http = client or http_retry.RetryingClient(timeout=_timeout(_TIMEOUT))
    try:
        response = http.get(
            _GOOGLE_URL,
            # `gtx` 是旧的匿名客户端标识。2026-09 起，Google 会跨多个出口统一把它打到
            # Sorry/429，而同一请求用 Chrome 字典客户端仍正常返回；不要再把这种响应误判成
            # 某一个代理 IP 被封。
            params={"client": "dict-chrome-ex", "sl": source, "tl": target, "dt": "t", "q": text},
        )
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPStatusError as exc:
        # **不要把 exc 原样拼进去。** httpx 的这句话带着完整 URL,而 URL 里是整段被百分号
        # 编码的原文 —— 真机上用户看到的是一屏 %E5%B7%A5%E4%BD%9C,错误本身淹在里面。
        status = exc.response.status_code
        if status == 429:
            raise TranslateError("translateErr_googleRateLimited") from exc
        raise TranslateError("translateErr_googleHttp", status=status) from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise TranslateError("translateErr_googleUnreachable", reason=type(exc).__name__) from exc
    finally:
        if own:
            http.close()
    # data[0] = list of [translated_segment, original_segment, ...]; join the translated parts.
    segments = data[0] if isinstance(data, list) and data else []
    return "".join(seg[0] for seg in segments if isinstance(seg, list) and seg and seg[0])


def _google_cue(text: str, target: str, client: httpx.Client) -> str:
    """批量里的一句 Google 免费翻译:服务器那边偶发的 5xx 退避重试,429 不重试。

    两种状态说的是两件事:5xx 是 Google 自己那一下没答好,同一句过一会儿再问通常就好了;429 是「你问得太多」,
    再问只会让出口在 ``Sorry / unusual traffic`` 里陷得更深 —— 所以它照旧立刻停下,整批报限流。
    重试串行地发生在这一句上,不打乱批量的节流节奏。
    """
    for attempt in range(_GOOGLE_SERVER_ERROR_RETRIES + 1):
        try:
            return google_translate(text, target, client=client)
        except TranslateError as error:
            status = error.params.get("status") if error.key == "translateErr_googleHttp" else None
            if not isinstance(status, int) or status < 500 or attempt == _GOOGLE_SERVER_ERROR_RETRIES:
                raise
            logger.info("google translate answered %s; retrying the cue (attempt %d)", status, attempt + 1)
            time.sleep(http_retry.backoff_seconds(attempt))
    raise AssertionError("unreachable: the last attempt always returns or raises")


def translate_many(
    db,
    texts: list[str],
    target: str,
    *,
    user_id: str | None,
    engine: str = "",
    profile_id: str | None = None,
    model: str = "",
    surface: ChatSurface = "direct",
    stop: Callable[[], bool] | None = None,
) -> list[str]:
    """Translate a batch, running the round-trips concurrently.

    `stop`:调用方「这一批还要不要」的判据(工作流:这一轮在停 —— 取消了,或同一张图里别的节点失败了)。
    在**调用方的线程**里问(它的上下文才看得到停的信号),说停就不再起新的句子,抛 TranslationStopped。

    AI 供应商的各句调用可以并行。Google 免费端点则必须串行并限制请求起始频率：它会按客户
    端标识、出口或突发流量拒绝请求，8 路并发可能把本来可用的路径打进
    ``Sorry / unusual traffic``，随后连单请求都会持续 429。

    Two things are deliberately done before the pool starts: the chat target is resolved from the DB
    (a Session is single-threaded), and one httpx.Client is created so the batch shares
    connections instead of repeating the TLS handshake per cue.
    """
    if not texts:
        return []
    provider = capabilities.pick(db, user_id, CAPABILITY, engine or None)
    indexed = [(i, text) for i, text in enumerate(texts) if text.strip()]
    results = [""] * len(texts)
    if not indexed:
        return results
    if not provider.builtin:
        for (index, _text), translated in zip(indexed, _plugin_translate(db, provider, [text for _i, text in indexed], target),
                                              strict=True):
            results[index] = translated
        return results
    chat_target = resolve_ai_chat_target(db, profile_id, user_id, model, surface=surface) if provider.id == CHAT else None

    workers = min(_MAX_PARALLEL, len(indexed))

    def run(translate_one) -> None:
        """一条失败整批就失败(调用方本来就是整批应用的),而且**剩下还没开始的句子不再翻**。

        此前用 pool.map:第一条异常要等消费到它才抛,而线程池收尾时会把已经排进去的每一句都跑完 ——
        一句失败了,其余几百句照样一句句付费翻完、再一起扔掉。现在一有句子失败、或者调用方说停,就把还没开始的
        撤掉;已经在跑的(至多 `workers` 句)跑完为止。
        """
        # run_in_scope:contextvars 不会自动跨进工作线程,而记账归属就在里面。
        #
        # **只把当前窗口内的句子放进线程池**,不再一次 submit 全部:此前一次提交几百句,
        # 第一句失败时排队中的句子仍会被空闲下来的 worker 领走,测试里出现「失败之后又翻了 17 句」。
        # 窗口始终不超过 workers;失败或说停之后不再补下一句。
        with ThreadPoolExecutor(max_workers=workers) as pool:
            iterator = iter(indexed)
            futures: list[Future] = []
            pending: set[Future] = set()

            def submit_next() -> bool:
                try:
                    item = next(iterator)
                except StopIteration:
                    return False
                one = pool.submit(run_in_scope(translate_one), item)
                futures.append(one)
                pending.add(one)
                return True

            for _ in range(workers):
                if not submit_next():
                    break
            stopped = False
            while pending:
                done, pending = wait(pending, timeout=_STOP_POLL_SECONDS, return_when=FIRST_EXCEPTION)
                if any(not one.cancelled() and one.exception() is not None for one in done):
                    break
                if stop is not None and stop():
                    stopped = True
                    break
                for _ in done:
                    if not submit_next():
                        break
            for one in pending:
                one.cancel()
        #: 按句子的顺序报第一条真的失败;撤掉的那些不算。
        for one in futures:
            if not one.cancelled() and one.exception() is not None:
                raise one.exception()  # type: ignore[misc]
        if stopped:
            raise TranslationStopped("translateErr_stopped")
        for one in futures:
            index, translated = one.result()
            results[index] = translated

    if chat_target is None:  # google:免费端点,不产生供应商用量,不开记账
        # 429 后立刻停：通用 RetryingClient 的指数重试适合有正式配额的供应商 API，但 Google
        # 免费端点会把同一出口的并发重试视为更多异常流量。共享连接仍保留，省掉逐句 TLS 握手。
        with http_retry.RetryingClient(timeout=_timeout(_TIMEOUT * 2), max_retries=0) as client:
            last_started = 0.0
            for index, text in indexed:
                pause = _GOOGLE_MIN_INTERVAL_SECONDS - (time.monotonic() - last_started)
                if pause > 0:
                    time.sleep(pause)
                last_started = time.monotonic()
                results[index] = _google_cue(text, target, client)
        return results

    # AI 供应商是有正式配额的 API，保留并发与通用重试策略。
    # 共享连接只对直连有意义:订阅授权走网关(sidecar),没有调用方 HTTP 连接可复用。
    with http_retry.RetryingClient(timeout=_timeout(_TIMEOUT * 2)) as client:
        shared = None if chat_target.execution_surface == "gateway" else client
        # 整批记**一条**账:一条字幕轨几百句,逐句记会把 Token 图淹掉,而用户想知道的是
        # "这次翻译花了多少"。
        with billable(db, user_id=user_id, capability="chat", operation="translate_batch",
                      idempotency_key=once("translate_batch")) as call:
            run(lambda item: (item[0], ai_translate_with(chat_target, item[1], target, client=shared, call=call)))
    return results


def _plugin_translate(db, provider: Provider, texts: list[str], target: str) -> list[str]:
    """认领 `translation` 的插件连接:入 `{"texts": [...], "target": 语言代码, "source": "auto"}`,
    出 `{"texts": [...]}`,条数和顺序都得对得上 —— 对不上整批作废,不把错位的译文写进字幕轨。"""

    translated: list[str] = []

    def collect(output: dict, _scratch) -> dict:
        got = output.get("texts")
        if not isinstance(got, list) or len(got) != len(texts) or not all(isinstance(one, str) for one in got):
            raise TranslateError("translateErr_pluginBadOutput", plugin=provider.name, expected=len(texts),
                                 got=len(got) if isinstance(got, list) else 0)
        translated.extend(got)
        return {"texts": len(got)}

    try:
        plugins_tools.invoke_host(db, provider.id, TRANSLATION, {"texts": texts, "target": target, "source": "auto"}, collect=collect, record=True)
    except (PluginDomainError, PluginRuntimeError) as exc:
        raise TranslateError("translateErr_pluginFailed", plugin=provider.name, detail=str(exc)[:500]) from exc
    return translated


def translate_for_member(
    db,
    user,
    workspace_id: str,
    texts: list[str],
    target: str,
    *,
    engine: str = "",
    profile_id: str | None = None,
) -> list[str]:
    """在某个工作区里翻一批文字(POST /api/translate 与智能体的 translate_text 共用)。

    闸是「是这个工作区的人」而不是「能访问」:翻译不改工作区的任何数据,查看者也该能用。过闸的同时
    把工作区绑进上下文,AI 翻译的用量据此归属。用量记账跟着调用方的事务走,调用方负责提交。
    """
    ensure_workspace_member(db, user, workspace_id)
    return translate_many(db, list(texts), target, user_id=user.id, engine=engine, profile_id=profile_id)
