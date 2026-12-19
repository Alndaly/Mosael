/**
 * 供应商那头断了一下(流中途断开、过载、限流、网关超时),**接着跑,而不是把整轮作废**。
 *
 * pi 的循环把这种失败记成一条 `stopReason: "error"` 的助手消息,然后安静收尾。一轮可以干上二十分钟、调几十次工具;
 * 第 21 分钟供应商断一次,前面的活都在,却没有人接着往下做 —— 用户看到的是「执行失败,请稍后重试」
 * (真机上 Kimi 回 `server_interrupted`,一支片子改到一半就停在那里)。
 *
 * 接法分两种,区别在断之前**有没有说出字来**:
 *   - 没说出来:这条失败的消息去掉,从它前面那一步原样重发;
 *   - 说了一半:用户已经看到了,不能让它从头再说一遍。说出来的留成普通消息,再告诉模型从断处接着说。
 * 断掉的那次请求里没写完的工具调用一律没有执行过,两种接法都不会把同一件事做两遍。
 *
 * 连着断 `MAX_RESUMES` 次、中间一步都没跑成,就不再试,错误照常报出来。中间跑成过一步就重新计数:长任务里隔一阵断一次
 * 不该攒着算。鉴权、模型不存在、额度用完这类重试没有用的,一次都不试(pi 的 `isRetryableAssistantError` 分得清)。
 */
import { isRetryableAssistantError } from "@earendil-works/pi-ai";
import type { Agent, AgentMessage } from "@earendil-works/pi-agent-core";

import { log } from "./protocol.js";
import { spentIn } from "./usage.js";

/** 连着断几次才放弃;每次等的时间翻倍(1、2、4 秒)。 */
export const MAX_RESUMES = 3;
const FIRST_DELAY_MS = 1_000;
/** 等的时候多久看一眼用户按没按停止。 */
const STOP_CHECK_MS = 100;

/** pi 还不认识的那几种「断了一下」:Kimi 在流的末尾给 `finish_reason: "server_interrupted"`。 */
const INTERRUPTED_FINISH_REASONS = /finish_reason: server_interrupted\b/;

type AssistantRecord = { role?: string; stopReason?: string; errorMessage?: string; content?: unknown };

export function wasInterrupted(message: unknown): boolean {
  const record = message as AssistantRecord | undefined;
  if (record?.role !== "assistant" || record.stopReason !== "error") return false;
  return (
    INTERRUPTED_FINISH_REASONS.test(record.errorMessage ?? "") ||
    isRetryableAssistantError(message as Parameters<typeof isRetryableAssistantError>[0])
  );
}

function saidIn(message: unknown): string {
  const content = (message as AssistantRecord).content;
  if (!Array.isArray(content)) return "";
  return content
    .map((part: { type?: string; text?: string }) => (part.type === "text" ? part.text ?? "" : ""))
    .join("");
}

async function pause(ms: number, stopped: () => boolean): Promise<void> {
  const until = Date.now() + ms;
  while (Date.now() < until && !stopped()) await new Promise((resolve) => setTimeout(resolve, STOP_CHECK_MS));
}

/**
 * 跑 `run`(一次 `agent.prompt(…)`),供应商断了就接着跑到底。
 * 返回被去掉的那几次失败请求的用量 —— 供应商照样收费,而消息已经不在 `agent.state` 里,调用方得另外加上。
 */
export async function runThroughInterruptions(
  agent: Agent,
  run: () => Promise<void>,
  stopped: () => boolean,
): Promise<Record<string, number>> {
  const dropped: AgentMessage[] = [];
  let resumes = 0;
  await run();
  for (;;) {
    const messages = agent.state.messages;
    const broken = messages.at(-1);
    if (!broken || !wasInterrupted(broken) || stopped() || resumes >= MAX_RESUMES) return spentIn(dropped);
    const delay = FIRST_DELAY_MS * 2 ** resumes;
    resumes += 1;
    log(`provider interrupted (${(broken as AssistantRecord).errorMessage}); resume ${resumes}/${MAX_RESUMES} in ${delay}ms`);
    await pause(delay, stopped);
    if (stopped()) return spentIn(dropped);

    const before = messages.slice(0, -1);
    const said = saidIn(broken);
    let resumedFrom: number;
    if (said.trim()) {
      const { errorMessage: _resolved, ...rest } = broken as unknown as Record<string, unknown>;
      const kept = { ...rest, stopReason: "stop", content: [{ type: "text", text: said }] } as unknown as AgentMessage;
      agent.state.messages = [...before, kept];
      resumedFrom = agent.state.messages.length;
      await agent.prompt("【系统】你上一条回复说到一半,和模型服务的连接断了。请从断处直接接着做,不要重复已经说过的内容;如果刚才正要调用工具,请重新完整地发起调用。");
    } else {
      dropped.push(broken);
      agent.state.messages = before;
      resumedFrom = before.length;
      await agent.continue();
    }
    const progressed = agent.state.messages
      .slice(resumedFrom)
      .some((message) => message.role === "assistant" && (message as AssistantRecord).stopReason !== "error");
    if (progressed) resumes = 0;
  }
}
