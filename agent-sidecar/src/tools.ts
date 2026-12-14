/**
 * Mosael tools as pi AgentTools — generated entirely from the backend registry.
 *
 * pi has no MCP, so tools come from GET /api/agent/tools (the manifest derived from
 * backend/app/agent_tools, the single tool registry) and execute via POST /api/agent/tools/{name}.
 * There is no hand-written second list any more: the seven tools that used to live here in
 * source (read-only trio + confirmation-gated quartet) drifted from the registry once and
 * silently cost the agent nineteen tools — see backend/app/api/routes/agent_tools.py.
 *
 * Confirmation-gated tools are not special-cased by name: the manifest marks them with
 * `confirmation: true`, and any such tool gets the same generic wrapper — invoke (creates the
 * pending card), then block-poll /api/confirmations/{id} until the user resolves it, so the
 * model receives the executed result rather than a pending stub.
 *
 * `awaits_answer: true` (ask_user) is the same shape pointed at the question card, with one
 * difference that matters: a confirmation that times out means the action never happened —
 * **unless the card had already reached `approved`** (the user said yes and the backend claimed
 * it, see `_claim`), in which case nobody knows whether it ran: that case says so and never
 * reports "did not execute" (see CARD_EXECUTION_UNKNOWN). A question that times out only means
 * the user has not got to it yet — the answer still reaches the conversation later — so that one
 * returns "pending" and lets the model carry on instead of reporting a failure and asking all
 * over again.
 */
import type { AgentTool, AgentToolResult } from "@earendil-works/pi-agent-core";

import { log } from "./protocol.js";
import { CAPABILITY_ENTRY_NAMES, CAPABILITY_SEARCH, RUN_CAPABILITY, RUN_READ_CAPABILITY } from "./capabilityCalls.js";
import { withToolHooks, type FireHook, type HookVerdict, type ToolHookMoment } from "./hooks.js";
import { spillLargeResults, type SpilledResult, type StoreResult } from "./spill.js";

/**
 * 一次调用等后端的时限。
 *
 * 不设的话生效的是 undici 的默认 headersTimeout(300s),而它抛出来的是一句 `fetch failed`。
 * 真机上模型读到这句话得出的结论是「可能是临时网络问题,我重试一次」—— 然后第二次撞进同一
 * 堵墙。后端就在回环地址上,这里几乎不可能是网络;把这一点说清楚,重试才不会被当成办法。
 *
 * 180s 的来历:最长的**合法**单次调用是 sleep(封顶 60s,见 backend/app/agent_tools/conversation.SLEEP_CAP_SECONDS),
 * 浏览器等待默认 15s。留足余量,同时**必须低于** undici 的 300s —— 要由我们先超时,否则抛
 * 出来的还是那句没有信息的 fetch failed。
 */
const TOOL_CALL_TIMEOUT_MS = 180_000;

/** 这些工具不进主工具表;由 capability_search 找到、run_capability 执行(Computer Use 的三个工具常驻主表,ADR 0123)。 */
const ON_DEMAND_PREFIXES = ["browser_"];

/**
 * 一张卡最多等多久(人走开了,这一轮不能无限期挂着)。
 *
 * 此前它得压在后端整轮时限(TURN_TIMEOUT_SECONDS,600s)底下,由 contracts/shared-constants.json 的 budgets 钉着 ——
 * 可那只管得住**一张**卡:一轮先干两分钟活再开卡,卡还没等到点,整轮先被判超时,卡留在那里还能批。现在等人的
 * 时间不算进整轮时限(等的时候发 `awaiting_user`,后端停表),这个数只回答「人最多让它等多久」;到点了这张卡当场作废
 * (`expireCard`),不会再有「模型以为没做、卡却被批了」的事。
 */
const CARD_WAIT_CEILING_MS = 590_000;

/** 把这一轮的取消信号和调用时限合成一个:停止这一轮时,在飞的 HTTP 也要真的断掉。 */
function deadline(signal: AbortSignal | undefined, ms: number): AbortSignal {
  const limit = AbortSignal.timeout(ms);
  return signal ? AbortSignal.any([signal, limit]) : limit;
}

