/** @vitest-environment jsdom */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 命令前缀授权(ADR 0125 决定 6)在会话设置里看得见、一条条撤得掉:和「始终允许」同一个理由 ——
 * 一直生效到撤掉或会话结束的授权,不能是藏起来的状态。
 */

const api = vi.hoisted(() => ({
  draftSkillFromSession: vi.fn(),
  removeSessionAllowance: vi.fn(),
  revokeCommandAllowance: vi.fn(),
}));
vi.mock("@/api/client", () => api);
vi.mock("@/app/preferences", async () => {
  const { messages } = await import("@/app/messages");
  return { useI18n: () => (key: keyof (typeof messages)["zh-CN"]) => messages["zh-CN"][key] ?? key };
});
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/features/agent/ThinkingLevelPicker", () => ({ ThinkingLevelPicker: () => null }));
vi.mock("@/features/agent/AnalysisModePicker", () => ({ AnalysisModePicker: () => null }));
vi.mock("@/features/agent/PermissionModePicker", () => ({
  PermissionModePicker: () => null,
  permissionModeOf: () => "manual",
  PERMISSION_MODE_ICON: { manual: () => null, auto: () => null, bypass: () => null },
  ACCENT: { manual: "", auto: "", bypass: "" },
}));

import { SessionSettingsMenu } from "@/features/agent/SessionSettingsMenu";

const ALLOWANCE = {
  id: "a-1", tool: "host_run_command", prefix: ["pnpm", "test"], root: "/Users/me/Documents/Mosael",
};

beforeEach(() => {
  for (const fn of Object.values(api)) fn.mockReset();
  api.revokeCommandAllowance.mockResolvedValue({ id: "s-1", command_allowances: [] });
});
afterEach(cleanup);

function mount(commandAllowances: unknown[]) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const session = { id: "s-1", workspace_id: "ws-1", auto_allow_tools: [], command_allowances: commandAllowances } as never;
  render(
    <QueryClientProvider client={client}>
      <SessionSettingsMenu workspaceId="ws-1" place={{ kind: "studio", id: "" }} session={session} />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "会话设置" }));
}

describe("会话设置里的命令授权", () => {
  it("列出前缀和信任目录,点 × 撤掉那一条", async () => {
    mount([ALLOWANCE]);
    const block = document.querySelector("[data-command-allowances]")!;
    expect(block.textContent).toContain("pnpm test");
    expect(block.textContent).toContain("/Users/me/Documents/Mosael");
    fireEvent.click(screen.getByRole("button", { name: "撤掉「pnpm test」的本会话允许" }));
    await waitFor(() => expect(api.revokeCommandAllowance).toHaveBeenCalledWith("s-1", "a-1"));
  });

  it("一条都没有就整块不出现", () => {
    mount([]);
    expect(document.querySelector("[data-command-allowances]")).toBeNull();
  });
});
