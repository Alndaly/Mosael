/**
 * 一轮结束时回给后端的公共负载。
 *
 * 三个终态(`turn_done` / `aborted` / `error`)共用同一份可选负载 —— 只在「有没有 text」上不同。
 * 分开写就会漂:`aborted` 曾经只回 turnId,结果是用户按停止后模型忘掉自己刚调过的工具,
 * 下一轮重做一遍已经落库的副作用;`error` 曾经少 `compaction`,结果是「压缩过之后才失败」的那一轮
 * 没人知道早期消息已经被摘要掉了。所以这些字段只从这一处造。
 */
import type { PiTurnResult } from "./pi.js";
import type { TerminalPayload, TurnPayload } from "./protocol.js";

export function terminalPayload(result: PiTurnResult): TerminalPayload {
  return {
    sessionState: result.sessionState,
    usage: result.usage,
    context: result.context,
    compaction: result.compaction ?? null,
    ...(result.subagentUsage ? { subagentUsage: result.subagentUsage } : {}),
  };
}

export function turnPayload(result: PiTurnResult): TurnPayload {
  return {
    text: result.text,
    ...terminalPayload(result),
    // TerminalPayload 里 `sessionState` 可缺(`error` 拿不到时确实无从补起);跑完的一轮一定有。
    sessionState: result.sessionState,
  };
}
