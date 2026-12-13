/**
 * Mosael agent sidecar — entry point (S1 scaffold).
 *
 * A long-lived Node process the Python backend spawns once and drives over
 * stdio (see protocol.ts). It will embed pi's `Agent` (pi-agent-core) to run
 * turns, bridge Mosael's tools, and stream events back. S1 only proves the
 * transport: it echoes each run_turn's prompt back as streamed text. pi is
 * wired in S2.
 */
import * as readline from "node:readline";

import type { Agent } from "@earendil-works/pi-agent-core";

import { answerAuthPrompt, runAuthLogin } from "./auth.js";
import {
  log,
  send,
  type CompactRequest,
  type GatewayCompletionRequest,
  type RefreshCredentialRequest,
  type Request,
} from "./protocol.js";
import { watchParent } from "./lifetime.js";
import { installProxyFromEnv } from "./proxy.js";
import { SteerLedger } from "./steerQueue.js";
import { refreshCredential, runCompaction, runGatewayCompletion, runPiTurn } from "./pi.js";
import { buildAllTools } from "./tools.js";
import { describeError } from "./errors";
import { terminalPayload, turnPayload } from "./frames.js";

/**
 * Turns currently running, so a later frame can reach into one.
 *
 * Steering is only meaningful while a turn is in flight, which means the Agent has to be
 * addressable from outside the call that is awaiting it.
 */
const active = new Map<string, Agent>();
/** 已经派发、还没结束的轮次 —— 用来回答「你要停的那一轮到底还在不在」。 */
const running = new Set<string>();
/**
 * 在 Agent 就绪**之前**就被按了停止的轮次。
 *
 * `active` 要到 `onAgentReady` 才写,而那发生在 `await buildAllTools(...)`(一次 HTTP)之后。
 * 那几百毫秒里来的 abort 原先落进空里**一声不吭**,后端却把它当成停住了 —— 界面显示已停止,
 * 那一轮继续跑到底。把意图记下来,就绪时立刻兑现。
 */
const abortPending = new Set<string>();
/**
 * 用户按过「停止」的轮次(收到 abort 帧时它还在跑)。runPiTurn 据此把这一轮记成「停止」而不是「失败」——
 * 停在工具执行中时,pi 自己的标记认不出来(见 pi.ts 的 `wasStopped`)。
 */
const stopped = new Set<string>();

/** 进行中的登录:loginId -> 取消开关。授权可能持续几分钟,用户随时可能关掉弹窗。 */
const logins = new Map<string, AbortController>();

/**
 * 每个还在跑的轮次的插话账本(turnId -> 账本)。
 *
 * 「整队重新声明」是重新入队,不记账就会把已经被模型读走的那几条再排一遍 —— 同一句话在上下文里出现两遍。
 * 轮次结束时连同 active 一起丢掉:下一轮的 id 不会复用,留着只会跟着进程长。
 */
const steerLedgers = new Map<string, SteerLedger>();

function steerLedger(turnId: string): SteerLedger {
  let ledger = steerLedgers.get(turnId);
  if (!ledger) {
    ledger = new SteerLedger();
    steerLedgers.set(turnId, ledger);
  }
  return ledger;
}

