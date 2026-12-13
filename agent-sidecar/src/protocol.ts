/**
 * Wire protocol between the Python backend and this sidecar.
 *
 * Transport: newline-delimited JSON over stdio. The backend writes one
 * request object per line to our stdin; we write event objects to stdout,
 * one per line. stdout carries ONLY protocol JSON — all human/debug logging
 * goes to stderr (see log()).
 */
import type { Credential } from "@earendil-works/pi-ai";

/** 本轮的一张图片:字节 + 媒体类型。pi 只在所选模型声明图片输入时用它(见 pi.ts)。 */
export interface ImageAttachment {
  data: string;
  mimeType: string;
}

/**
 * 供应商那一格。一轮对话、网关补全、手动压缩**共用这一份** —— 三处各拼一遍就会漏格
 * (手动压缩那份曾少了思考档位表,摘要请求按「不知道这个模型怎么思考」发,对关不掉思考的 Gemini 是 400)。
 */
export interface ProviderFrame {
  baseUrl: string;
  apiKey: string;
  /** 来自供应商 /models 目录;端点没给就缺省,由 pi.ts 按云端/本地选择回退值。 */
  contextWindow?: number | null;
  maxOutputTokens?: number | null;
  /** 按模型的手动覆盖。没填就是 undefined —— 由 sidecar 保持保守默认,而不是当成 false。 */
  reasoning?: boolean | null;
  vision?: boolean | null;
  reasoningEffort?: boolean | null;
  thinkingLevelMap?: Record<string, string | null> | null;
  developerRole?: boolean | null;
  /** 提示缓存留多久(ADR 0126 决定 2,backend/app/domain/providers/prompt_cache.py)。没设 = pi 的缺省(short)。 */
  promptCache?: "short" | "long" | "none" | null;
  /** 由 pi 的原生 Provider 承载时它的 id(端点/协议/模型目录/授权流程都在它里面)。订阅计划带 `credential`;
   *  不带的是 API Key 连接(Google Gemini),钥匙就是上面的 `apiKey`(见 pi.ts 的 buildApiKeyModels)。 */
  piProvider?: string;
  /** 订阅计划的当前 OAuth 凭据(pi 的 Credential 原样)。 */
  credential?: Credential | null;
  /** 凭据刷新后写回后端时定位档案。 */
  profileId?: string;
}

/** 无工具补全的采样 / 重试开关。 */
export interface GatewayOptions {
  temperature?: number;
  maxTokens?: number;
  maxRetries?: number;
  timeoutMs?: number;
  /** 供应商独有的采样参数:原样并进请求体,这里不解释它。 */
  samplingParams?: Record<string, unknown>;
}

/** 思考档位。不传即 off —— 不向供应商要思考。 */
export type ThinkingLevel = "off" | "low" | "medium" | "high";

/**
 * 子智能体用哪个模型、思考到哪一档(ADR 0126 决定 1)。由人在设置里定,模型派发时不能自己挑。
 * `provider` / `model` 为 null = 跟随这一轮的模型(那条路不必再解析一次供应商)。
 */
export interface SubagentFrame {
  provider: ProviderFrame | null;
  model: string | null;
  thinkingLevel: ThinkingLevel;
}

/** Backend -> sidecar. */
export interface RunTurnRequest {
  type: "run_turn";
  turnId: string;
  prompt: string;
  /** Current-turn images; pi.ts applies them only when the selected model declares image input. */
  images?: ImageAttachment[];
  systemPrompt: string;
  workspaceId: string;
  /** Base URL + bearer token for calling Mosael's HTTP API from tools (S3+). */
  apiBase: string;
  token: string;
  /** Resolved provider for pi-ai (S2+). */
  provider?: ProviderFrame;
  model?: string;
  /** Opaque pi session/compaction state to resume (S5+). */
  sessionState?: unknown;
  /** 跳过水位判断,本轮开始前先压缩一次(界面上的「立即压缩」)。 */
  forceCompact?: boolean;
  /** 思考档位(off/low/medium/high)。不传即 off —— 不向供应商要思考。 */
  thinkingLevel?: ThinkingLevel;
  /** 提示缓存的会话路由键(就是这段对话的 id):同一段对话的请求落到同一台机器上，命中缓存。只管路由、不管授权。 */
  promptCacheKey?: string;
  /** 子智能体的模型与思考档。不传 = 跟随这一轮的模型、不思考。 */
  subagent?: SubagentFrame;
}

