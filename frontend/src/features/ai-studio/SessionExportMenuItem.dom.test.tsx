/** @vitest-environment jsdom */

/**
 * 「导出」在对话那一行的右键菜单里(ADR 0126 决定 3),和改名、共享、删除同一个位置 —— 不在「会话设置」里
 * (那里是这段对话怎么跑的几样设置,导出是对它做一件事)。只有智能体对话有;创作会话不是这份格式。
 * 点哪种取哪种,存成后端给的文件名。
 */

import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));
const exported = vi.hoisted(() => vi.fn());
vi.mock("@/api/domains/sessions", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/domains/sessions")>()),
  exportAgentSession: exported,
}));
const saved = vi.hoisted(() => vi.fn());
vi.mock("@/lib/download", () => ({ saveBlobToDisk: saved }));

import { SessionList, type ListedSession } from "@/features/ai-studio/SessionList";

beforeAll(() => {
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as never;
});

const originalFetch = globalThis.fetch;
beforeEach(() => {
  exported.mockReset();
  saved.mockReset();
  globalThis.fetch = vi.fn(async () =>
    new Response("[]", { status: 200, headers: { "content-type": "application/json" } })) as never;
});
afterEach(() => {
  globalThis.fetch = originalFetch;
});

const SESSION: ListedSession = { id: "s-1", title: "整理素材", group_id: null, is_mine: true, shared: false };

function renderList(kind: "agent" | "generation") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SessionList
        kind={kind}
        workspaceId="w1"
        sessions={[SESSION]}
        loading={false}
        loaded
        activeSessionId={null}
        onSelect={() => {}}
        onCreate={() => {}}
        creating={false}
        onDeleted={() => {}}
      />
    </QueryClientProvider>,
  );
}

async function openRowMenu() {
  fireEvent.contextMenu(await screen.findByText("整理素材"));
  return screen.findByRole("menu");
}

describe("对话那一行的「导出」", () => {
  it.each([
    ["agentSessionExportMarkdown", "markdown", "整理素材 2026-12-14.md"],
    ["agentSessionExportJsonl", "jsonl", "整理素材 2026-12-14.jsonl"],
  ])("「导出」→ %s:取 %s,存成后端给的文件名", async (label, format, filename) => {
    const blob = new Blob(["x"]);
    exported.mockResolvedValue({ blob, filename });
    renderList("agent");
    await openRowMenu();
    fireEvent.click(screen.getByRole("menuitem", { name: "agentSessionExport" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: new RegExp(label) }));
    await waitFor(() => expect(saved).toHaveBeenCalledWith(blob, filename));
    expect(exported).toHaveBeenCalledWith("s-1", format);
  });

  it("创作会话的菜单里没有", async () => {
    renderList("generation");
    await openRowMenu();
    expect(screen.queryByRole("menuitem", { name: "agentSessionExport" })).toBeNull();
    expect(screen.getByRole("menuitem", { name: "rename" })).toBeTruthy();
  });
});
