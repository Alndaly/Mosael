/**
 * 工具前后的 hooks(ADR 0126 决定 4)。
 *
 * hooks 是工作区的规矩,由人在「设置 → 智能体 → Hooks」里定,规矩本身和怎么跑都在后端
 * (backend/app/domain/agent/hooks)。这里只做一件事:在每个工具的出口,调之前问一次 `before_tool`、
 * 交回之后报一次 `after_tool`。挂在 `buildAllTools` 出口(和落盘同一处),所以内置、插件、经能力目录
 * 转手的工具都经过它;经 `run_capability` 转手的,报的是**真正被调的那个**名字和参数 —— 规矩写的是
 * `host_edit_file`,不是 `run_capability`。
 *
 * - 这一轮哪几个时刻有 hook,开轮时问一次(`GET /api/agent/hooks/moments`);没有就原样返回,一个请求都不多发;
 * - `before_tool` 拦下 = 这次调用以错误结束,错误就是后端给的那句(哪条 hook、它的 stderr),模型据此改做法;
 * - `after_tool` 只报不改:结果原样交还;
 * - 问后端本身失败(网络、后端重启)不拦 —— hooks 出岔子只在时间线上记一笔,不该让工具跟着坏。
 */
import type { AgentTool, AgentToolResult } from "@earendil-works/pi-agent-core";

import { log } from "./protocol.js";

export type ToolHookMoment = "before_tool" | "after_tool";

export interface HookFireRequest {
  moment: ToolHookMoment;
  tool_name: string;
  tool_call_id: string;
  tool_input: unknown;
  tool_response?: unknown;
  tool_failed?: boolean;
}

export interface HookVerdict {
  blocked: boolean;
  reason?: string;
}

/** 触发一次;由调用方注入(测试里换成内存里的一份)。 */
export type FireHook = (body: HookFireRequest, signal?: AbortSignal) => Promise<HookVerdict>;

/** 交回之后报给 hook 的结果最多带这么多字。超长的结果另有落盘(spill.ts),hook 要全文就自己去读工具的产物。 */
export const HOOK_RESULT_CHARS = 20_000;

/** 经能力目录转手的这几个:规矩看的是它们转手的那个工具。 */
const FORWARDING_TOOLS = new Set(["run_capability", "run_read_capability"]);

/** 这一次真正被调的工具名和参数。 */
export function calledTool(name: string, params: unknown): { name: string; input: unknown } {
  if (!FORWARDING_TOOLS.has(name)) return { name, input: params ?? {} };
  const body = (params ?? {}) as { name?: unknown; arguments?: unknown };
  return { name: String(body.name ?? "").trim() || name, input: body.arguments ?? {} };
}

function resultText(result: AgentToolResult<unknown>): string {
  const text = result.content
    .filter((block): block is Extract<typeof block, { type: "text" }> => block.type === "text")
    .map((block) => block.text)
    .join("\n");
  return text.length > HOOK_RESULT_CHARS ? `${text.slice(0, HOOK_RESULT_CHARS)}\n…` : text;
}

async function quietly(fire: FireHook, body: HookFireRequest, signal?: AbortSignal): Promise<HookVerdict> {
  try {
    return await fire(body, signal);
  } catch (error) {
    log(`could not fire ${body.moment} hooks for ${body.tool_name}; going on:`, String(error));
    return { blocked: false };
  }
}

/** 给一批工具套上工具前后的 hooks。`moments` 为空就原样返回。 */
export function withToolHooks(tools: AgentTool[], moments: ReadonlySet<ToolHookMoment>, fire: FireHook): AgentTool[] {
  if (moments.size === 0) return tools;
  return tools.map((tool) => ({
    ...tool,
    execute: async (toolCallId, params, signal, onUpdate) => {
      const called = calledTool(tool.name, params);
      const base = { tool_name: called.name, tool_call_id: toolCallId, tool_input: called.input };
      if (moments.has("before_tool")) {
        const verdict = await quietly(fire, { moment: "before_tool", ...base }, signal);
        if (verdict.blocked) throw new Error(verdict.reason || `A hook blocked ${called.name}.`);
      }
      if (!moments.has("after_tool")) return tool.execute(toolCallId, params, signal, onUpdate);
      let result: AgentToolResult<unknown>;
      try {
        result = await tool.execute(toolCallId, params, signal, onUpdate);
      } catch (error) {
        await quietly(fire, { moment: "after_tool", ...base, tool_response: String(error), tool_failed: true }, signal);
        throw error;
      }
      await quietly(fire, { moment: "after_tool", ...base, tool_response: resultText(result) }, signal);
      return result;
    },
  }));
}