/**
 * Tool-free, stateless completion for boards/workflows.
 *
 * It reuses pi's provider and OAuth credential machinery, but deliberately does not construct
 * an Agent: callers get one deterministic completion and cannot acquire the agent tool surface.
 */
export interface GatewayCompletionRequest {
  type: "gateway_complete";
  turnId: string;
  systemPrompt: string;
  prompt: string;
  images?: ImageAttachment[];
  provider: NonNullable<ProviderFrame>;
  model: string;
  apiBase: string;
  token: string;
  options?: GatewayOptions;
}

/**
 * Inject a message into a turn that is already running.
 *
 * "steer" lands after the current assistant message completes, which is what makes it a
 * correction rather than a second conversation: the model sees it before deciding its next
 * step. "follow_up" waits until the agent would otherwise stop, which is a queued next task.
 * Both are pi's own queues — see Agent.steer / Agent.followUp.
 */
export interface SteerRequest {
  type: "steer";
  turnId: string;
  /** 本次插话请求 id；回执原样带回，防止迟到回执错配。 */
  requestId: string;
  prompt: string;
  /** Mosael 的队列消息 id；sidecar 在模型真正消费这条 steer 时原样回传。 */
  steerId?: string;
  mode?: "steer" | "follow_up";
}

/**
 * Declare the whole steering queue, replacing whatever is pending.
 *
 * pi can clear the queue but not remove one entry from it, and the UI needs per-message
 * cancel. Sending the desired queue rather than a delete makes that possible and is
 * idempotent: the client says what should be pending, not what changed.
 *
 * Every entry carries its Mosael message id (`steerId`), exactly like a single `steer`
 * frame. Re-declaring a queue is *re-enqueueing* it: an entry that lost its id would be
 * read by the model but never reported back as applied, so the backend would keep thinking
 * it is still pending — and run the same message again as its own turn afterwards.
 */
export interface QueueRequest {
  type: "queue";
  turnId: string;
  /** 本次队列声明请求 id；回执原样带回。 */
  requestId: string;
  items: QueuedSteer[];
}

/** 一条「应该还排着」的插话:要排的话 + Mosael 那条消息的 id。 */
export interface QueuedSteer {
  /** Mosael 的队列消息 id。sidecar 把它写进 mosaelSteerId,模型真正消费时再原样回传。 */
  steerId: string;
  prompt: string;
}

/** Stop a running turn. Whatever it produced so far is kept. */
export interface AbortRequest {
  type: "abort";
  turnId: string;
  /** 本次停止请求 id；回执原样带回。 */
  requestId: string;
}

/** 只刷新凭据。对话之外的旁路(如额度查询)在令牌过期时先走这一步。 */
export interface RefreshCredentialRequest {
  type: "refresh_credential";
  turnId: string;
  piProvider: string;
  profileId: string;
  credential?: Credential | null;
  apiBase: string;
  token: string;
}

/** 只压缩,不对话。对应界面上的「立即压缩」—— 用户想主动整理上下文,而不是先发一句话。
 *  摘要用 compaction.ts 自己的提示词:调用方的系统提示对这次压缩没有消费者,所以不在帧里。 */
export interface CompactRequest {
  type: "compact";
  turnId: string;
  provider?: ProviderFrame;
  model?: string;
  sessionState?: unknown;
  apiBase: string;
  token: string;
}

/**
 * 跑一次订阅计划的登录(设备码 / 浏览器授权)。
 *
 * 和 run_turn 分开是必然的:授权是**用户在界面上**完成的,可能几十秒到几分钟,而且要往返
 * 提问-作答;塞进一轮对话里既拿不到 UI,也会把这一轮卡死。
 */
export interface AuthLoginRequest {
  type: "auth_login";
  loginId: string;
  /** pi 内置 Provider 的 id(授权流程在它里面)。 */
  piProvider: string;
  /** 凭据落库时定位档案。 */
  profileId: string;
  apiBase: string;
  token: string;
  /** 重新登录时把已有凭据带上。 */
  credential?: Credential | null;
}

/** 用户对某个 auth_prompt 的作答。 */
export interface AuthAnswerRequest {
  type: "auth_answer";
  promptId: string;
  answer: string;
}