async function handleRunTurn(msg: Extract<Request, { type: "run_turn" }>): Promise<void> {
  const { turnId, prompt } = msg;
  // 订阅计划(piProvider)没有用户填的 baseUrl —— 端点在 pi 的 Provider 定义里。
  if ((msg.provider?.baseUrl || msg.provider?.piProvider) && msg.model) {
    const tools = await buildAllTools(msg.apiBase, msg.token, msg.workspaceId, {
      // 等人批卡 / 作答的时间不算进这一轮的总时限:后端收到这两拍就停表、接着走(见 pi_client 的 awaiting_user)。
      onAwaitingUser: (waiting) => send({ type: "awaiting_user", turnId, waiting }),
    });
    const result = await runPiTurn(
      {
        systemPrompt: msg.systemPrompt,
        prompt,
        images: (msg.images ?? []).map((image) => ({ type: "image" as const, ...image })),
        provider: msg.provider,
        model: msg.model,
        tools,
        apiBase: msg.apiBase,
        token: msg.token,
        sessionState: msg.sessionState,
        forceCompact: msg.forceCompact,
        thinkingLevel: msg.thinkingLevel,
        promptCacheKey: msg.promptCacheKey,
        subagent: msg.subagent,
        wasStopped: () => stopped.has(turnId),
        onAgentReady: (agent) => {
          active.set(turnId, agent);
          // 就绪之前按下的停止,在这里兑现 —— 否则那几百毫秒里「按了等于没按」。
          if (abortPending.delete(turnId)) agent.abort();
        },
      },
      {
        onDelta: (delta) => send({ type: "text_delta", turnId, delta }),
        onThinking: (delta) => send({ type: "thinking_delta", turnId, delta }),
        onThinkingEnd: () => send({ type: "thinking_end", turnId }),
        onToolStart: (toolCallId, name, args) => send({ type: "tool_start", turnId, toolCallId, name, args }),
        onToolEnd: (toolCallId, result, isError) => send({ type: "tool_end", turnId, toolCallId, result, isError }),
        // 子智能体的每一步。result 原样带上 —— 截断是展示层的事,传输层截了就再也补不回来。
        onSubtool: (event) => send({ type: "subtool", turnId, ...event }),
        onSubagentResult: (parentCallId, archive) => send({ type: "subagent_result", turnId, parentCallId, archive }),
        onSteerApplied: (steerId) => {
          // 先记账再回传:重新声明的判定看的是这份账本,晚一拍就可能把已经读过的再排一遍。
          steerLedger(turnId).recordApplied(steerId);
          send({ type: "steer_applied", turnId, steerId });
        },
      },
    );
    if (result.aborted) send({ type: "aborted", turnId, ...turnPayload(result) });
    // 失败就是失败。尤其 stopReason=length 只挤出「我」这类碎片时，不能把非空当作成功。
    else if (result.errorMessage) {
      // 和 turn_done / aborted 交同一份负载:这一轮**跑过**,只是结果是错的。丢掉 sessionState 等于让
      // 后端把记忆回滚到上一次成功,而那几次工具调用的副作用是真的留在库里了;丢掉 compaction
      // 等于让「压缩过之后才失败」的那一轮悄悄少了一句「早期消息已经摘要掉了」。
      send({
        type: "error",
        turnId,
        message: result.errorMessage,
        code: result.errorCode,
        ...terminalPayload(result),
      });
      return;
    }
    send({ type: "turn_done", turnId, ...turnPayload(result) });
    return;
  }
  // 无 provider:退回 echo(便于纯传输测试)
  const text = `「sidecar echo」未提供 provider/model。收到 prompt:${prompt ?? ""}`;
  for (const ch of text) send({ type: "text_delta", turnId, delta: ch });
  send({ type: "turn_done", turnId, text, sessionState: null, usage: { requests: 1 } });
}

async function handleRefreshCredential(msg: RefreshCredentialRequest): Promise<void> {
  const result = await refreshCredential({
    piProvider: msg.piProvider,
    profileId: msg.profileId,
    credential: msg.credential,
    apiBase: msg.apiBase,
    token: msg.token,
  });
  send({ type: "credential_refreshed", turnId: msg.turnId, refreshed: result.refreshed });
}

async function handleGatewayCompletion(msg: GatewayCompletionRequest): Promise<void> {
  const result = await runGatewayCompletion({
    systemPrompt: msg.systemPrompt,
    prompt: msg.prompt,
    images: (msg.images ?? []).map((image) => ({ type: "image" as const, ...image })),
    provider: msg.provider,
    model: msg.model,
    apiBase: msg.apiBase,
    token: msg.token,
    options: msg.options,
  });
  send({ type: "gateway_done", turnId: msg.turnId, text: result.text, usage: result.usage });
}

