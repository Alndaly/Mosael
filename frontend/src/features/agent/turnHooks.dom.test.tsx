/** @vitest-environment jsdom */
/**
 * hooks 在对话时间线上(ADR 0126 决定 4):
 * - 绑着工具调用的(调工具之前 / 之后)画在那一行工具下面 —— 不在时间线上另起一行,否则每次调工具都被一行 hook 隔开,
 *   「已处理 · N 步」就连不成串了;
 * - 一轮开始、答完的单独一行;答完那一行排在最后那段正文后面,但它是过程,不能把答案挤进过程里;
 * - 拦下的那一行自动展开 —— 原因就是模型改做法的依据。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: async () => ({}),
}));
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));
vi.mock("streamdown", () => ({
  Streamdown: ({ children }: { children: string }) => <div>{children}</div>,
  CodeBlockCopyButton: () => <button type="button" />,
}));
vi.mock("@/components/app/image-preview", () => ({ useImagePreview: () => ({ openImagePreview: () => {} }) }));
vi.mock("@/features/agent/InlineConfirmations", () => ({ PendingConfirmationCard: () => <div data-pending-card="" /> }));

import type { HookRun } from "@/features/agent/hookRunsContext";
import { AgentTurnContent, splitTurn, turnBlocks, type AgentTimelineItem } from "@/features/agent/ToolCalls";

afterEach(cleanup);

const run = (over: Partial<HookRun> & Pick<HookRun, "id" | "moment" | "status">): HookRun => ({
  hook_id: "h",
  label: "守着 main",
  action: "command",
  usage: { duration_seconds: 0.4 },
  ...over,
});

const timeline: AgentTimelineItem[] = [
  { type: "hook", hook: run({ id: "r0", moment: "turn_start", status: "ok", output: "今天冻结发布" }) },
  { type: "tool", tool: { id: "t1", name: "host_edit_file", status: "error", args: { path: "main.py" }, result: "blocked" } },
  { type: "hook", hook: run({ id: "r1", moment: "before_tool", status: "blocked", tool: "host_edit_file", tool_call_id: "t1", output: "main.py 不许直接改" }) },
  { type: "tool", tool: { id: "t2", name: "host_edit_file", status: "done", args: { path: "util.py" }, result: "ok" } },
  { type: "hook", hook: run({ id: "r2", moment: "after_tool", status: "ok", tool: "host_edit_file", tool_call_id: "t2" }) },
  //: 子智能体那一步的 hook:父时间线里没有那张卡可挂,单独一行。
  { type: "hook", hook: run({ id: "r3", moment: "after_tool", status: "failed", tool: "host_grep", tool_call_id: "sub-1", output: "exit 1" }) },
  { type: "text", text: "main.py 被规则拦下了,我改了 util.py" },
  { type: "hook", hook: run({ id: "r4", moment: "turn_end", status: "ok" }) },
];

describe("hooks 在时间线上的位置", () => {
  it("工具前后的挂在工具下面、工具仍连成一串;答完那一行归过程,答案还是最后那段正文", () => {
    const blocks = turnBlocks(timeline);
    expect(blocks.map((block) => block.type)).toEqual(["hook", "tools", "hook", "text", "hook"]);
    const tools = blocks.find((block) => block.type === "tools");
    expect(tools?.type === "tools" && tools.tools.map((tool) => tool.id)).toEqual(["t1", "t2"]);

    const { process, result } = splitTurn(blocks);
    expect(result).toEqual([{ type: "text", text: "main.py 被规则拦下了,我改了 util.py" }]);
    expect(process.map((block) => (block.type === "hook" ? block.hook.id : block.type))).toEqual(["r0", "tools", "r3", "r4"]);
  });

  it("工具行下面挂着它的 hook;拦下的自动展开写着原因", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={client}>
        <AgentTurnContent timeline={timeline} />
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /agentProcessDone/ }));

    const blockedTool = document.querySelector<HTMLElement>("[data-tool-call='t1']")!;
    const blocked = blockedTool.querySelector<HTMLElement>("[data-tool-hooks] [data-hook-run='r1']")!;
    expect(blocked.getAttribute("data-hook-status")).toBe("blocked");
    expect(blocked.textContent).toContain("agentHookBlocked");
    expect(blocked.querySelector("[data-hook-output]")?.textContent).toBe("main.py 不许直接改");

    const after = document.querySelector<HTMLElement>("[data-tool-call='t2'] [data-hook-run='r2']")!;
    expect(after.querySelector("[data-hook-output]")).toBeNull();
    expect(after.querySelector("button")?.disabled).toBe(true);

    //: 一轮开始那一行有输出,能展开看它给模型附了什么。
    const start = document.querySelector<HTMLElement>("[data-hook-run='r0']")!;
    expect(start.closest("[data-tool-call]")).toBeNull();
    expect(start.textContent).toContain("agentHooksMomentTurnStart");
    fireEvent.click(start.querySelector("button")!);
    expect(start.querySelector("[data-hook-output]")?.textContent).toBe("今天冻结发布");
  });
});
