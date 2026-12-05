/** @vitest-environment jsdom */
/**
 * 一轮回答分成「过程」和「结果」:过程收成一行摘要,结果一直摊着。
 *
 * 每一条对应一个具体的坏结果:
 * - 跑完了过程还摊着 → 答案被挤在一屏工具行下面(用户要往下翻才找得到它说了什么);
 * - 跑着的时候就收起 → 看不见它在干什么,以为卡住了;
 * - 失败、没结果、有卡等人拍板时收起 → 断在哪一步、要点的那张卡都被藏进一行摘要里;
 * - 生成的图挂在工具行明细里 → 收起过程,图也跟着没了。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: async (path: string) => {
    const id = path.split("/").pop() ?? "";
    return { id, name: `素材 ${id}`, kind: "image", workspace_id: "w" };
  },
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
//: 卡本身长什么样不归这里管(InlineConfirmations 有自己的测试):只看它挂没挂在那一行下面。
vi.mock("@/features/agent/InlineConfirmations", () => ({ PendingConfirmationCard: () => <div data-pending-card="" /> }));
const opened = vi.hoisted(() => [] as string[]);
vi.mock("@/lib/deepLink", async (importOriginal) => ({
  ...(await importOriginal<Record<string, unknown>>()),
  gotoAsset: (id: string) => opened.push(id),
}));

import type { Confirmation } from "@/api/client";
import { DecisionsContext, type Decisions } from "@/features/agent/decisionsContext";
import { AgentTurnContent, splitTurn, turnBlocks, type AgentTimelineItem } from "@/features/agent/ToolCalls";

afterEach(() => {
  cleanup();
  opened.length = 0;
});

const work: AgentTimelineItem[] = [
  { type: "thinking", text: "想一想", done: true, duration_seconds: 2 },
  { type: "text", text: "我先查一下素材" },
  { type: "tool", tool: { id: "t1", name: "list_assets", status: "done", args: { query: "猫" }, result: [] } },
  { type: "tool", tool: { id: "t2", name: "get_job", status: "done", args: { job_id: "j" }, result: { status: "succeeded", result: { asset_ids: ["img-1", "img-2"] } } } },
  { type: "text", text: "图片已生成" },
];

function renderTurn(props: Partial<React.ComponentProps<typeof AgentTurnContent>>, decisions?: Decisions) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const turn = <AgentTurnContent timeline={work} {...props} />;
  return render(
    <QueryClientProvider client={client}>
      {decisions ? <DecisionsContext.Provider value={decisions}>{turn}</DecisionsContext.Provider> : turn}
    </QueryClientProvider>,
  );
}

const processRow = () => document.querySelector("[data-tool-call='t1']");

describe("过程和结果的分界", () => {
  it("末尾连着的正文是结果,中途的旁白算过程", () => {
    const { process, result } = splitTurn(turnBlocks(work));
    expect(result).toEqual([{ type: "text", text: "图片已生成" }]);
    expect(process.map((block) => block.type)).toEqual(["thinking", "text", "tools"]);
  });
});

describe("一轮回答", () => {
  it("跑完了:步骤收成一段摘要,旁白与结果仍然摊着", async () => {
    renderTurn({});
    const summary = screen.getByRole("button", { name: "agentProcessDone" });
    expect(screen.getByText("我先查一下素材")).toBeTruthy();
    expect(summary.getAttribute("aria-expanded")).toBe("false");
    // 「{n}」由调用处替换;这里 t 原样回 key,所以只看到 key。
    expect(processRow()).toBeNull();
    expect(screen.getByText("图片已生成")).toBeTruthy();
    const result = document.querySelector("[data-turn-result]");
    //: 答案区显示什么由智能体自己写在正文里(维护者 2026-10-22):工具做出来的图不再自动摆进来。
    expect(result?.querySelectorAll("img")).toHaveLength(0);
    fireEvent.click(summary);
    expect(processRow()).not.toBeNull();
  });

  it("「已处理 · N 步」和「已思考」是同一种行:字落在同一个字号槽里,箭头在最右", () => {
    renderTurn({});
    const thought = screen.getByRole("button", { name: /agentThought/ });
    const summary = screen.getByRole("button", { name: /agentProcessDone/ });
    for (const row of [thought, summary]) {
      expect(row.getAttribute("data-slot")).toBe("marker");
      expect(row.querySelector("[data-slot='marker-content']")?.textContent).toMatch(/agentThought|agentProcessDone/);
      expect(row.lastElementChild?.classList.contains("lucide-chevron-right")).toBe(true);
    }
    expect(summary.className).toBe(thought.className);
  });

  it("做出来的图在**过程**里(那一行明细),可以点去素材库;答案区只有正文", async () => {
    renderTurn({});
    fireEvent.click(screen.getByRole("button", { name: /agentProcessDone/ }));
    const row = document.querySelector<HTMLElement>("[data-tool-call='t2']")!;
    fireEvent.click(row.querySelector("button")!);
    const reveal = await screen.findAllByRole("button", { name: "agentOutputOpenInLibrary" });
    fireEvent.click(reveal[0]);
    expect(opened).toEqual(["img-1"]);
    // 答案区里没有它们。
    expect(document.querySelector("[data-turn-result]")?.querySelectorAll("img")).toHaveLength(0);
  });

  it("还在跑、工具组在末尾:过程摊着,摘要说「处理中」", () => {
    renderTurn({ running: true, timeline: work.slice(0, 4) });
    expect(screen.getByRole("button", { name: "agentProcessRunning" }).getAttribute("aria-expanded")).toBe("true");
    expect(processRow()).not.toBeNull();
  });

  it("还在跑、但工具组后面已经接上了正文:这一组算做完了", () => {
    renderTurn({ running: true });
    expect(screen.queryByRole("button", { name: /agentProcessRunning/ })).toBeNull();
    expect(screen.getByRole("button", { name: "agentProcessDone" }).getAttribute("aria-expanded")).toBe("false");
  });

  it("还在跑、但工具组后面已经接上了思考:这一组算做完了,并显示总耗时", () => {
    const timed: AgentTimelineItem[] = [
      { type: "tool", tool: { id: "t1", name: "list_assets", status: "done", args: {}, result: [], usage: { duration_seconds: 3 } } },
      { type: "tool", tool: { id: "t2", name: "get_job", status: "done", args: {}, result: {}, usage: { duration_seconds: 4 } } },
      { type: "thinking", text: "再想想", done: false },
    ];
    renderTurn({ running: true, timeline: timed });
    const summary = screen.getByRole("button", { name: /agentProcessDone/ });
    expect(summary.getAttribute("aria-expanded")).toBe("false");
    expect(summary.textContent).toMatch(/7/);
  });

  it("失败了、没有结果:过程不收", () => {
    const failed = renderTurn({ failed: true });
    expect(processRow()).not.toBeNull();
    failed.unmount();
    renderTurn({ timeline: work.slice(0, 3) });
    expect(processRow()).not.toBeNull();
  });

  it("有卡在等人拍板:过程不收,卡挂在发起它的那一行下面", () => {
    const pending = { id: "c1", tool_call_id: "t1", status: "pending" } as unknown as Confirmation;
    renderTurn(
      {},
      { sessionId: "s", readOnly: true, byToolCall: new Map([["t1", pending]]), pending: [pending], actionsFor: () => null },
    );
    expect(processRow()?.querySelector("[data-pending-card]")).not.toBeNull();
  });

  it("跑着的时候答案区也只画正文;图在过程里,不会随着流式回答冒出来", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const tree = (running: boolean) => (
      <QueryClientProvider client={client}>
        <AgentTurnContent timeline={work} running={running} />
      </QueryClientProvider>
    );
    const view = render(tree(true));
    expect(screen.getByText("图片已生成")).toBeTruthy();
    expect(document.querySelector("[data-turn-result]")?.querySelectorAll("img")).toHaveLength(0);
    view.rerender(tree(false));
    expect(document.querySelector("[data-turn-result]")?.querySelectorAll("img")).toHaveLength(0);
  });

  it("过程只有一段思考:不套摘要,思考块自己收起", () => {
    renderTurn({ timeline: [{ type: "thinking", text: "想", done: true }, { type: "text", text: "好的" }] });
    expect(screen.queryByRole("button", { name: /agentProcess/ })).toBeNull();
    expect(screen.getByText("agentThought")).toBeTruthy();
  });

  it("回执带来的图也不往答案区摆 —— 智能体要给人看,就自己写进正文", async () => {
    renderTurn({});
    const result = document.querySelector("[data-turn-result]");
    expect(result?.querySelectorAll("img")).toHaveLength(0);
  });
});
