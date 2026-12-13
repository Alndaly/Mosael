/**
 * 超长的工具结果落盘，模型按需回查(ADR 0126 决定 6)。
 *
 * 一次工具结果的文字超过 SPILL_CHARS,全文交给后端存成文件(`POST /api/agent/tool-results`,
 * 见 backend/app/domain/agent/tool_results.py),模型看到的换成**开头 + 结尾 + 一行说明**:多长、
 * 存成了哪个 `result_id`、用 `read_tool_result` 怎么翻。
 *
 * 和 `pi.ts` 的 `guardRunawayTurn` 是两道闸，各管一件事:那一道管「整个请求装不装得下」,
 * 在发送副本上按窗口裁，被裁的部分模型要不回来;这一道管「单个结果别一次塞进来」,
 * 而且留了回头路。挂在 `buildAllTools` 出口，所以内置、插件、经能力目录转手的工具都经过它，
 * 子智能体拿到的只读工具也是同一批。
 *
 * `details`(给界面的那份)原样保留，只多一个 `spilled` —— 界面照旧画得出完整结果，并标明模型只看了头尾。
 */
import type { AgentTool, AgentToolResult } from "@earendil-works/pi-agent-core";

import { log } from "./protocol.js";

/** 文字超过这么多字就落盘。约六七千 token:一次结果占掉窗口的一小块是正常的，再大就该翻着看了。 */
export const SPILL_CHARS = 24_000;
/** 留给模型的开头。大多数结果的结构(字段名、前几条)在开头就看得出来。 */
export const HEAD_CHARS = 8_000;
/** 留给模型的结尾。日志、报错、汇总常在最后。 */
export const TAIL_CHARS = 2_000;

export interface SpilledResult {
  result_id: string;
  chars: number;
  lines: number;
}

/** 把全文交给后端存下;由调用方注入(测试里换成内存里的一份)。 */
export type StoreResult = (text: string, signal?: AbortSignal) => Promise<SpilledResult>;

type TextBlock = Extract<AgentToolResult<unknown>["content"][number], { type: "text" }>;

function isText(block: AgentToolResult<unknown>["content"][number]): block is TextBlock {
  return block.type === "text";
}

/** 模型在开头与结尾之间、以及末尾看到的那几句。英文：和工具说明同一种语言。 */
function preview(text: string, stored: SpilledResult): string {
  const omitted = text.length - HEAD_CHARS - TAIL_CHARS;
  return (
    `${text.slice(0, HEAD_CHARS)}\n\n…[${omitted.toLocaleString("en-US")} characters omitted]…\n\n${text.slice(-TAIL_CHARS)}\n\n` +
    `[This result is ${stored.chars.toLocaleString("en-US")} characters (${stored.lines.toLocaleString("en-US")} lines); ` +
    `you saw only its start and end. The full text is stored as result_id="${stored.result_id}". ` +
    "Call read_tool_result with that id and a line offset or a search pattern to read the part you need — " +
    "do not guess the omitted part and do not re-run the tool just to see it.]"
  );
}

/** 一次结果：不长就原样返回;长了存盘、换成预览。存不下就原样给 —— 发送前那道闸照旧兜底。 */
export async function spillResult<T>(
  result: AgentToolResult<T>,
  store: StoreResult,
  signal?: AbortSignal,
): Promise<AgentToolResult<T>> {
  const text = result.content.filter(isText).map((block) => block.text).join("\n");
  if (text.length <= SPILL_CHARS) return result;
  let stored: SpilledResult;
  try {
    stored = await store(text, signal);
  } catch (error) {
    log("could not store a long tool result; sending it as is:", String(error));
    return result;
  }
  const details = (result.details && typeof result.details === "object" ? result.details : {}) as Record<string, unknown>;
  return {
    ...result,
    content: [{ type: "text", text: preview(text, stored) }, ...result.content.filter((block) => !isText(block))],
    details: { ...details, spilled: stored } as T,
  };
}

/** 给一批工具都套上落盘。 */
export function spillLargeResults(tools: AgentTool[], store: StoreResult): AgentTool[] {
  return tools.map((tool) => ({
    ...tool,
    execute: async (toolCallId, params, signal, onUpdate) =>
      spillResult(await tool.execute(toolCallId, params, signal, onUpdate), store, signal),
  }));
}
