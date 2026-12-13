/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

/**
 * 「设置 → 智能体 → 子智能体」(ADR 0126 决定 1)。
 *
 * - 空着说的是「跟随对话的模型」,不是「未设置」—— 它有答案;
 * - 一次写整格:改思考档时把当前模型带上,换模型时把当前思考档带上(后端整格覆盖,漏带的那样会被清掉);
 * - 思考档只列选定模型发得出的那几档;跟随对话时四档都列。
 */

let defaults: unknown[] = [];
let models: unknown[] = [];
let providers: unknown[] = [];
const puts: Array<{ path: string; body: Record<string, unknown> }> = [];

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));

vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: async (path: string, init?: RequestInit) => {
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body));
      puts.push({ path, body });
      return { capability: "subagent", is_mine: true, ...body };
    }
    if (path === "/api/settings/providers") return providers;
    if (path.startsWith("/api/settings/provider-defaults")) return defaults;
    if (path.includes("capability-models/chat")) return models;
    return [];
  },
}));

import { SubagentModelSection } from "./SubagentModelSection";

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SubagentModelSection />
    </QueryClientProvider>,
  );
}

const cheap = { provider_profile_id: "p1", provider_name: "P1", model: "cheap", display_name: "cheap", thinking_levels: ["low", "high"] };
const smart = { provider_profile_id: "p1", provider_name: "P1", model: "smart", display_name: "smart", thinking_levels: ["off", "low", "medium", "high"] };

describe("子智能体那一格", () => {
  beforeEach(() => {
    puts.length = 0;
    models = [cheap, smart];
    providers = [{ id: "p1", name: "P1", enabled: true, capability_ids: ["chat"], key_hint: "…k", is_mine: true }];
    Element.prototype.scrollIntoView = vi.fn();
    Object.assign(Element.prototype, { hasPointerCapture: () => false, setPointerCapture: () => {}, releasePointerCapture: () => {} });
  });

  it("空着说「跟随对话的模型」;改思考档时连同(空的)模型一起写", async () => {
    defaults = [{ capability: "chat", provider_profile_id: "p1", model: "smart", is_mine: true }, { capability: "subagent", model: "", is_mine: false }];
    renderSection();
    expect(await screen.findByText("agentSubagentGroup")).toBeTruthy();
    await waitFor(() => expect(screen.getAllByText("agentSubagentFollow").length).toBeGreaterThan(0));

    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "agentSubagentThinking" }));
    //: 跟随对话时四档都列(模型未知,运行时就近取)。
    expect(await screen.findByRole("option", { name: "agentThinkingMedium" })).toBeTruthy();
    await user.click(screen.getByRole("option", { name: "agentThinkingHigh" }));

    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0]).toEqual({
      path: "/api/settings/provider-defaults/subagent",
      body: { provider_profile_id: null, model: "", thinking_level: "high" },
    });
  });

  it("选了只有低 / 高两档的模型:思考档只列它发得出的;换模型时带着当前思考档", async () => {
    defaults = [{ capability: "subagent", provider_profile_id: "p1", model: "cheap", is_mine: true, thinking_level: "low" }];
    renderSection();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "agentSubagentThinking" }).textContent).toContain("agentThinkingLow"));

    const user = userEvent.setup();
    await user.click(screen.getByRole("combobox", { name: "agentSubagentThinking" }));
    expect(await screen.findByRole("option", { name: "agentThinkingHigh" })).toBeTruthy();
    expect(screen.queryByRole("option", { name: "agentThinkingMedium" })).toBeNull();
    //: 关不掉的模型上那一档叫「模型默认」,不叫「关闭」。
    expect(screen.getByRole("option", { name: "agentThinkingModelDefault" })).toBeTruthy();
  });

  it("换模型时带着当前思考档写整格", async () => {
    defaults = [{ capability: "subagent", provider_profile_id: "p1", model: "cheap", is_mine: true, thinking_level: "high" }];
    renderSection();
    const user = userEvent.setup();
    await waitFor(() => expect(screen.getByRole("combobox", { name: "agentSubagentModel" }).textContent).toContain("cheap"));
    await user.click(screen.getByRole("combobox", { name: "agentSubagentModel" }));
    await user.click(await screen.findByRole("option", { name: /smart/ }));

    await waitFor(() => expect(puts).toHaveLength(1));
    expect(puts[0].body).toEqual({ provider_profile_id: "p1", model: "smart", thinking_level: "high" });
  });

  it("选的模型所在的连接用不了:说清楚现在跟随对话,不说「会报错」", async () => {
    providers = [{ id: "p1", name: "P1", enabled: false, capability_ids: ["chat"], key_hint: "…k", is_mine: true }];
    defaults = [{ capability: "subagent", provider_profile_id: "p1", model: "cheap", is_mine: true, thinking_level: "off" }];
    renderSection();
    expect(await screen.findByText("agentSubagentBroken")).toBeTruthy();
  });
});