/**
 * 发一次请求,并且**把失败说清楚**。
 *
 * `fetch failed` 是 undici 把一切传输层问题压成的一句话:超时、连接被拒、进程没了,读起来
 * 完全一样。模型拿它没有任何可依据的下一步,于是只会重试。这里把三件事分开说。
 */
async function request(
  url: string | URL,
  init: RequestInit,
  what: string,
  ms: number,
  signal?: AbortSignal,
): Promise<Response> {
  const started = Date.now();
  try {
    return await fetch(url, { ...init, signal: deadline(signal, ms) });
  } catch (error) {
    const waited = Math.round((Date.now() - started) / 1000);
    if (signal?.aborted) throw new Error(`${what} 已取消(这一轮被停止)`);
    const reason = (error as { name?: string })?.name;
    if (reason === "TimeoutError" || reason === "AbortError") {
      throw new Error(
        `${what}:本机后端 ${waited}s 没有响应。它跑在回环地址上,这不是网络问题 —— ` +
          "重试大概率还是同一个结果。先做别的,或者让用户看一眼后端日志。",
      );
    }
    throw new Error(`${what}:连不上本机后端(${waited}s 后 ${String(error)})—— 它可能已经退出了。`);
  }
}

async function apiGet(
  apiBase: string,
  token: string,
  path: string,
  params?: Record<string, string | number>,
  signal?: AbortSignal,
): Promise<unknown> {
  const url = new URL(apiBase + path);
  if (params) for (const [k, v] of Object.entries(params)) url.searchParams.set(k, String(v));
  const res = await request(url, { headers: { Authorization: `Bearer ${token}` } }, `GET ${path}`, TOOL_CALL_TIMEOUT_MS, signal);
  if (!res.ok) throw new Error(`GET ${path} -> ${res.status}: ${(await res.text()).slice(0, 300)}`);
  return res.json();
}

