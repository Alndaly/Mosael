/** @vitest-environment jsdom */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

type App = {
  id: string;
  name: string;
  workspace_id: string;
  scopes: string[];
  approves: string[];
  created_at: string;
  last_used_at: string | null;
  expires_at: string | null;
};

let apps: App[] = [];
const api = vi.fn();

vi.mock("@/api/transport", async (original) => ({ ...await original<typeof import("@/api/transport")>(), api: (...args: unknown[]) => api(...args) }));

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "en-US" }),
}));

import { AgentAppsSection, claudeCodeCommand } from "./AgentAppsSection";

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AgentAppsSection workspace={{ id: "ws-1" } as never} />
    </QueryClientProvider>,
  );
}

function bodyOf(method: string): Record<string, unknown> {
  const call = api.mock.calls.find(([, init]) => (init as RequestInit | undefined)?.method === method);
  return JSON.parse(String((call![1] as RequestInit).body));
}

describe("AgentAppsSection", () => {
  beforeEach(() => {
    // 弹窗里的滚动区量自己的尺寸;jsdom 没有 ResizeObserver。
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    apps = [];
    api.mockReset();
    api.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!init?.method) return apps;
      if (init.method === "POST") {
        const body = JSON.parse(String(init.body));
        const app: App = { id: "a1", ...body, created_at: "2026-12-12T10:00:00", last_used_at: null, expires_at: "2027-03-12T10:00:00" };
        apps = [app];
        return { ...app, token: "mosael_app_secret" };
      }
      if (init.method === "PUT") {
        const body = JSON.parse(String(init.body));
        apps = apps.map((app) => (url.endsWith(app.id) ? { ...app, ...body } : app));
        return apps.find((app) => url.endsWith(app.id));
      }
      if (init.method === "DELETE") {
        apps = apps.filter((app) => !url.endsWith(app.id));
        return undefined;
      }
      throw new Error(`unexpected ${init.method} ${url}`);
    });
  });

  it("空态只用文字指路,新建按钮只在页头一处", async () => {
    renderSection();
    expect(await screen.findByText("agentAppsEmpty")).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /agentAppsAdd/ })).toHaveLength(1);
  });

  it("建好之后令牌只弹这一次;缺省只交给智能体办事", async () => {
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByRole("button", { name: /agentAppsAdd/ }));
    await user.type(screen.getByPlaceholderText("agentAppsNamePlaceholder"), "Claude Code");
    await user.click(screen.getByRole("button", { name: "agentAppsCreate" }));

    expect(bodyOf("POST")).toEqual({ name: "Claude Code", workspace_id: "ws-1", scopes: ["agent:run"], approves: [] });
    const token = await screen.findByText("mosael_app_secret");
    expect(token.getAttribute("data-slot")).toBe("agent-app-token");
    // 接入 Claude Code 的整行命令,令牌已经填好
    const mcp = document.querySelector<HTMLElement>("[data-slot=agent-app-mcp]")!;
    expect(within(mcp).getByText(claudeCodeCommand("mosael_app_secret"))).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "agentAppsTokenDone" }));
    await waitFor(() => expect(screen.queryByText("mosael_app_secret")).toBeNull());
    expect(await screen.findByText("Claude Code")).toBeTruthy();
    expect(screen.getByText("agentAppsNeverUsed")).toBeTruthy();
  });

  it("勾上「替我确认」才出现档位,撤不回的两档缺省不勾", async () => {
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByRole("button", { name: /agentAppsAdd/ }));
    expect(document.querySelector("[data-slot=agent-app-tiers]")).toBeNull();
    await user.type(screen.getByPlaceholderText("agentAppsNamePlaceholder"), "脚本");
    await user.click(screen.getByText("agentAppsScopeApprove"));

    const tiers = document.querySelector<HTMLElement>("[data-slot=agent-app-tiers]")!;
    const checked = within(tiers).getAllByRole("checkbox").filter((box) => box.getAttribute("aria-checked") === "true");
    expect(checked).toHaveLength(3);
    await user.click(screen.getByRole("button", { name: "agentAppsCreate" }));
    expect(bodyOf("POST")).toMatchObject({ scopes: ["agent:run", "cards:approve"], approves: ["edit", "render-cost", "ai-cost"] });
  });

  it("建好的能改:表里是它现在的样子,存的时候令牌不变、工作区不在请求里", async () => {
    apps = [{ id: "a1", name: "Claude Code", workspace_id: "ws-1", scopes: ["agent:run"], approves: [],
              created_at: "2026-12-12T10:00:00", last_used_at: null, expires_at: "2027-03-12T10:00:00" }];
    const user = userEvent.setup();
    renderSection();
    await user.click(await screen.findByRole("button", { name: "agentAppsEdit" }));
    const dialog = await screen.findByRole("dialog");
    expect((within(dialog).getByPlaceholderText("agentAppsNamePlaceholder") as HTMLInputElement).value).toBe("Claude Code");
    expect(within(dialog).getByText("agentAppsEditHint")).toBeTruthy();
    await user.click(within(dialog).getByText("agentAppsScopeApprove"));
    await user.click(within(dialog).getByRole("button", { name: "agentAppsSave" }));

    expect(bodyOf("PUT")).toEqual({ name: "Claude Code", scopes: ["agent:run", "cards:approve"], approves: ["edit", "render-cost", "ai-cost"] });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(await screen.findByText("agentAppsScopeRun · agentAppsScopeApprove")).toBeTruthy();
    expect(screen.queryByText("mosael_app_secret")).toBeNull();
  });

  it("吊销先问一句,再删", async () => {
    apps = [{ id: "a1", name: "Claude Code", workspace_id: "ws-1", scopes: ["agent:run"], approves: [],
              created_at: "2026-12-12T10:00:00", last_used_at: null, expires_at: null }];
    const user = userEvent.setup();
    renderSection();
    expect(await screen.findByText("agentAppsExpired")).toBeTruthy();
    await user.click(screen.getByRole("button", { name: "agentAppsRevoke" }));
    const dialog = await screen.findByRole("alertdialog");
    await user.click(within(dialog).getByRole("button", { name: "agentAppsRevoke" }));
    await waitFor(() => expect(api.mock.calls.some(([url, init]) => url === "/api/agent-apps/a1" && (init as RequestInit)?.method === "DELETE")).toBe(true));
    expect(await screen.findByText("agentAppsEmpty")).toBeTruthy();
  });
});

describe("claudeCodeCommand", () => {
  it("HTTP 传输、指向这台后端的 /mcp、令牌放请求头", () => {
    expect(claudeCodeCommand("mosael_app_x", "http://127.0.0.1:8800")).toBe(
      'claude mcp add --transport http mosael http://127.0.0.1:8800/mcp --header "Authorization: Bearer mosael_app_x"',
    );
  });
});
