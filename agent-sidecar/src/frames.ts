/**
 * 一轮结束时回给后端的公共负载。
 *
 * 两个终态(`turn_done` / `aborted`)除了「结局」不同,负载完全一样 —— 所以只从一处造。
 * 分开写就会漂:`aborted` 曾经只回 turnId,结果是用户按停止后模型忘掉自己刚调过的工具,
 * 下一轮重做一遍已经落库的副作用。
 */
import type { PiTurnResult } from "./pi.js";
import type { TurnPayload } from "./protocol.js";

export function turnPayload(result: PiTurnResult): TurnPayload {
  return {
    text: result.text,
    sessionState: result.sessionState,
    usage: result.usage,
    context: result.context,
    compaction: result.compaction ?? null,
  };
}