/** 只压缩不对话。没有 provider/model 就原样回,不假装压过 —— 界面会显示"没有可压缩的内容"。 */
async function handleCompact(msg: CompactRequest): Promise<void> {
  if (!(msg.provider?.baseUrl || msg.provider?.piProvider) || !msg.model) {
    send({ type: "compacted", turnId: msg.turnId, sessionState: msg.sessionState ?? null, compaction: null });
    return;
  }
  const result = await runCompaction({
    provider: msg.provider,
    model: msg.model,
    sessionState: msg.sessionState,
    apiBase: msg.apiBase,
    token: msg.token,
  });
  send({
    type: "compacted",
    turnId: msg.turnId,
    sessionState: result.sessionState,
    context: result.context,
    compaction: result.compaction,
    usage: result.usage,
  });
}

async function main(): Promise<void> {
  // 必须在任何请求之前:setGlobalDispatcher 只影响之后发起的请求。
  installProxyFromEnv();
  // 后端没了就跟着退 —— 见 lifetime.ts:stdin 的 EOF 在两种情况下到不了。
  watchParent({
    ppid: () => process.ppid,
    exit: (code) => process.exit(code),
    log,
    setInterval: (fn, ms) => setInterval(fn, ms),
  });
  const rl = readline.createInterface({ input: process.stdin });
  send({ type: "ready" });
  //: **一次性的请求**:后端写一帧就关 stdin(补全、压缩、刷新凭据 —— 见 backend/app/ai/sidecar/pi_client.py),
  //: 结果只从 stdout 回。读循环结束时它们多半还在路上(一次模型请求要几秒),退出前得等它们把结果写出去 ——
  //: 此前读循环一结束就 exit,这三种请求**一个都送不回结果**,后端只拿到这段启动日志当报错(「写不出来」)。
  //: 对话轮次不在这里:stdin 关了说明后端不要它了,挂着的轮次正是「stdin 关了就退」要甩掉的东西。
  const oneShots = new Set<Promise<unknown>>();
  const oneShot = (work: Promise<unknown>) => {
    oneShots.add(work);
    void work.finally(() => oneShots.delete(work));
  };
  log("started; awaiting run_turn frames on stdin");
  for await (const line of rl) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    let msg: Request;
    try {
      msg = JSON.parse(trimmed) as Request;
    } catch {
      log("ignoring non-JSON line:", trimmed.slice(0, 120));
      continue;
    }
    try {
      if (msg.type === "run_turn") {
        // Deliberately NOT awaited. Awaiting here stops stdin from being read until the turn
        // ends, which would make steer and abort frames — the only frames that matter while a
        // turn is running — impossible to deliver.
        running.add(msg.turnId);
        void handleRunTurn(msg)
          .catch((err) => send({ type: "error", turnId: msg.turnId, message: describeError(err) }))
          .finally(() => {
            active.delete(msg.turnId);
            abortPending.delete(msg.turnId);
            stopped.delete(msg.turnId);
            running.delete(msg.turnId);
            steerLedgers.delete(msg.turnId);
          });
      } else if (msg.type === "gateway_complete") {
        oneShot(
          handleGatewayCompletion(msg).catch((err) => send({ type: "error", turnId: msg.turnId, message: describeError(err) })),
        );
      } else if (msg.type === "steer") {
        const agent = active.get(msg.turnId);
        if (!agent) {
          // The turn finished between the user typing and this frame arriving. Saying so lets
          // the backend send it as an ordinary next turn instead of dropping it.
          send({ type: "steer_queued", turnId: msg.turnId, requestId: msg.requestId, pending: false });
        } else {
          const message = {
            role: "user" as const,
            content: msg.prompt,
            timestamp: Date.now(),
            ...(msg.steerId ? { mosaelSteerId: msg.steerId } : {}),
          };
          if (msg.mode === "follow_up") agent.followUp(message);
          else agent.steer(message);
          if (msg.steerId) steerLedger(msg.turnId).recordQueued(msg.steerId, msg.mode !== "follow_up");
          send({ type: "steer_queued", turnId: msg.turnId, requestId: msg.requestId, pending: true });
        }
      } else if (msg.type === "queue") {
        const agent = active.get(msg.turnId);
        const kept = agent ? steerLedger(msg.turnId).declare(agent, msg.items) : [];
        // 回执带**数量**:声明之后还剩几条。没有在跑的轮次时是 0 —— 队列跟着轮次一起没了,
        // 后端据此如实交代,而不是把「声明后为空」和「没有轮次」压进同一个 false。
        send({ type: "queue_declared", turnId: msg.turnId, requestId: msg.requestId, kept: kept.length });
      } else if (msg.type === "refresh_credential") {
        oneShot(
          handleRefreshCredential(msg).catch((err) => send({ type: "error", turnId: msg.turnId, message: describeError(err) })),
        );
      } else if (msg.type === "compact") {
        // 同样不 await:压缩要调一次模型做摘要,期间 stdin 仍要能收 abort。
        oneShot(handleCompact(msg).catch((err) => send({ type: "error", turnId: msg.turnId, message: describeError(err) })));
      } else if (msg.type === "abort") {
        const agent = active.get(msg.turnId);
        if (running.has(msg.turnId)) stopped.add(msg.turnId);
        if (agent) agent.abort();
        else if (running.has(msg.turnId)) abortPending.add(msg.turnId);
        // 回执:后端据此知道「按下去到底算不算数」。accepted=false 只有一个意思 ——
        // 那一轮已经结束了,没有东西可停(不是错误,界面上不该报)。
        send({ type: "aborted_ack", turnId: msg.turnId, requestId: msg.requestId, accepted: running.has(msg.turnId) });
      } else if (msg.type === "auth_login") {
        const controller = new AbortController();
        logins.set(msg.loginId, controller);
        // 同样不 await:授权要等用户操作,await 会让 stdin 停读,作答帧永远送不进来。
        void runAuthLogin(msg, controller.signal)
          .catch((err) => {
            // 授权失败的原因往往在栈里(某一步 pi 内部拿不到东西),而协议帧只带 message。
            // stderr 是调试通道,不进协议,所以这里可以放全量。
            log("auth login failed:", (err as Error)?.stack ?? String(err));
            send({ type: "error", turnId: msg.loginId, message: describeError(err) });
          })
          .finally(() => logins.delete(msg.loginId));
      } else if (msg.type === "auth_answer") {
        if (!answerAuthPrompt(msg.promptId, msg.answer)) {
          log("no pending auth prompt for", msg.promptId);
        }
      } else if (msg.type === "auth_cancel") {
        logins.get(msg.loginId)?.abort();
      } else {
        log("unknown message type:", (msg as { type?: string }).type ?? "(none)");
      }
    } catch (err) {
      send({ type: "error", turnId: (msg as { turnId?: string }).turnId ?? null, message: describeError(err) });
    }
  }
  // **真的退出**,而不是让 main() 返回。轮次是故意不 await 的,读循环结束时可能还挂着一次
  // 没返回的模型请求 —— 那些 promise 会把事件循环钉住(远端任务的轮询上限是六小时),
  // 于是"stdin 关了就退"这句日志打完,进程还在。
  if (oneShots.size > 0) {
    log(`stdin closed; finishing ${oneShots.size} one-shot request(s) first`);
    await Promise.allSettled([...oneShots]);
  }
  log("stdin closed; exiting");
  //: 等 stdout 写空再退:往管道写是异步的,直接 exit 会把最后那一帧结果截掉。
  process.stdout.write("", () => process.exit(0));
}

main().catch((err) => {
  log("fatal:", err);
  process.exit(1);
});
