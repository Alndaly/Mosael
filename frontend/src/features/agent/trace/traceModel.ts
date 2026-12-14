/**
 * 会话轨迹的数据层:把「一条条聊天消息」摊平成「一步步执行」。
 *
 * 对话视图回答的是「它说了什么」,轨迹回答的是**「它做了什么、花在哪儿」** —— 同一份数据,
 * 两种读法。现在这些信息其实都已经落库了(助手消息 payload 里的 timeline、工具卡上的
 * started_at/duration、按消息归集的用量事件),只是散在各条气泡里,想看清一轮里跑了几步、
 * 时间是耗在模型还是工具上,只能一条条展开数。
 *
 * **未知一律是 null,不是 0。** 这里每个统计量都可能没有底数:没有用量事件时 token 不是零而是
 * 没记;工具还在跑时它没有时长。把未知写成 0,界面上就成了「这轮没花 token」「这步是瞬间完成
 * 的」—— 一个看起来精确的假数字,比一个空着的位置糟得多。渲染层据此决定「不显示这一项」。
 */
import type { HookRun } from "@/features/agent/hookRunsContext";
import type { AgentTimelineItem, ToolCall } from "@/features/agent/ToolCalls";
import { parseServerTime } from "@/lib/time";
import type { AgentUsageEvent } from "@/features/agent/messageUsage";
import { summarizeMessageUsage } from "@/features/agent/messageUsage";
import { JOB_RECEIPT_ROLE } from "@/features/agent/JobReceiptNotice";

/** 轨迹里的一步。kind 决定行首那个标签,也决定 Inspector 里能看什么。 */
export type TraceEventKind = "system" | "context" | "user" | "text" | "thinking" | "tool" | "subtool" | "hook" | "compaction" | "error";

export type TraceEvent = {
  /** 稳定 key:消息 id + 轮内序号。流式那一轮用 "stream" 作消息 id。 */
  key: string;
  /** 第几轮(1 起)。一轮 = 一条用户消息 + 它引出的全部执行。 */
  turn: number;
  /** 轮内第几条记录(1 起)。提问算第一条 —— 它是这一轮的由头。 */
  step: number;
  kind: TraceEventKind;
  messageId: string;
  /** 行内那句摘要:工具是「参数 → 结果」,文本是首行。渲染层负责截断。 */
  summary: string;
  /** 工具名;只有 kind === "tool" 有。 */
  name?: string;
  tool?: ToolCall;
  text?: string;
  /** 绝对开始时间(epoch ms)。**只有工具有真值** —— 别的事件后端没有逐条打时间戳。 */
  startedAt: number | null;
  durationSeconds: number | null;
  status?: "running" | "done" | "error";
  /** 一条 hook 的一次执行(ADR 0126 决定 4);只有 kind === "hook" 有。 */
  hook?: HookRun;
};

export type TraceTurn = {
  turn: number;
  /** 这一轮的提问。可能没有(会话以助手消息开头的历史数据)。 */
  prompt: string;
  events: TraceEvent[];
  /** 这一轮涉及的消息 id —— 用量事件按 agent_message_id 归集,靠它把 token 摊回到轮上。 */
  messageIds: string[];
  /** 这一轮的 token 明细。没有用量事件就是 null(未知),不是全零。 */
  usage: { input: number | null; output: number | null; cacheRead: number | null; cacheHit: number | null } | null;
  /** 整轮墙钟耗时,来自助手消息的 usage.duration_seconds。 */
  durationSeconds: number | null;
  /** 首 token 延迟(秒),来自 usage.first_token_seconds。老会话没有这个键 —— 那是未知,不是 0。 */
  firstTokenSeconds: number | null;
  /** 轮开始的绝对时间(epoch ms):助手消息落库时间往前推一个轮时长。 */
  startedAt: number | null;
  toolSeconds: number | null;
};

/**
 * 正在跑的这一轮的时钟。进行中的轮还没落库，没有 `durationSeconds`;进行中的工具也还没报耗时 ——
 * 不给时钟的话,统计条上的「模型 / 工具」要等这一轮答完才动(第一轮里一直是「模型 —」)。
 */
