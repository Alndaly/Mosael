/**
 * Wire protocol between the Python backend and this sidecar.
 *
 * Transport: newline-delimited JSON over stdio. The backend writes one
 * request object per line to our stdin; we write event objects to stdout,
 * one per line. stdout carries ONLY protocol JSON — all human/debug logging
 * goes to stderr (see log()).
 */
import type { Credential } from "@earendil-works/pi-ai";

/** Backend -> sidecar. */
export interface RunTurnRequest {
  type: "run_turn";
  turnId: string;
  prompt: string;
  /** Current-turn images; pi.ts applies them only when the selected model declares image input. */
  images?: Array<{ data: string; mimeType: string }>;
  systemPrompt: string;
  workspaceId: string;
  /** Base URL + bearer token for calling Mosael's HTTP API from tools (S3+). */
  apiBase: string;
  token: string;
  /** Resolved provider for pi-ai (S2+): OpenAI-compatible endpoint + model. */
  provider?: {
    baseUrl: string;
    apiKey: string;
    vendor: string;
    /** 来自供应商 /models 目录;端点没给就缺省,由 pi.ts 按云端/本地选择回退值。 */
    contextWindow?: number | null;
    maxOutputTokens?: number | null;
    /** 按模型的手动覆盖。没填就是 undefined —— 由 sidecar 保持保守默认,而不是当成 false。 */
    reasoning?: boolean | null;
    vision?: boolean | null;
    reasoningEffort?: boolean | null;
    thinkingLevelMap?: Record<string, string | null> | null;
    developerRole?: boolean | null;
    /** 由 pi 的原生 Provider 承载时它的 id(端点/协议/模型目录/授权流程都在它里面)。订阅计划带 `credential`;
     *  不带的是 API Key 连接(Google Gemini),钥匙就是上面的 `apiKey`(见 pi.ts 的 buildApiKeyModels)。 */
    piProvider?: string;
    /** 订阅计划的当前 OAuth 凭据(pi 的 Credential 原样)。 */
    credential?: Credential | null;
    /** 凭据刷新后写回后端时定位档案。 */
    profileId?: string;
  };
  model?: string;
  /** Opaque pi session/compaction state to resume (S5+). */
  sessionState?: unknown;
  /** 跳过水位判断,本轮开始前先压缩一次(界面上的「立即压缩」)。 */
  forceCompact?: boolean;
  /** 思考档位(off/low/medium/high)。不传即 off —— 不向供应商要思考。 */
  thinkingLevel?: "off" | "low" | "medium" | "high";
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
  images?: Array<{ data: string; mimeType: string }>;
  provider: NonNullable<RunTurnRequest["provider"]>;
  model: string;
  apiBase: string;
  token: string;
  options?: {
    temperature?: number;
    maxTokens?: number;
    maxRetries?: number;
    timeoutMs?: number;
    samplingParams?: Record<string, unknown>;
  };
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

/** 只压缩,不对话。对应界面上的「立即压缩」—— 用户想主动整理上下文,而不是先发一句话。 */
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

export interface CompactRequest {
  type: "compact";
  turnId: string;
  systemPrompt: string;
  provider?: RunTurnRequest["provider"];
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

/**
 * 一轮结束时要交回去的东西。
 *
 * `turn_done` / `aborted` 说的是同一件事的两种结局:这一轮**跑过**。模型说过的话、动过的工具、
 * 花掉的额度、水位都要跟着结果回去 —— 只报结局不报负载,后端会把记忆回滚到上一次成功,
 * 而工具调用的副作用已经落库了,下一轮模型会以为自己没做过、再做一遍(见 stopped.ts)。
 */
export interface TurnPayload {
  text: string;
  sessionState: unknown;
  usage?: Record<string, unknown>;
  context?: { tokens: number; window: number };
  compaction?: CompactionInfo | null;
}

/** Sidecar -> backend events. */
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
  | { type: "queued"; turnId: string; requestId: string; mode: "steer" | "follow_up"; pending: boolean }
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
      context?: { tokens: number; window: number };
      compaction?: CompactionInfo | null;
      /** 摘要这次模型调用的真实用量；轮前压缩则并入 turn_done.usage。 */
      usage?: Record<string, unknown>;
    }
  //: 失败也要把 sessionState 交出来。pi 的一轮**跑完了**才带 errorMessage(它不抛异常,
  //: 把失败记在最后一条 assistant 消息上),此时工具可能已经调过很多次、副作用已经落库。
  //: 不交出来的话,后端只能把记忆回滚到上一次成功 —— 模型下次醒来时不知道自己做过那些事,
  //: 于是会再做一遍。
  | {
      type: "error";
      turnId: string | null;
      message: string;
      /** 机器可读原因，避免后端把「这一轮没说完」误判成供应商配置错误:输出额度耗尽 / 工具调用丢了 / 供应商暂停。 */
      code?: "output_limit" | "tool_call_lost" | "paused" | "context_full";
      sessionState?: unknown;
      usage?: Record<string, unknown>;
      context?: { tokens: number; window: number };
    }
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