async function apiPost(
  apiBase: string,
  token: string,
  path: string,
  body: unknown,
  signal?: AbortSignal,
): Promise<unknown> {
  const res = await request(
    apiBase + path,
    {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
    `POST ${path}`,
    TOOL_CALL_TIMEOUT_MS,
    signal,
  );
  if (!res.ok) throw new Error(`POST ${path} -> ${res.status}: ${(await res.text()).slice(0, 300)}`);
  return res.json();
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      clearTimeout(id);
      signal?.removeEventListener("abort", onAbort);
      reject(new Error("aborted"));
    };
    const id = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

interface Confirmation { id: string; status: string; result: unknown; error?: string | null }
interface Question { id: string; status: string; answers: unknown }

/**
 * 等用户在 Mosael 里处理掉一张卡 —— 这次 turn 就停在这里。
 *
 * 人工操作是人速的,所以上限给足:590s,压在后端 TURN_TIMEOUT_SECONDS(600s)底下 ——
 * 要由我们先到点,不然模型收到的是一句没有信息的「智能体运行超过 600 秒」。
 * 环境变量只为**测得到超时那一支**存在:不给这个口子的话,验证"到点之后给的是什么"
 * 得让测试原地坐十分钟,于是那一支永远没人验。
 *
 * `settle` 返回 undefined 表示还没定下来,继续等;抛错就是终局的坏结果。到点之后由调用方
 * 决定是抛错还是给一个"还没轮到"的回包 —— 那正是确认卡和选择卡唯一不同的地方。
 */
async function awaitCard<T, Settlement>(
  read: () => Promise<T>,
  settle: (current: T) => Settlement | undefined,
  signal: AbortSignal | undefined,
  hooks: ToolHooks,
): Promise<Settlement | undefined> {
  const ceiling = Number(process.env.MOSAEL_CARD_WAIT_MS) || CARD_WAIT_CEILING_MS;
  const step = Math.min(1500, ceiling);
  // 等人的这段时间告诉后端:它停掉整轮时限的表(见 pi_client 的 awaiting_user),等完再接着走。成对发,出错也发。
  hooks.onAwaitingUser?.(true);
  try {
    for (let waited = 0; waited < ceiling; waited += step) {
      const settled = settle(await read());
      if (settled !== undefined) return settled;
      await sleep(step, signal);
    }
    return undefined;
  } finally {
    hooks.onAwaitingUser?.(false);
  }
}

/**
 * 卡等到点了:让后端**当场作废**它,再告诉模型「没做」。
 *
 * 只抛错不作废的话,卡还亮着 —— 模型被告知「超时 = 这个动作没有发生」,用户回来一点批准,动作却真的发生了,
 * 结果也送不回对话。作废失败(后端没响应)就照旧抛错:这一轮结束时后端还会把它结掉(host 的收尾)。
 */
async function expireCard(apiBase: string, token: string, confirmationId: string): Promise<void> {
  try {
    await apiPost(apiBase, token, `/api/confirmations/${confirmationId}/expire`, { reason: "wait_timeout" });
  } catch (error) {
    log("could not expire a timed-out confirmation card:", String(error));
  }
}

/**
 * 一张卡现在算不算「定了」:执行完 → 结果;拒绝 / 失败 / 未知 / 作废 → 终局的坏结果(抛错);
 * 还在等人(`pending`)或**已经批准、正在执行**(`approved`)→ undefined,继续等。
 *
 * `approved` 必须继续等,不能当成结果:批准只是认领,执行还在后头。
 */
function confirmationOutcome(cur: Confirmation): { result: unknown } | undefined {
  if (cur.status === "executed") return { result: cur.result };
  if (cur.status === "rejected") throw new Error("用户拒绝了该操作");
  if (cur.status === "failed") throw new Error(`执行失败:${cur.error ?? "unknown"}`);
  if (cur.status === "unknown") throw new Error(CARD_EXECUTION_UNKNOWN);
  if (cur.status === "expired" || cur.status === "cancelled") throw new Error(CARD_EXPIRED);
  return undefined;
}

/**
 * Block until the user resolves a confirmation card in Mosael.
 * pending -> approved -> executed(result) | failed(error) | rejected. This is the
 * confirmation gate: the agent's turn waits here until the user acts.
 *
 * `approved` 是**认领**:用户点了、后端先把这张卡认下来(状态落库)再执行。所以从 approved 往后,
 * 「有没有做」只有后端知道 —— 进程死在中间时它自己也只能记成 `unknown`(重启收尾,
 * 见 backend domain/agent/card_expiry.resolve_interrupted_executions)。
 *
 * 到点那一刻**最后看到的是 approved**,就不能说「没有执行」:动作可能已经做了一半。这一支报「结果未知」,
 * 并明确要求先去确认、不要自动重来(同一条理由见后端 card_expiry 的 UNKNOWN)。
 */
async function awaitConfirmation(
  apiBase: string,
  token: string,
  confirmationId: string,
  signal: AbortSignal | undefined,
  hooks: ToolHooks,
): Promise<unknown> {
  const read = () =>
    apiGet(apiBase, token, `/api/confirmations/${confirmationId}`, undefined, signal) as Promise<Confirmation>;
  const settled = await awaitCard<Confirmation, { result: unknown }>(read, confirmationOutcome, signal, hooks);
  if (settled !== undefined) return settled.result;
  // 到点前最后一次查询与「到点」之间还隔着一步 sleep:再读一次,把恰好落在这一步里的批准分开 ——
  // 差这一步就会把「已经批了、正在执行」说成「没有执行」。
  const last = await read();
  const late = confirmationOutcome(last);  // 这一步之后只剩 pending / approved(终局的那几态上面已经抛了)
  if (late !== undefined) return late.result;
  if (last.status === "approved") throw new Error(CARD_EXECUTION_UNKNOWN);
  // 到点 = 这个动作**没有发生**。说成别的都会让模型以为它做过了 —— 所以先把卡作废,保证它以后也不会发生。
  await expireCard(apiBase, token, confirmationId);
  throw new Error(CARD_WAIT_TIMED_OUT);
}

/**
 * 卡执行完之后，结果里记着的截图(例如 computer_act 做完之后那一帧):作为**视觉输入**交给模型，
 * 它直接看见做完之后的样子，不必再拍一帧。哪些结果带图、怎么读，约定在后端(domain/agent/result_images)。
 *
 * 取不到(图已经被删、请求出错)就是没有图 —— 动作已经做完，结果的文字照常交回，不因为这张图失败。
 */
async function cardImages(apiBase: string, token: string, confirmationId: string, signal?: AbortSignal): Promise<ToolImage[]> {
  try {
    const answer = (await apiGet(apiBase, token, `/api/confirmations/${confirmationId}/images`, undefined, signal)) as { images?: ToolImage[] };
    return Array.isArray(answer?.images) ? answer.images : [];
  } catch (err) {
    log("could not read the card's result images:", String(err));
    return [];
  }
}

/** 卡等到点:作废了,动作没做。和后端作废卡时写给模型的话同一个意思(系统提示里说「卡已作废 = 没做」)。 */
export const CARD_WAIT_TIMED_OUT = "等待用户确认超时,这张卡已作废 —— 这个操作没有执行。";
/** 卡在别处被作废了(这一轮被停止 / 结束时后端结掉的)。 */
export const CARD_EXPIRED = "这张确认卡已作废 —— 这个操作没有执行。";
/**
 * 批准之后、结果出来之前的空档:后端在跑它的时候重启了(卡停在 `unknown`),或者等到点了它还在执行。
 *
 * **不能说「没有执行」**:批准是当场的,后端认领之后就已经开始做了 —— 它可能已经生效一半。
 * 也不能让模型自己重来:同一条命令再来一次,可能就是第二份删除、第二次付费。先说清「不知道」,
 * 再说下一步(去确认现状)。
 */
export const CARD_EXECUTION_UNKNOWN =
  "这张卡已经批准并开始执行,但没等到结果 —— 动作可能已经生效,也可能没有。不要自动重试:先确认现在的状态,再决定要不要重做。";

/**
 * Block until the user answers (or skips) a question card in Mosael.
 *
 * 到点不抛错:超时只说明用户还没顾上,而答案**仍然会到** —— 作答后由回执送回这次对话
 * (backend domain/agent/questions.deliver_to_session,插进当时那一轮)。抛错会让模型以为
 * 「问这件事失败了」,转头把同一张卡再立一遍,而第一张还在用户面前。
 */
async function awaitAnswer(
  apiBase: string,
  token: string,
  questionId: string,
  signal: AbortSignal | undefined,
  hooks: ToolHooks,
): Promise<unknown> {
  const settled = await awaitCard<Question, { status: string; answers?: unknown; skipped?: boolean }>(
    () => apiGet(apiBase, token, `/api/agent/questions/${questionId}`, undefined, signal) as Promise<Question>,
    (cur) => {
      if (cur.status === "answered") return { status: "answered", answers: cur.answers ?? {} };
      if (cur.status === "dismissed") return { status: "dismissed", skipped: true };
      return undefined;
    },
    signal,
    hooks,
  );
  return settled ?? {
    status: "pending",
    message:
      "用户还没作答。按你自己的判断继续或者先收尾,**不要再问一遍** —— 他答了之后答案会自己送到这次对话里。",
  };
}

/**
 * A tool result the model can read AND the UI can render.
 *
 * `content` is what the model sees, so it stays text. `details` carries the same value with
 * its structure intact — without it the UI receives a JSON string and has nothing to render
 * but the string, which is why every tool result used to appear as a wall of escaped JSON.
 */
function jsonResult(data: unknown): AgentToolResult<{ data: unknown }> {
  return { content: [{ type: "text", text: JSON.stringify(data, null, 2) }], details: { data } };
}

/**
 * 选择卡的结果:**答案给模型,卡片身份只进 UI 存档。**
 *
 * `question_id` 是"去轮询"那条协议的残留,对模型是噪音 —— 它拿到的该是"用户选了什么",
 * 不是一个它做不了任何事的 id(见 test/await-user-cards)。
 *
 * 但界面需要它:同一次作答在对话里会留下两份痕迹 —— 这条工具结果,和后端送回会话的那条
 * 回执消息。阻塞那条路上两份都在,画两遍;超时那条路上工具结果是 `pending`,回执是唯一
 * 记录,必须画。界面靠这个 id 分辨这两种情形,而**猜错的方向是把唯一那份也藏掉**。
 *
 * 所以两份不一样,而这正是 `AgentToolResult` 那个 content / details 分法的用途 ——
 * `imageResult` 早就是这么做的(图片本身不进 details,只记张数)。
 */
function answerResult(data: unknown, questionId: string): AgentToolResult<{ data: unknown }> {
  const forUi = data && typeof data === "object" ? { ...(data as object), question_id: questionId } : data;
  return {
    content: [{ type: "text", text: JSON.stringify(data, null, 2) }],
    details: { data: forUi },
  };
}

interface ToolImage { mime_type: string; data: string }

/**
 * 带图的结果:文字照旧,图片作为**视觉输入**跟在后面 —— 模型能看见它,而不是读到一串 base64。
 *
 * `details` 里不放图片本身,只记张数:details 会原样发给后端存进这次对话的记录,一张图几十 KB,
 * 建模时一轮几十张,记录会被撑成几 MB。给 UI 的是"看了几张",画面本身属于那一刻的模型。
 */
function imageResult(data: unknown, images: ToolImage[]): AgentToolResult<{ data: unknown; images: number }> {
  return {
    content: [
      { type: "text", text: JSON.stringify(data, null, 2) },
      ...images.map((image) => ({ type: "image" as const, data: image.data, mimeType: image.mime_type })),
    ],
    details: { data, images: images.length },
  };
}

/** 后端收敛了模型多传的参数时,把 warning 放进模型看得到的内容;只写日志模型会以为参数生效了。 */
function withWarning<T>(result: AgentToolResult<T>, warning?: string): AgentToolResult<T> {
  if (!warning) return result;
  return { ...result, content: [...result.content, { type: "text", text: `Warning: ${warning}` }] };
}

interface ToolSpec {
  name: string;
  description: string;
  parameters: Record<string, unknown>;
  confirmation?: boolean;
  awaits_answer?: boolean;
  read_only?: boolean;
}

/** 展示用中文标签(纯 UI;没有条目的工具直接显示 name)。 */
const TOOL_LABELS: Record<string, string> = {
  list_projects: "列出项目",
  list_assets: "列出素材",
  inspect_sequence: "查看时间线",
  edit_timeline: "修改时间线",
  render_sequence: "导出时间线",
  convert_video_to_gif: "视频转 GIF",
  split_image_grid: "宫格切分",
  create_mask: "生成蒙版",
  import_from_url: "从链接下载",
  reparse_document: "重新解析文档",
  separate_audio: "分离人声与背景音",
  denoise_audio: "降噪",
  generate_image: "生成图片",
  generate_video: "生成视频",
  generate_sound: "生成音乐/音效",
  create_workflow: "新建工作流",
  edit_workflow: "编辑工作流",
  update_workflow: "更新工作流",
  run_workflow: "运行工作流",
  continue_workflow_run: "从中断处继续运行",
  get_workflow_run: "查看运行进度",
  list_workflow_templates: "列出官方模板",
  set_entity_voice: "给人物配嗓子",
  list_agent_sessions: "查看智能体会话",
  notify_agent_session: "通知另一个智能体",
  // 技能(ADR 0040):两个都只读,子智能体也拿得到(判据仍是 manifest 的 read_only,不是这张表)。
  use_skill: "使用技能",
  read_skill_file: "读技能文件",
  read_tool_result: "翻看工具结果",
};

/** 一轮里工具要通知宿主的事。 */
export interface ToolHooks {
  /** 开始 / 结束等人(确认卡、选择卡)。index.ts 把它变成 `awaiting_user` 帧,后端据此停整轮时限的表。 */
  onAwaitingUser?: (waiting: boolean) => void;
}

/** A turn's tools, generated from the backend manifest.
 *
 * 主工具表只放每轮真用得上的那一份;桌面控制 / 浏览器、被预算挡下的插件工具都由
 * `capability_search` 找到、`run_capability` 执行(子智能体用 `run_read_capability`,只放只读的)。
 * 目录由后端从同一份工具注册表派生,sidecar 不再维护第二份候选名单。
 * 需要时又够得着。 */
export async function buildAllTools(
  apiBase: string,
  token: string,
  workspaceId: string,
  hooks: ToolHooks = {},
): Promise<AgentTool[]> {
  let specs: ToolSpec[];
  try {
    specs = (await apiGet(apiBase, token, "/api/agent/tools")) as ToolSpec[];
  } catch (err) {
    // 没有 manifest 就没有工具面;宁可空手起 turn(模型会说明情况),也不要一份注定漂移的内置副本。
    log("could not load the tool manifest; starting the turn without tools:", String(err));
    return [];
  }

  const byName = new Map(
    specs.filter((spec) => Boolean(spec?.name)).map((spec) => [spec.name, spec] as const),
  );

  //: 模型不直接背这些工具的完整定义;它们由 capability_search 找到、run_capability 执行。
  //: 这样桌面控制 / 浏览器那 60 多个定义不必每轮占着上下文,而需要时又够得着。
  const onDemand = (name: string) => ON_DEMAND_PREFIXES.some((prefix) => name.startsWith(prefix));

  async function executeSpec(
    spec: ToolSpec,
    rawParams: unknown,
    toolCallId: string,
    signal?: AbortSignal,
  ) {
    const args = { ...((rawParams ?? {}) as Record<string, unknown>) };
    // Fill in the workspace only for tools that declare it: the model has no reason to
    // know which workspace this turn belongs to, but the tools are plain Python functions
    // and an argument they do not accept is a TypeError, not an ignored extra. Injecting
    // it blindly broke every tool without the parameter — web_search, analyze_asset —
    // on the first call.
    const properties = (spec.parameters?.properties ?? {}) as Record<string, unknown>;
    if (workspaceId && !args.workspace_id && "workspace_id" in properties) args.workspace_id = workspaceId;
    const response = (await apiPost(apiBase, token, `/api/agent/tools/${spec.name}`, {
      arguments: args,
      requested_by: "pi-agent",
      // 这是哪一次调用:开卡时记在卡上,对话界面据此把卡摆回这一步(而不是堆在输入框上面)。
      // 它只管摆位、不管授权,所以由这里报 —— 和下面那条 sessionId 正相反。
      tool_call_id: toolCallId,
      // **不再转述 sessionId**:这次调用属于哪次对话,后端从 token 认出来(turn 令牌铸造时
      // 就带着它)。转述的东西可以被伪造,而确认卡的归属决定它出现在谁面前、以后还决定
      // 要不要自动放行。
    }, signal)) as { result?: unknown; error?: string; images?: ToolImage[]; warning?: string };
    if (response?.error) throw new Error(response.error);
    const warning = typeof response?.warning === "string" ? response.warning : undefined;
    if (response?.images?.length) return withWarning(imageResult(response.result ?? null, response.images), warning);
    if (spec.awaits_answer) {
      // 选择卡:调用只立起了卡,这一轮停在这里等用户挑 —— 答案于是作为**工具结果**
      // 回到它被问的那个位置,不用靠一条伪造的用户消息把模型重新叫醒。
      const card = (response?.result ?? {}) as { question_id?: string; error?: string };
      // 没有会话上下文时后端回的是一句 error(飞书 / 外部客户端),照原样给模型。
      if (!card.question_id) return withWarning(jsonResult(response?.result ?? null), warning);
      return withWarning(answerResult(await awaitAnswer(apiBase, token, card.question_id, signal, hooks), card.question_id), warning);
    }
    if (!spec.confirmation) return withWarning(jsonResult(response?.result ?? null), warning);
    // 确认门控:调用只创建了待确认卡,阻塞等用户在 Mosael 里批准后把执行结果给模型。
    const card = (response?.result ?? {}) as { confirmation_id?: string };
    if (!card.confirmation_id) throw new Error("确认卡创建失败(缺 confirmation_id)");
    const outcome = await awaitConfirmation(apiBase, token, card.confirmation_id, signal, hooks);
    const images = await cardImages(apiBase, token, card.confirmation_id, signal);
    return withWarning(images.length ? imageResult(outcome, images) : jsonResult(outcome), warning);
  }

  const tools: AgentTool[] = specs
    .filter((spec) => Boolean(spec?.name) && !onDemand(spec.name))
    .map((spec) => ({
      name: spec.name,
      label: TOOL_LABELS[spec.name] ?? spec.name,
      confirmation: Boolean(spec.confirmation),
      // 子智能体只拿只读工具,判据就是这个标记 —— 名单在后端(唯一工具注册表),
      // 这边再抄一份名字清单必然漂移(那种漂移让十九个工具静默消失过一次)。
      // 内置工具的只读 = 没有确认门;插件工具要 manifest 明写,默认不算。
      readOnly: Boolean(spec.read_only),
      //: 问用户、等作答的那种(ask_user):子智能体不拿(见 subagent.readOnlyTools)。
      awaitsAnswer: Boolean(spec.awaits_answer),
      description: spec.description || spec.name,
      // The manifest's parameters are already JSON Schema, which is what pi wants.
      parameters: (spec.parameters ?? { type: "object", properties: {} }) as never,
      execute: (toolCallId: string, rawParams: unknown, signal?: AbortSignal) =>
        executeSpec(spec, rawParams, toolCallId, signal),
    }));

  /** 按精确名字取完整定义:目录里只有一句话,决定用哪一把时才把 JSON Schema 拉下来。 */
  const capabilityDetails = new Map<string, ToolSpec>();
  async function capabilitySpec(name: string): Promise<ToolSpec> {
    const cached = capabilityDetails.get(name);
    if (cached) return cached;
    const spec = (await apiGet(
      apiBase,
      token,
      `/api/agent/capabilities/${encodeURIComponent(name)}`,
    )) as ToolSpec;
    capabilityDetails.set(name, spec);
    return spec;
  }

  const capabilitySearch = {
    name: CAPABILITY_SEARCH,
    label: "搜索能力",
    readOnly: true,
    description:
      "Read-only: search the full capability catalog when the tool you need is not in your current list. " +
      "Returns exact names, one-line summaries and whether the capability is already exposed. " +
      "Pass `name` to get that capability's full argument schema before run_capability; add `input` to inspect one input's options.",
    parameters: {
      type: "object",
      properties: {
        query: { type: "string", description: "What you want to do, e.g. 配音, screenshot, OpenAPI, 抖音." },
        name: { type: "string", description: "Exact capability name to get its full argument schema." },
        input: { type: "string", description: "With name: inspect this input's full description / options." },
        connection: { type: "string", description: "Optional: only this connection / plugin instance." },
      },
    } as never,
    execute: (async (_toolCallId: string, rawParams: unknown) => {
      const body = (rawParams ?? {}) as { query?: unknown; name?: unknown; input?: unknown; connection?: unknown };
      const name = String(body.name ?? "").trim();
      const input = String(body.input ?? "").trim();
      if (name && input) {
        return jsonResult(await apiGet(apiBase, token, `/api/agent/capabilities/${encodeURIComponent(name)}/inputs`, {
          input,
          query: String(body.query ?? "").trim(),
        }));
      }
      if (name) {
        const spec = await capabilitySpec(name);
        if (!name.startsWith("plugin__")) return jsonResult({ tool: spec });
        // 插件工具的完整说明 / 全部入参不在收紧过的 ToolSpec 里;目录只在这时付这份成本。
        const full = await apiGet(apiBase, token, `/api/agent/capabilities/${encodeURIComponent(name)}/inputs`, {
          input: "",
          query: "",
        });
        return jsonResult({ tool: spec, full });
      }
      const cards = (await apiGet(apiBase, token, "/api/agent/capabilities", {
        query: String(body.query ?? "").trim(),
        connection: String(body.connection ?? "").trim(),
        limit: 8,
      })) as Array<Record<string, unknown>>;
      return jsonResult({
        tools: cards,
        note: "Pass name to capability_search for the full schema, then call run_capability.",
      });
    }) as AgentTool["execute"],
  };

  const runCapability: AgentTool = {
    name: RUN_CAPABILITY,
    label: "运行能力",
    description:
      "Run a capability from capability_search. Pass its exact name and an arguments object. " +
      "Confirmation-gated tools block until the user decides; their result is the executed result.",
    parameters: {
      type: "object",
      properties: {
        name: { type: "string", description: "Exact capability name from capability_search." },
        arguments: { type: "object", description: "Arguments for that capability.", additionalProperties: true },
      },
      required: ["name", "arguments"],
    } as never,
    execute: (async (toolCallId: string, rawParams: unknown, signal?: AbortSignal) => {
      const body = (rawParams ?? {}) as { name?: unknown; arguments?: unknown };
      const name = String(body.name ?? "").trim();
      if (!name) throw new Error("run_capability 需要 name(先调用 capability_search 拿准确名字)");
      if (CAPABILITY_ENTRY_NAMES.has(name)) {
        throw new Error("run_capability 不能递归调用自己");
      }
      const target = byName.get(name) ?? (await capabilitySpec(name));
      return executeSpec(target, body.arguments ?? {}, toolCallId, signal);
    }) as AgentTool["execute"],
  };

  const runReadCapability = {
    name: RUN_READ_CAPABILITY,
    label: "运行只读能力",
    readOnly: true,
    description:
      "Run a capability from capability_search, ONLY when it is read-only. " +
      "This is the subagent-safe variant: it cannot perform writes, generation or external actions.",
    parameters: {
      type: "object",
      properties: {
        name: { type: "string", description: "Exact capability name from capability_search." },
        arguments: { type: "object", description: "Arguments for that capability.", additionalProperties: true },
      },
      required: ["name", "arguments"],
    } as never,
    execute: (async (toolCallId: string, rawParams: unknown, signal?: AbortSignal) => {
      const body = (rawParams ?? {}) as { name?: unknown; arguments?: unknown };
      const name = String(body.name ?? "").trim();
      const target = byName.get(name) ?? (await capabilitySpec(name));
      if (!target.read_only) throw new Error(`${name} is not read-only; the subagent cannot run it.`);
      return executeSpec(target, body.arguments ?? {}, toolCallId, signal);
    }) as AgentTool["execute"],
  };

  // 工具前后的 hooks(见 hooks.ts):这一轮有哪几个时刻的 hook,开轮时问一次。问不到就当没有 —— 规矩在后端,
  // 这里不该因为它起不了轮。
  let hookMoments = new Set<ToolHookMoment>();
  try {
    const answer = (await apiGet(apiBase, token, "/api/agent/hooks/moments")) as { moments?: string[] };
    hookMoments = new Set(
      (answer?.moments ?? []).filter((moment): moment is ToolHookMoment => moment === "before_tool" || moment === "after_tool"),
    );
  } catch (err) {
    log("could not load the hook moments; running this turn without tool hooks:", String(err));
  }
  const fireHook: FireHook = async (body, signal) =>
    (await apiPost(apiBase, token, "/api/agent/hooks/fire", body, signal)) as HookVerdict;
  const hooked = withToolHooks([...tools, capabilitySearch, runReadCapability, runCapability], hookMoments, fireHook);

  // 超长结果落盘(见 spill.ts):挂在出口，子智能体拿到的只读工具也是这一批。套在 hooks 外面 ——
  // `after_tool` 报的是工具交回的原样,落盘只改模型看到的那份。
  const storeResult: StoreResult = async (text, signal) =>
    (await apiPost(apiBase, token, "/api/agent/tool-results", { text }, signal)) as SpilledResult;
  return spillLargeResults(hooked, storeResult);
}