export type TraceLiveClock = {
  /** 这一轮已经跑了多久(秒),与输入框上方「已用」同一个计时。 */
  turnSeconds: number;
  /** 当前时刻(epoch ms),用来量进行中的工具已经跑了多久。 */
  now: number;
};

export type TraceStats = {
  turns: number;
  steps: number;
  toolCalls: number;
  failedToolCalls: number;
  /** 工具占用的墙钟时间;一个工具都没有时是 0(这是真的零,不是未知)。 */
  toolSeconds: number | null;
  /** 全部轮次的墙钟总和。没有一轮带耗时就是 null。 */
  totalSeconds: number | null;
  /** 总时长减去工具时长 —— **推算值**,不是独立测量的。渲染层要如实标注。 */
  llmSeconds: number | null;
  inputTokens: number | null;
  outputTokens: number | null;
  cacheReadTokens: number | null;
  /** 命中率 = 缓存读 /(缓存读 + 新读入)。没有缓存字段的供应商这里是 null。 */
  cacheHitRate: number | null;
  /** 首 token 延迟的平均值,只统计**记到了**这个数的轮次。 */
  firstTokenSeconds: number | null;
  /** 参与上面那个平均的轮数 —— 界面据此说明「基于 N 轮」,而不是让人以为是全部。 */
  firstTokenSamples: number;
  /** 出字速率 = 输出 token /(轮时长 − 首 token 延迟)。两个数缺一个就是 null。 */
  outputTokensPerSecond: number | null;
};

/** 一行摘要:字符串取首行,对象取第一个非空字符串值,再不行就 JSON。 */
export function oneLine(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value.split("\n").find((line) => line.trim()) ?? "";
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    const first = value.find((item) => typeof item === "string" && item.trim());
    return typeof first === "string" ? first : `[${value.length}]`;
  }
  if (typeof value === "object") {
    try {
      return JSON.stringify(value);
    } catch {
      return "";
    }
  }
  return "";
}

function parseTime(value: unknown): number | null {
  if (typeof value !== "string" || !value.trim()) return null;
  const parsed = parseServerTime(value).getTime();
  return Number.isFinite(parsed) ? parsed : null;
}

/** 工具那一行:参数摘要 → 结果摘要。两头都可能为空,箭头只在两头都有时出现。 */
function toolSummary(tool: ToolCall): string {
  const args = oneLine(tool.args);
  const result = tool.status === "error" ? oneLine(tool.result) : oneLine(tool.result);
  if (args && result) return `${args} → ${result}`;
  return args || result;
}

type TraceMessage = {
  id: string;
  role: string;
  content: string;
  error?: string | null;
  created_at: string;
  payload: unknown;
};

type MessagePayload = {
  timeline?: AgentTimelineItem[];
  /** 用户消息:随消息一起发出去的上下文(编辑器状态等)。模型收到的是它和正文拼起来的那一份。 */
  context?: string;
  /** 助手消息:这一轮的系统提示快照,**只在它变了的那一轮才有**(见 host._prompt_snapshot)。 */
  prompt?: { system?: string; hash?: string };
  usage?: { duration_seconds?: number; first_token_seconds?: number };
  compaction?: unknown;
};

function readPayload(message: TraceMessage): MessagePayload {
  return (message.payload ?? {}) as MessagePayload;
}

/**
 * 摊平成轮次。
 *
 * 分轮的依据是**这一轮的由头**:用户消息,或者后台任务的回执(job_receipt —— 智能体空闲时一条回执自己
 * 起一轮;忙时攒到下一轮一并交出去)。后续的助手/系统消息都归到它名下。回执是交给模型的输入,画成
 * CONTEXT;还没答的那一轮里接着到的回执、以及它们搭车的那条用户消息,都并进同一轮 —— 后端就是把它们
 * 拼成一份提示词一起交出去的。
 * 会话可能以助手消息开头(历史数据、系统提示),那种情况下先开一轮无提问的轮 —— 丢掉它们
 * 等于轨迹里凭空少几步。
 */
