import React from "react";

/**
 * 一条 hook 的一次执行(ADR 0126 决定 4),时间线上的一行。形状由后端定(domain/agent/hooks/firing._run_one):
 * 开跑时一份 `running`,跑完同一个 `id` 再来一份结果。
 */
export type HookRun = {
  id: string;
  hook_id: string;
  label: string;
  moment: "turn_start" | "before_tool" | "after_tool" | "turn_end";
  action: "command" | "workflow";
  /** 绑在哪次工具调用上(只有两个工具时刻有)。 */
  tool?: string;
  tool_call_id?: string;
  status: "running" | "ok" | "blocked" | "failed" | "timed_out" | "started";
  /** 命令的 stdout(成功)/ stderr(拦下、失败)/ 工作流的输出。已截短。 */
  output?: string;
  job_id?: string;
  usage?: { started_at?: string; finished_at?: string; duration_seconds?: number };
};

/**
 * 工具前后的 hook,按它绑的那次工具调用分好。由 AgentTurnContent 从这一轮的时间线算出来,工具行(ToolCallCard)
 * 取自己那几条画在自己下面 —— 不在时间线上另起一行,否则每次调工具都被一行 hook 隔开,「已处理 · N 步」就连不成串了。
 *
 * context 和取它的 hook 住在这个**不引任何 UI** 的模块里(见 app/contextIdentity.test:热更新整个重跑一个同时导出组件的
 * 模块,会造出第二个 context);画行的组件在 HookRuns。
 */
export const ToolHookRunsContext = React.createContext<ReadonlyMap<string, readonly HookRun[]>>(new Map());

export function useToolHookRuns(toolCallId: string): readonly HookRun[] {
  return React.useContext(ToolHookRunsContext).get(toolCallId) ?? NO_RUNS;
}

const NO_RUNS: readonly HookRun[] = [];
