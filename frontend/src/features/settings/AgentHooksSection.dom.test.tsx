/** @vitest-environment jsdom */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

type Hook = Record<string, unknown> & { id: string; label: string; enabled: boolean };

let hooks: Hook[] = [];
let admin = true;
const api = vi.fn();

vi.mock("@/api/transport", async (original) => ({ ...await original<typeof import("@/api/transport")>(), api: (...args: unknown[]) => api(...args) }));

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "en-US" }),
}));

vi.mock("@/app/auth", () => ({ useIsDeploymentAdmin: () => admin }));

import { AgentHooksSection } from "./AgentHooksSection";

const LINT: Hook = {
  id: "h1",
  label: "改完跑 lint",
  moment: "after_tool",
  tool_pattern: "host_edit_file",
  places: ["project"],
  action: "command",
  command: "pnpm lint",
  cwd: "/Users/me/Documents/Mosael/proj",
  workflow_id: null,
  workflow_name: "",
  enabled: true,
  created_at: "2026-12-14T10:00:00",
};

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <AgentHooksSection workspace={{ id: "ws-1" } as never} />
    </QueryClientProvider>,
  );
}

function callsOf(method: string) {
  return api.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === method);
}

describe("AgentHooksSection", () => {
  beforeEach(() => {
    // 弹窗里的滚动区量自己的尺寸;jsdom 没有 ResizeObserver。
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    hooks = [];
    admin = true;
    api.mockReset();
    api.mockImplementation(async (url: string, init?: RequestInit) => {
      if (!init?.method) return url.includes("/api/workflows") ? [] : hooks;
      if (init.method === "POST") {
        const hook = { id: "h2", enabled: true, workflow_name: "", created_at: "2026-12-14T11:00:00", ...JSON.parse(String(init.body)) };
        hooks = [...hooks, hook];
        return hook;
      }
      if (init.method === "PUT") {
        const body = JSON.parse(String(init.body));
        hooks = hooks.map((hook) => (url.includes(hook.id) ? { ...hook, ...body } : hook));
        return hooks.find((hook) => url.includes(hook.id));
      }
      if (init.method === "DELETE") {
        hooks = hooks.filter((hook) => !url.includes(hook.id));
        return undefined;
      }
      throw new Error(`unexpected ${init.method} ${url}`);
    });
  });

  it("一行写清什么时候、做什么;开关和删除就在行尾", async () => {
    hooks = [LINT];
    renderSection();
    const row = await screen.findByText("改完跑 lint").then((node) => node.closest("[data-slot=agent-hook-row]") as HTMLElement);
    expect(within(row).getByText("agentHooksMomentAfterTool · host_edit_file · agentHooksPlaceProject")).toBeTruthy();
    expect(within(row).getByText("pnpm lint")).toBeTruthy();
    expect(within(row).getByText("agentHooksRunsIn")).toBeTruthy();
    expect(within(row).queryByText("agentAppsEdit")).toBeNull();

    await userEvent.click(within(row).getByRole("switch"));
    await waitFor(() => expect(callsOf("PUT")).toHaveLength(1));
    expect(String(callsOf("PUT")[0][0])).toBe("/api/workspaces/ws-1/agent-hooks/h1/enabled");
    expect(JSON.parse(String((callsOf("PUT")[0][1] as RequestInit).body))).toEqual({ enabled: false });

    await userEvent.click(within(row).getByRole("button", { name: "agentHooksDelete" }));
    const dialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "agentHooksDelete" }));
    await waitFor(() => expect(callsOf("DELETE")).toHaveLength(1));
  });

  it("本机命令要过一页「批准」:external 档、命令和目录逐字摆出来,批了才发请求", async () => {
    renderSection();
    await screen.findByText("agentHooksEmpty");
    await userEvent.click(screen.getByRole("button", { name: /agentHooksAdd/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByPlaceholderText("agentHooksNamePlaceholder"), "守着 main");
    await userEvent.type(within(dialog).getByPlaceholderText("agentHooksToolsPlaceholder"), "host_*");
    await userEvent.type(within(dialog).getByPlaceholderText("agentHooksCommandPlaceholder"), "python3 guard.py");
    await userEvent.type(within(dialog).getByPlaceholderText("agentHooksCwdPlaceholder"), "~/Documents/Mosael/proj");

    await userEvent.click(within(dialog).getByRole("button", { name: "agentHooksContinue" }));
    const approval = within(dialog).getByText("python3 guard.py").closest("[data-slot=agent-hook-approval]") as HTMLElement;
    expect(approval).toBeTruthy();
    expect(within(approval).getByText("agentHooksApproveBody")).toBeTruthy();
    expect(callsOf("POST")).toHaveLength(0);

    await userEvent.click(within(dialog).getByRole("button", { name: "agentHooksApprove" }));
    await waitFor(() => expect(callsOf("POST")).toHaveLength(1));
    expect(JSON.parse(String((callsOf("POST")[0][1] as RequestInit).body))).toEqual({
      label: "守着 main",
      moment: "before_tool",
      tool_pattern: "host_*",
      places: [],
      action: "command",
      command: "python3 guard.py",
      cwd: "~/Documents/Mosael/proj",
    });
  });

  it("不是部署管理员:本机命令那一项点不了,缺省是工作流,没选工作流存不了", async () => {
    admin = false;
    renderSection();
    await screen.findByText("agentHooksEmpty");
    await userEvent.click(screen.getByRole("button", { name: /agentHooksAdd/ }));
    const dialog = await screen.findByRole("dialog");
    expect((within(dialog).getByRole("radio", { name: "agentHooksActionCommand" }) as HTMLButtonElement).disabled).toBe(true);
    expect(within(dialog).getByRole("radio", { name: "agentHooksActionWorkflow" }).getAttribute("aria-checked")).toBe("true");
    expect(within(dialog).getByText("agentHooksCommandAdminOnly")).toBeTruthy();
    await userEvent.type(within(dialog).getByPlaceholderText("agentHooksNamePlaceholder"), "记一笔");
    expect((within(dialog).getByRole("button", { name: "agentHooksCreate" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