export function buildTurns(
  messages: TraceMessage[],
  streamTimeline: AgentTimelineItem[] = [],
  usageEvents: AgentUsageEvent[] = [],
): TraceTurn[] {
  const turns: TraceTurn[] = [];
  let current: TraceTurn | null = null;

  const openTurn = (prompt: string, context = "", contextMessageId = ""): TraceTurn => {
    const turn: TraceTurn = {
      turn: turns.length + 1,
      prompt: "",
      events: [],
      messageIds: [],
      usage: null,
      durationSeconds: null,
      firstTokenSeconds: null,
      startedAt: null,
      toolSeconds: null,
    };
    turns.push(turn);
    askIn(turn, prompt, context, contextMessageId);
    return turn;
  };

  const askIn = (turn: TraceTurn, prompt: string, context: string, contextMessageId: string): void => {
    turn.prompt = prompt;
    // **上下文排在提问之前** —— 模型实际收到的就是这个次序:后端发出去的是
    // `_prompt_with_context()`,拼出来是「上下文 \n\n 用户消息:正文」,不是反过来。
    // 单独成条是因为它不是用户打的字,而「它凭什么知道我选中了哪个素材」的答案往往就在这儿。
    if (context) {
      turn.events.push({
        key: `${contextMessageId}:context`,
        turn: turn.turn,
        step: 0,
        kind: "context",
        messageId: contextMessageId,
        summary: oneLine(context),
        text: context,
        startedAt: null,
        durationSeconds: null,
      });
    }
    // 提问是这一轮的由头。无提问的轮(历史数据里以助手消息开头的会话)不造一条空的出来。
    if (prompt) {
      turn.events.push({
        key: `turn-${turn.turn}:user`,
        turn: turn.turn,
        step: 0,
        kind: "user",
        messageId: "",
        summary: oneLine(prompt),
        text: prompt,
        startedAt: null,
        durationSeconds: null,
      });
    }
  };

  //: 当前这一轮有没有助手消息了。没答之前接着到的回执 / 用户消息还属于这一轮。
  let answered = false;

  const pushTimeline = (turn: TraceTurn, timeline: AgentTimelineItem[] | undefined, messageId: string) => {
    for (const item of timeline ?? []) {
      if (item.type === "tool") {
        const tool = item.tool;
        turn.events.push({
          key: `${messageId}:${turn.events.length}`,
          turn: turn.turn,
          step: turn.events.length + 1,
          kind: "tool",
          messageId,
          name: tool.name,
          summary: toolSummary(tool),
          tool,
          startedAt: parseTime(tool.usage?.started_at),
          durationSeconds: typeof tool.usage?.duration_seconds === "number" ? tool.usage.duration_seconds : null,
          status: tool.status,
        });
      } else if (item.type === "subtool") {
        // 子智能体内部的一步。**耗时不计入工具总时长**(见 traceStats):它发生在父
        // run_subagent 的计时里,双计会把「工具 2m」虚增将近一倍。
        const tool = item.tool;
        turn.events.push({
          key: `${messageId}:${turn.events.length}`,
          turn: turn.turn,
          step: turn.events.length + 1,
          kind: "subtool",
          messageId,
          name: tool.name,
          summary: toolSummary(tool),
          tool,
          startedAt: parseTime(tool.usage?.started_at),
          durationSeconds: typeof tool.usage?.duration_seconds === "number" ? tool.usage.duration_seconds : null,
          status: tool.status,
        });
      } else if (item.type === "hook") {
        // 规矩在这一轮里做过的事:和工具同一条道(lane),有真开始时间和用时。
        const hook = item.hook;
        turn.events.push({
          key: `${messageId}:${turn.events.length}`,
          turn: turn.turn,
          step: turn.events.length + 1,
          kind: "hook",
          messageId,
          name: hook.label,
          summary: [hook.tool, hook.output].filter(Boolean).map((part) => oneLine(String(part))).join(" → "),
          hook,
          startedAt: parseTime(hook.usage?.started_at),
          durationSeconds: typeof hook.usage?.duration_seconds === "number" ? hook.usage.duration_seconds : null,
          status: hook.status === "running" ? "running" : hook.status === "ok" || hook.status === "started" ? "done" : "error",
        });
      } else if (item.type === "thinking") {
        turn.events.push({
          key: `${messageId}:${turn.events.length}`,
          turn: turn.turn,
          step: turn.events.length + 1,
          kind: "thinking",
          messageId,
          summary: oneLine(item.text),
          text: item.text,
          startedAt: null,
          durationSeconds: null,
        });
      } else if (item.type === "text" && item.text) {
        turn.events.push({
          key: `${messageId}:${turn.events.length}`,
          turn: turn.turn,
          step: turn.events.length + 1,
          kind: "text",
          messageId,
          summary: oneLine(item.text),
          text: item.text,
          startedAt: null,
          durationSeconds: null,
        });
      }
    }
  };

  for (const message of messages) {
    const payload = readPayload(message);
    if (message.role === JOB_RECEIPT_ROLE) {
      if (!current || answered) current = openTurn("");
      answered = false;
      current.events.push({
        key: `${message.id}:receipt`,
        turn: current.turn,
        step: 0,
        kind: "context",
        messageId: message.id,
        summary: oneLine(message.content),
        text: message.content,
        startedAt: null,
        durationSeconds: null,
      });
      current.messageIds.push(message.id);
      continue;
    }
    if (message.role === "user") {
      const ridesWithReceipts =
        current !== null && !answered && !current.prompt && current.events.every((event) => event.kind === "context");
      if (current && ridesWithReceipts) askIn(current, message.content, payload.context ?? "", message.id);
      else current = openTurn(message.content, payload.context ?? "", message.id);
      answered = false;
      current.messageIds.push(message.id);
      continue;
    }
    if (!current) current = openTurn("");

    if (message.role === "system") {
      // 压缩标记:它不是一步执行,但「从这里往前被整理过」是读轨迹时必须看见的事。
      if (payload.compaction) {
        current.events.push({
          key: `${message.id}:compaction`,
          turn: current.turn,
          step: current.events.length + 1,
          kind: "compaction",
          messageId: message.id,
          summary: "",
          startedAt: parseTime(message.created_at),
          durationSeconds: null,
        });
      }
      continue;
    }

    current.messageIds.push(message.id);
    answered = true;
    // 系统提示插到**这一轮最前面**,因为模型收到的顺序就是它在最先 —— 线上它是 messages[0]
    // (pi-ai 的 openai-completions 先 push system,再遍历消息;Anthropic 那条路是顶层 system
    // 字段)。它存在助手消息的 payload 里只是**存储位置**,不是发生顺序:跟着存储位置渲染
    // 会把它画在提问之后,读起来就成了「问完之后才注入系统提示」。只有变化的那一轮才有这条。
    if (payload.prompt?.system) {
      current.events.unshift({
        key: `${message.id}:system`,
        turn: current.turn,
        step: 0,
        kind: "system",
        messageId: message.id,
        summary: oneLine(payload.prompt.system),
        text: payload.prompt.system,
        startedAt: null,
        durationSeconds: null,
      });
    }

    pushTimeline(current, payload.timeline, message.id);

    // 失败轮:错误本身就是这一轮的结局,得在轨迹上占一行,而不是让这轮看起来只是短了点。
    if (message.error) {
      current.events.push({
        key: `${message.id}:error`,
        turn: current.turn,
        step: current.events.length + 1,
        kind: "error",
        messageId: message.id,
        summary: oneLine(message.error),
        text: message.error,
        startedAt: null,
        durationSeconds: null,
        status: "error",
      });
    }
    // 没有 timeline 的老消息(payload 里只有 content):正文本身就是这一轮唯一的一步。
    if (!payload.timeline?.length && !message.error && message.content) {
      current.events.push({
        key: `${message.id}:content`,
        turn: current.turn,
        step: current.events.length + 1,
        kind: "text",
        messageId: message.id,
        summary: oneLine(message.content),
        text: message.content,
        startedAt: null,
        durationSeconds: null,
      });
    }

    const firstToken = payload.usage?.first_token_seconds;
    if (typeof firstToken === "number" && current.firstTokenSeconds == null) {
      current.firstTokenSeconds = firstToken;
    }
    const duration = payload.usage?.duration_seconds;
    if (typeof duration === "number") {
      current.durationSeconds = (current.durationSeconds ?? 0) + duration;
      // 轮开始 = 助手消息落库时间往前推一个轮时长。比用 user 消息的时间准:排队的消息可能
      // 在几分钟前就打好了,那段等待不属于这一轮的执行。
      const finished = parseTime(message.created_at);
      if (finished != null && current.startedAt == null) current.startedAt = finished - duration * 1000;
    }
  }

  // 正在跑的这一轮:流里的时间线还没落库,但它恰恰是最该被看见的一段。
  if (streamTimeline.length > 0) {
    const turn = current ?? openTurn("");
    pushTimeline(turn, streamTimeline, "stream");
  }

  for (const turn of turns) {
    // step 最后统一编号:系统提示那条是**插到队首**的,一插队,按 push 顺序算出来的序号
    // 就全错位了。序号跟着显示走 —— 而显示顺序现在就是模型实际收到的顺序。
    turn.events.forEach((event, index) => {
      event.step = index + 1;
    });
    // 轮级 token:把这一轮涉及的消息对应的用量事件加起来。一条都没有 = 未知,不是 0 ——
    // 会话可能根本没开计量,那和「这一轮没花 token」是两回事。
    const own = usageEvents.filter((event) => event.agent_message_id && turn.messageIds.includes(event.agent_message_id));
    if (own.length > 0) {
      const summary = summarizeMessageUsage(own);
      const cacheRead = cacheTokens(own, "cache_read");
      turn.usage = {
        input: summary.inputTokens,
        output: summary.outputTokens,
        cacheRead,
        cacheHit: cacheHitRatio(summary.inputTokens, cacheRead, cacheTokens(own, "cache_write")),
      };
    }
    const durations = turn.events
      .filter((event) => event.kind === "tool")
      .map((event) => event.durationSeconds)
      .filter((value): value is number => typeof value === "number");
    turn.toolSeconds = durations.length > 0 ? durations.reduce((a, b) => a + b, 0) : null;
  }
  return turns;
}

