/** @vitest-environment jsdom */

/**
 * 创作页会话列表批量删除:确认之后要立刻从列表里消失,不能等整批 DELETE 跑完、列表重新拉回来才更新
 * (维护者真机反馈「批量选择删除后不会立刻刷新」)。
 */

import React from "react";
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

const TEXT: Record<string, string> = {
  generationNoSessions: "还没有创作会话",
  generationSearchSessions: "搜索创作会话…",
  generationDeleteSessionsBody: "确定删除选中的 {n} 个生成会话吗?",
};

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => TEXT[key] ?? key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { listGenerationSessions } from "@/api/domains/generation";
import { SessionList, type ListedSession } from "@/features/ai-studio/SessionList";

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as never;
});

const originalFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = originalFetch;
});

type Row = ListedSession & { origin: string };

function row(id: string, title: string): Row {
  return { id, title, group_id: null, is_mine: true, shared: false, origin: "studio" };
}

function Rows() {
  const q = useQuery({
    queryKey: ["generation-sessions", "w1", "all"],
    queryFn: () => listGenerationSessions("w1"),
  });
  return (
    <SessionList<Row>
      kind="generation"
      workspaceId="w1"
      sessions={(q.data as Row[] | undefined) ?? []}
      loaded={q.isSuccess}
      loading={q.isPending}
      activeSessionId={null}
      onSelect={() => {}}
      onCreate={() => {}}
      creating={false}
      onDeleted={() => {}}
    />
  );
}

describe("创作会话批量删除", () => {
  it("确认后行立刻消失,不等 DELETE 返回", async () => {
    let server = [row("s1", "片头"), row("s2", "海报")];
    const released: (() => void)[] = [];
    const pendingDeletes: string[] = [];
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/api/session-groups")) {
        return new Response(JSON.stringify([]), { status: 200, headers: { "content-type": "application/json" } });
      }
      if (init?.method === "DELETE") {
        const id = url.split("/").pop()!;
        pendingDeletes.push(id);
        await new Promise<void>((resolve) => released.push(resolve));
        server = server.filter((one) => one.id !== id);
        return new Response(null, { status: 204 });
      }
      return new Response(JSON.stringify(server), { status: 200, headers: { "content-type": "application/json" } });
    }) as never;

    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Rows />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText("片头")).toBeTruthy());
    const select = screen.getByRole("button", { name: "mediaSelectMode" });
    const footer = select.closest("[data-session-actions]");
    expect(footer).toBeTruthy();
    expect(footer).toContainElement(screen.getByRole("button", { name: "chatNewGroup" }));
    expect(footer).not.toContainElement(screen.getByRole("button", { name: "generationNewSession" }));
    fireEvent.click(select);
    expect(footer).not.toBeInTheDocument();
    for (const title of ["片头", "海报"]) {
      fireEvent.click(screen.getByText(title).closest("button")!);
    }
    fireEvent.click(screen.getByLabelText("delete"));
    const dialog = await screen.findByRole("alertdialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "confirm" }));

    await waitFor(() => expect(pendingDeletes).toHaveLength(2));
    expect(screen.getByText("确定删除选中的 2 个生成会话吗?")).toBeTruthy();
    expect(screen.queryByText("片头")).toBeNull();
    expect(screen.queryByText("海报")).toBeNull();

    for (const resolve of released) resolve();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  });
});
