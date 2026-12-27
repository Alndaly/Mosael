/**
 * 能力目录的三个入口(ADR 0119)与「这次调用实际执行的是谁」。
 *
 * `run_capability` / `run_read_capability` 只是转手:模型把要用的工具名和参数交给它们,真正执行的是参数里点名的
 * 那个工具。**对外上报工具事件时报的是实际执行的那一个** —— 时间线、确认卡旁的那一行、子智能体的存档、
 * 后端认「这段对话用过哪些工具」都只认实际工具,谁也不必再认识这两个转手的名字。
 *
 * 模型自己的历史(pi 的 messages / adapter_state)不经过这里:那里记的是它真正发出的那次调用,改了它就是篡改历史。
 */

export const CAPABILITY_SEARCH = "capability_search";
export const RUN_CAPABILITY = "run_capability";
export const RUN_READ_CAPABILITY = "run_read_capability";

/** 能力目录自己的名字:`run_capability` 不能把它们当目标(递归)。 */
export const CAPABILITY_ENTRY_NAMES: ReadonlySet<string> = new Set([CAPABILITY_SEARCH, RUN_CAPABILITY, RUN_READ_CAPABILITY]);

const RUNNERS: ReadonlySet<string> = new Set([RUN_CAPABILITY, RUN_READ_CAPABILITY]);

export type InvokedTool = { name: string; args: unknown };

/**
 * 一次工具调用实际执行的工具与参数。
 *
 * 经 `run_capability` / `run_read_capability` 转手的,换成参数里点名的工具和它的 `arguments`;其余原样返回。
 * 点名缺失或指回能力目录自己(执行时会被拒绝)时也原样返回 —— 那次调用就是一次失败的转手,如实显示它。
 */
export function invokedTool(name: string, args: unknown): InvokedTool {
  if (!RUNNERS.has(name) || !args || typeof args !== "object" || Array.isArray(args)) return { name, args };
  const body = args as { name?: unknown; arguments?: unknown };
  const target = typeof body.name === "string" ? body.name.trim() : "";
  if (!target || CAPABILITY_ENTRY_NAMES.has(target)) return { name, args };
  return { name: target, args: body.arguments ?? {} };
}

const TOOL_HINT_LIMIT = 80;

/** 交给 Pi 的 missingToolError 回调。每个智能体只暴露自己这轮拿到的工具。 */
export function missingToolErrorFor(tools: readonly { name: string }[]) {
  return ({ name }: { name: string }): string => {
    const available = tools.map((tool) => tool.name).filter(Boolean);
    const message = `Tool ${name} not found.`;
    if (available.length === 0) return `${message} No tools are available in this turn.`;

    const shown = available.slice(0, TOOL_HINT_LIMIT).join(", ");
    const more = available.length - TOOL_HINT_LIMIT;
    const search = available.includes(CAPABILITY_SEARCH) ? `; call ${CAPABILITY_SEARCH}` : "";
    const suffix = more > 0 ? `, … (${more} more${search})` : "";
    return `${message} Use one of: ${shown}${suffix}. Calling it again fails the same way.`;
  };
}