/**
 * 会话级统计。
 *
 * `llmSeconds` 是**减出来的**:总墙钟减去工具占用。它不是独立测量 —— 后端只逐轮记了总耗时、
 * 逐工具记了各自耗时,中间没有第三个计时器。绝大多数时候这个差就是「等模型」,但它也吃掉了
 * 序列化、落库这些零碎。渲染层把它标成「模型(推算)」,不假装它是测出来的。
 *
 * 首 token 延迟、每秒 token 数**不在这里** —— 后端没记这两个数,凑一个出来只会得到一个看着
 * 精确的假数字。要它们得先在 host 里打点。
 */
export function traceStats(
  turns: TraceTurn[],
  usageEvents: AgentUsageEvent[],
  live: TraceLiveClock | null = null,
): TraceStats {
  const events = turns.flatMap((turn) => turn.events);
  // **只算顶层工具**:subtool 的时间发生在父 run_subagent 的计时里,一起累计会把
  // 「工具 2m」虚增将近一倍 —— 同一段时间被父子各记了一遍。
  const toolEvents = events.filter((event) => event.kind === "tool");

  const turnDurations = turns
    .map((turn) => turn.durationSeconds)
    .filter((value): value is number => typeof value === "number");
  // 进行中的那一轮按已用时长计入:它就是此刻最该被看见的一段。
  if (live) turnDurations.push(live.turnSeconds);
  const totalSeconds = turnDurations.length > 0 ? turnDurations.reduce((a, b) => a + b, 0) : null;

  const toolDurations = toolEvents
    .map((event) => event.durationSeconds ?? runningToolSeconds(event, live))
    .filter((value): value is number => typeof value === "number");
  const toolSeconds = toolEvents.length === 0 ? 0 : toolDurations.length > 0 ? toolDurations.reduce((a, b) => a + b, 0) : null;

  // 两个数都得有才谈得上相减。夹到 0:工具可能并行,减出负数只说明"几乎全在工具里"。
  const llmSeconds =
    totalSeconds != null && toolSeconds != null ? Math.max(0, totalSeconds - toolSeconds) : null;

  const usage = summarizeMessageUsage(usageEvents);
  const hasUsage = usageEvents.length > 0;
  const cacheReadTokens = cacheTokens(usageEvents, "cache_read");
  const inputTokens = hasUsage ? usage.inputTokens : null;
  const outputTokens = hasUsage ? usage.outputTokens : null;
  const cacheBase = (cacheReadTokens ?? 0) + (inputTokens ?? 0);

  // 首 token:只有记到了的轮才参与平均。混入没记的轮(当 0 算)会把这个数拉向零,
  // 而那恰恰是最容易被当成「很快」误读的方向。
  const firstTokens = turns
    .map((turn) => turn.firstTokenSeconds)
    .filter((value): value is number => typeof value === "number");
  // 出字时间 = 轮时长 − 首 token 延迟。**两个数都得来自同一轮**,否则这个商没有意义。
  let decodeSeconds = 0;
  for (const turn of turns) {
    if (typeof turn.durationSeconds === "number" && typeof turn.firstTokenSeconds === "number") {
      decodeSeconds += Math.max(0, turn.durationSeconds - turn.firstTokenSeconds);
    }
  }

  return {
    turns: turns.length,
    steps: events.length,
    toolCalls: toolEvents.length,
    failedToolCalls: toolEvents.filter((event) => event.status === "error").length,
    toolSeconds,
    totalSeconds,
    llmSeconds,
    inputTokens,
    outputTokens,
    cacheReadTokens,
    // 一个 token 都没有的会话谈不上命中率 —— 那是「还没跑过」,不是「命中 0%」。
    cacheHitRate: cacheReadTokens != null && cacheBase > 0 ? cacheReadTokens / cacheBase : null,
    firstTokenSeconds: firstTokens.length > 0 ? firstTokens.reduce((a, b) => a + b, 0) / firstTokens.length : null,
    firstTokenSamples: firstTokens.length,
    outputTokensPerSecond: outputTokens != null && outputTokens > 0 && decodeSeconds > 0 ? outputTokens / decodeSeconds : null,
  };
}

