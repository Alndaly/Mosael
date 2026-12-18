/** @vitest-environment jsdom */
/**
 * 用户气泡的宽度只由它自己的字决定。
 *
 * 气泡和一行悬停才显形的脚注(相对时间 + 复制)排在同一列里。脚注透明但占宽度,而相对时间每 30 秒
 * 重算(「刚刚」→「3 分钟前」):此前那一列是 items-stretch,气泡被拉到脚注那么宽,于是短消息右边多
 * 一截空白,还时不时伸缩。jsdom 不排版,这里钉的是对齐方式:气泡不被拉伸,靠右。
 */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));
vi.mock("@/features/agent/messageUsage", () => ({
  MessageFooter: ({ children, className }: { children: React.ReactNode; className?: string }) => (
    <div data-testid="footer" className={className}>{children}</div>
  ),
  MessageTime: ({ iso }: { iso: string }) => <span>{iso}</span>,
  MessageUsageFooter: ({ createdAt }: { createdAt?: string | null }) => <span data-testid="usage-footer">{createdAt}</span>,
}));

import { ChatBubble } from "./ChatBubble";

it("用户气泡不被悬停脚注撑宽:那一列靠右对齐,不拉伸", () => {
  const message = {
    id: "m1",
    role: "user",
    content: "你是",
    payload: null,
    created_at: "2026-09-26T08:00:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  const column = screen.getByTestId("footer").parentElement as HTMLElement;
  expect(column.className).toContain("items-end");
  expect(column.className).not.toContain("items-stretch");
  expect(screen.getByTestId("footer").className).not.toContain("opacity-0");
  expect(screen.getByText("2026-09-26T08:00:00Z")).toBeTruthy();
});

it("成功的后台任务回执不常驻在对话里:交给右侧「后台任务」列表,更不是用户气泡", () => {
  //: 用户截图:「签章文件.pdf」已完成……靠右摆着,像是他自己发的(「这不是我发送的」)。回执是自己的角色
  //: (job_receipt),不是用户消息;而**成功**的那一条不进对话 —— 同一件事右侧任务列表已经在列,
  //: 对话里再留一行「已完成」是把一件结果说两遍(失败/被停下的仍然是一张卡)。
  const message = {
    id: "m2",
    role: "job_receipt",
    content: "「签章文件.pdf」已完成,素材 id:ce5e。",
    payload: { job_id: "job-1", status: "succeeded", kind: "publish", subject: "签章文件.pdf" },
    created_at: "2026-09-30T08:00:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  const { container } = render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  expect(container.querySelector("[data-job-receipt]")).toBeNull();
  expect(container.querySelector(".bg-secondary")).toBeNull();
  expect(screen.queryByTestId("footer")).toBeNull();
  expect(container.querySelectorAll("button")).toHaveLength(0);
});

it("助手回复的脚注也带消息时间", () => {
  const message = {
    id: "m6",
    role: "assistant",
    content: "好的。",
    payload: { timeline: [{ type: "text", text: "好的。" }] },
    created_at: "2026-12-04T15:01:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  expect(screen.getByTestId("usage-footer").textContent).toBe("2026-12-04T15:01:00Z");
});

it("时间线只有工具时,消息正文仍然会画出来", () => {
  const message = {
    id: "m5",
    role: "assistant",
    content: "这是这一轮最后的回答。",
    payload: { timeline: [{ type: "tool", tool: { id: "t1", name: "sleep", status: "done" } }] },
    created_at: "2026-12-04T15:00:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  expect(screen.getByText("这是这一轮最后的回答。")).toBeTruthy();
});

it("失败回合:正文照常渲染,错误卡只承担失败原因", () => {
  //: 用户截图:一整段已经写好的回答被塞进红色错误卡,看起来像「所有回答都没了」。
  //: 后端现在把正文与 failure_text 分开存,气泡必须把正文按普通 Markdown 画出来。
  const message = {
    id: "m3",
    role: "assistant",
    content: "我先看了八个房间的白模。",
    payload: { failure_text: "智能体执行失败,请稍后重试。", timeline: [] },
    error: "Connection error.",
    created_at: "2026-11-03T08:00:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  expect(screen.getByText("我先看了八个房间的白模。")).toBeTruthy();
  expect(screen.getByText("智能体执行失败,请稍后重试。")).toBeTruthy();
});

it("重启中断:正文就是中断说明时,气泡和错误卡不各印一遍", () => {
  const notice = "上一轮对话因后端重启而中断,请重新发送。";
  const message = {
    id: "m6",
    role: "assistant",
    content: notice,
    payload: { error_kind: "restart", timeline: [] },
    error: "backend restarted mid-turn",
    created_at: "2026-12-05T00:00:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  expect(screen.getAllByText(notice)).toHaveLength(1);
});

it("失败回合:时间线已经画过正文时不再重复画 content", () => {
  const message = {
    id: "m4",
    role: "assistant",
    content: "我先看了八个房间的白模。",
    payload: {
      failure_text: "智能体执行失败,请稍后重试。",
      timeline: [{ type: "text", text: "我先看了八个房间的白模。" }],
    },
    error: "Connection error.",
    created_at: "2026-11-03T08:00:00Z",
  } as unknown as Parameters<typeof ChatBubble>[0]["message"];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ChatBubble message={message} usageEvents={[]} workspaceId="w1" />
    </QueryClientProvider>,
  );
  expect(screen.getAllByText("我先看了八个房间的白模。")).toHaveLength(1);
});