/** 放弃这次登录(用户关掉了弹窗)。 */
export interface AuthCancelRequest {
  type: "auth_cancel";
  loginId: string;
}

export type Request =
  | RunTurnRequest
  | GatewayCompletionRequest
  | SteerRequest
  | QueueRequest
  | AbortRequest
  | CompactRequest
  | RefreshCredentialRequest
  | AuthLoginRequest
  | AuthAnswerRequest
  | AuthCancelRequest;


/** 一次压缩的落点。压缩必须被看见 —— 静默它,用户就不知道早期消息已经不在上下文里了。 */
export interface CompactionInfo {
  droppedMessages: number;
  tokensBefore: number;
  tokensAfter: number;
  summary: string;
}

/** 上下文水位(本轮结束时)。前端据此画进度条,窗口按当前模型给 —— 换模型上限就变。 */
export interface TokenContext {
  tokens: number;
  window: number;
}

/**
 * 三个终态共用的那几项。
 *
 * `turn_done` / `aborted` 之外,`error` 也是终态:失败点之前的工具调用真的发生过、额度已经花掉、
 * 轮前压缩也可能已经做了。从前 `error` 少带 `compaction`,于是一轮「压缩过之后才失败」的对话,
 * 后端只知道记忆是压缩后的,却不知道该告诉用户早期消息已经被摘要掉了 —— 压缩必须被看见。
 *
 * `sessionState` 在 `error` 上可缺:sidecar 整个进程没了时确实无从补起,那时后端只能靠
 * 「有过一轮、失败了」这件事去补(见 host 的 unseen_since_last_success)。
 */
export interface TerminalPayload {
  sessionState?: unknown;
  usage?: Record<string, unknown>;
  context?: TokenContext;
  compaction?: CompactionInfo | null;
  /** 这一轮全部子智能体花掉的加总(ADR 0126 决定 1)。它们可能用的是另一个模型,后端另记一条账。没派过就不带。 */
  subagentUsage?: Record<string, unknown>;
}

/**
 * 一轮结束时要交回去的东西。
 *
 * `turn_done` / `aborted` 说的是同一件事的两种结局:这一轮**跑过**。模型说过的话、动过的工具、
 * 花掉的额度、水位都要跟着结果回去 —— 只报结局不报负载,后端会把记忆回滚到上一次成功,
 * 而工具调用的副作用已经落库了,下一轮模型会以为自己没做过、再做一遍(见 stopped.ts)。
 */
export interface TurnPayload extends TerminalPayload {
  text: string;
  /** 成功 / 中止时一定有:那一轮跑完了,记忆就在手边。 */
  sessionState: unknown;
}

/**
 * Sidecar -> backend events.
 *
 * **关联键不是事件里的 `turnId`。** 一轮的关联靠「发给它的 `requestId`」(回执原样带回)和
 * 「这个进程只有一轮」这个事实。`turnId` 现在只是随帧重复的标签 —— 留着是为了将来一个进程
 * 跑多轮,别把它当关联键用。见 contracts/sidecar-protocol.json 的 notes。
 */