/** 还在跑的工具已经跑了多久。没有时钟、没有开始时间、或已经结束(结束的自带耗时)都不推算。 */
function runningToolSeconds(event: TraceEvent, live: TraceLiveClock | null): number | null {
  if (!live || event.status !== "running" || event.startedAt == null) return null;
  return Math.max(0, (live.now - event.startedAt) / 1000);
}

/**
 * 用量事件里的缓存 token。后端按 cache_read_token / cache_write_token 计量(domain/billing/usage)。
 *
 * **一条都没报过就是 null,不是 0。** 不是每个供应商都回缓存字段;当 0 算的话,命中率会稳稳
 * 显示成「0%」—— 一个看起来是结论的数字,实际上只是「这家没告诉我们」。这两句话得让人分得开。
 */
/**
 * 这一轮的提示词里有多少是从缓存读的(ADR 0126 决定 2)。分母是**提示词总量** = input + 缓存读 + 缓存写
 * (三者不相交，和统计页的命中率同一个算法，见后端 billing/usage),不含补全 —— 否则比例随回答长短漂移。
 * 供应商没报缓存读 = 未知(null),不是 0%。
 */
function cacheHitRatio(input: number | null, cacheRead: number | null, cacheWrite: number | null): number | null {
  if (cacheRead === null) return null;
  const prompt = (input ?? 0) + cacheRead + (cacheWrite ?? 0);
  return prompt > 0 ? cacheRead / prompt : null;
}

function cacheTokens(events: AgentUsageEvent[], prefix: "cache_read" | "cache_write"): number | null {
  let total = 0;
  let reported = false;
  for (const event of events) {
    for (const key of [`${prefix}_token`, `${prefix}_tokens`]) {
      const value = (event.units ?? {})[key];
      if (typeof value === "number" && Number.isFinite(value)) {
        total += value;
        reported = true;
        break;
      }
    }
  }
  return reported ? Math.round(total) : null;
}