export type Event =
  | { type: "ready" }
  | { type: "text_delta"; turnId: string; delta: string }
  | { type: "thinking_delta"; turnId: string; delta: string }
  | { type: "thinking_end"; turnId: string }
  | { type: "tool_start"; turnId: string; toolCallId: string; name: string; args: unknown }
  | { type: "tool_end"; turnId: string; toolCallId: string; result: unknown; isError: boolean }
  | {
      /** 子智能体内部的一步工具调用,挂在发起它的 run_subagent 调用(parentCallId)名下。 */
      type: "subtool";
      turnId: string;
      parentCallId: string;
      phase: "start" | "end";
      toolCallId: string;
      toolName: string;
      args?: unknown;
      result?: unknown;
      isError?: boolean;
    }
  | {
      /** 后台派发的子智能体跑完了:把存档填回发起它的 run_subagent 卡(parentCallId)。 */
      type: "subagent_result";
      turnId: string;
      parentCallId: string;
      archive: { task: string; steps: number; error: string | null; trace: unknown[] };
    }
  | ({ type: "turn_done"; turnId: string } & TurnPayload)
  //: steer 的回执:这条插进队列了吗。pending=false 只有一个意思 —— 那一轮在用户打字和这一帧
  //: 到达之间结束了,后端据此把它当成普通的下一轮发,而不是摘掉队列标。
  //: `SteerRequest.mode` 不回传:它是影响插话方式的请求字段,做成回执只是一句恒真的回声(后端从不读)。
  | { type: "steer_queued"; turnId: string; requestId: string; pending: boolean }
  //: queue(整队重新声明)的回执:声明之后还剩几条。和 steer 的 pending 是两件事,所以不压成一个布尔。
  //: 0 既可能是「声明后为空」,也可能是「这一轮已经没在跑」(队列跟着轮次一起没了) —— 帧只能说到这一步;
  //: 「根本写不进去」是另一回事,后端在写失败时自己就知道(没有轮次 → None)。
  | { type: "queue_declared"; turnId: string; requestId: string; kept: number }
  | { type: "steer_applied"; turnId: string; steerId: string }
  //: 用户按下了停止。**带和 turn_done 同一份负载**:这一轮跑过,停之前说出来的那段、做到哪一步、
  //: 花掉多少都要交回去。只回一个 turnId 等于让后端把记忆回滚到上一次成功。
  | ({ type: "aborted"; turnId: string } & TurnPayload)
  //: 这一轮开始 / 结束等人(批确认卡、答选择卡)。后端在等人的那段时间停掉整轮时限的表:人慢慢看卡不该把这一轮判成超时。
  //: 几张卡同时等时成对发,后端按计数停表。
  | { type: "awaiting_user"; turnId: string; waiting: boolean }
  //: abort 帧的**回执**,和 `aborted` 是两件事:`aborted` 要等 Agent 真的停下来才发,
  //: 回答不了「你收到了吗」。accepted=false 意味着那一轮已经结束,没有东西可停。
  | { type: "aborted_ack"; turnId: string; requestId: string; accepted: boolean }
  | { type: "credential_refreshed"; turnId: string; refreshed: boolean }
  | { type: "gateway_done"; turnId: string; text: string; usage?: Record<string, unknown> }
  | {
      type: "compacted";
      turnId: string;
      sessionState: unknown;
      context?: TokenContext;
      compaction?: CompactionInfo | null;
      /** 摘要这次模型调用的真实用量；轮前压缩则并入 turn_done.usage。 */
      usage?: Record<string, unknown>;
    }
  //: 失败也要把 sessionState 交出来。pi 的一轮**跑完了**才带 errorMessage(它不抛异常,
  //: 把失败记在最后一条 assistant 消息上),此时工具可能已经调过很多次、副作用已经落库。
  //: 不交出来的话,后端只能把记忆回滚到上一次成功 —— 模型下次醒来时不知道自己做过那些事,
  //: 于是会再做一遍。
  | ({
      type: "error";
      turnId: string | null;
      message: string;
      /** 机器可读原因，避免后端把「这一轮没说完」误判成供应商配置错误:输出额度耗尽 / 工具调用丢了 / 供应商暂停。 */
      code?: "output_limit" | "tool_call_lost" | "paused" | "context_full";
    } & TerminalPayload)
  // ── 登录流程 ───────────────────────────────────────────────────────────────
  // pi 要展示给用户的东西(授权链接、设备码、进度)原样转发:`event` 就是 pi 的 AuthEvent,
  // 不在这里翻译成自定义结构 —— 上游加一种事件类型时,前端至少还能拿到原文。
  | { type: "auth_event"; loginId: string; event: Record<string, unknown> }
  | {
      type: "auth_prompt";
      loginId: string;
      promptId: string;
      promptType: "text" | "secret" | "select" | "manual_code";
      message: string;
      placeholder?: string;
      options?: readonly { id: string; label: string; description?: string }[];
    }
  /** 登录成功。models = 该账号实际可用的模型目录(Copilot 随档位变、OpenRouter 有几百个)。 */
  | {
      type: "auth_done";
      loginId: string;
      models: {
        id: string;
        name: string;
        contextWindow?: number;
        maxTokens?: number;
        /** 美元 / 百万 token。仅用于预填计价规则,不参与实际计费。 */
        cost?: { input: number; output: number; cacheRead: number; cacheWrite: number };
      }[];
    };

export function send(event: Event): void {
  process.stdout.write(JSON.stringify(event) + "\n");
}

export function log(...args: unknown[]): void {
  process.stderr.write("[sidecar] " + args.map((a) => (typeof a === "string" ? a : JSON.stringify(a))).join(" ") + "\n");
}
