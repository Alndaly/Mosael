/** @vitest-environment jsdom */

/**
 * 模型选择器**永远占着它那一格**。
 *
 * 用户报的是「智能体怎么连模型选择的那个 select 框都没了」。查下来:此前只要「还在读」或
 * 「任何一条连接的模型列表出错」,整个控件就 `return null` —— 凭空消失,而且不说为什么。
 *
 * 两种后果都很坏:读取期间它闪没再闪回来,页面一慢就"不见了";而一条坏连接会把**其余所有
 * 连接**的模型一起带走 —— 一条挂掉的端点吃掉整个功能。
 */

import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const listCapabilityModels = vi.fn();
const listProviderModels = vi.fn();
const api = vi.fn();
const sessions = vi.hoisted(() => ({
  listAgentSessions: vi.fn(),
  createAgentSession: vi.fn(),
  updateAgentSession: vi.fn(),
}));
vi.mock("@/api/client", () => ({
  api: (...args: unknown[]) => api(...(args as [])),
  //: 连接清单与能力默认按路径答(测试里的 api 替身按路径分),模型行单独桩。
  listProviderProfiles: () => api("/api/settings/providers"),
  listProviderDefaults: () => api("/api/settings/provider-defaults"),
  listCapabilityModels: (...args: unknown[]) => listCapabilityModels(...(args as [])),
  //: 设置页用的整份目录。选择器**不该**读它(见下面「只列对话模型」那一条)。
  listProviderModels: (...args: unknown[]) => listProviderModels(...(args as [])),
  ...sessions,
}));
//: 下拉本身(Popover + cmdk)不是这里要验的;每个选项摊成一个按钮,只验「选了之后写到哪」。
//: 触发器外面的悬停说明照真的那样套(真组件也是 Hint 包着触发器)。
vi.mock("@/components/ui/searchable-select", async () => {
  const { Hint } = await import("@/components/ui/tooltip");
  return {
  //: 默认的触发器(和真的一样:名字给读屏、显示选中的那一项或占位、在办时 aria-busy、点不了时 disabled)+ 一排选项
  SearchableSelect: ({
    hint,
    options,
    value,
    placeholder,
    missingLabel,
    ariaLabel,
    busy,
    disabled,
    onValueChange,
  }: {
    hint?: string | null;
    options: { value: string; label: string }[];
    value: string;
    placeholder?: string;
    missingLabel?: string;
    ariaLabel?: string;
    busy?: boolean;
    disabled?: boolean;
    onValueChange: (value: string) => void;
  }) => (
    <>
      <Hint label={hint}>
        <button type="button" aria-label={ariaLabel} aria-busy={busy || undefined} disabled={disabled}>
          {options.find((option) => option.value === value)?.label ?? missingLabel ?? placeholder}
        </button>
      </Hint>
      {options.map((option) => (
        <button key={option.value} type="button" data-option={option.value} onClick={() => onValueChange(option.value)}>
          {option.label}
        </button>
      ))}
    </>
  ),
  };
});
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) =>
    ({
      agentModelPlaceholder: "选择模型",
      agentModelLabel: "模型",
      agentConfigureModel: "去配置模型",
      cmdkEmpty: "没有结果",
      agentModelSomeUnavailable: "有连接的模型列表没读出来",
      agentPinnedConnectionMissing: "连接不可用，请重新选择",
      agentPinnedModelUnlisted: "不在启用列表",
      agentPinnedModelUnlistedHint: "如已停用请重新选择。临时模型仍可使用。",
    })[key] ?? key,
}));
vi.mock("@/features/agent/effectiveModel", () => ({
  useEffectiveChatModel: (session: { provider_profile_id?: string; model?: string } | null) => ({
    providerProfileId: session?.provider_profile_id ?? "",
    model: session?.model ?? "",
  }),
}));
vi.mock("@/lib/gotoSettings", () => ({ gotoSettings: vi.fn() }));

import { ModelPicker } from "@/features/agent/ModelPicker";
import { readDraftSettings } from "@/features/agent/sessionSelection";
import { readHint } from "@/test/hint";

const SESSION = { id: "s1", provider_profile_id: "p1", model: "deepseek-v4-flash" } as never;

function mount(session: unknown = SESSION) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ModelPicker workspaceId="ws" place={{ kind: "studio", id: "" }} session={session as never} />
    </QueryClientProvider>,
  );
}

//: 还没建的会话(草稿)选的模型记在这个窗口里(sessionSelection 的草稿设置,存在 sessionStorage):每条用例从空的存储起步 ——
//: 此前「草稿上选了 m-deep」那条留下的记录,打乱顺序时让「会话还没读到」那条显示成 m-deep。
beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
});

/** 读完了的那颗下拉(读的时候是同一颗,点不了、在转圈)。 */
const ready = () =>
  waitFor(() => {
    const trigger = screen.getByRole("button", { name: "模型" });
    expect(trigger).not.toBeDisabled();
    return trigger;
  });

describe("模型选择器", () => {
  it("还在读的时候不消失,而且先把会话上那个模型名显示出来", async () => {
    // 一直挂着的请求 = 读取中。此前这一刻整个控件是 null。
    api.mockImplementation(() => new Promise(() => {}));
    listCapabilityModels.mockImplementation(() => new Promise(() => {}));
    mount();
    //: 读的时候就是那颗下拉,点不了、在转圈,上面写着会话上那个模型
    const holder = await screen.findByRole("button", { name: "模型" });
    expect(holder).toBeDisabled();
    expect(holder.getAttribute("aria-busy")).toBe("true");
    expect(holder.textContent).toContain("deepseek-v4-flash");
  });

  it("会话还没读到也不消失", async () => {
    api.mockImplementation(() => new Promise(() => {}));
    listCapabilityModels.mockImplementation(() => new Promise(() => {}));
    mount(null);
    const holder = await screen.findByRole("button", { name: "模型" });
    expect(holder.getAttribute("aria-busy")).toBe("true");
    expect(holder.textContent).toContain("选择模型");
  });

  it("对话模型清单读不出来,会话上选着的那个照样在,而且说一声少了东西", async () => {
    api.mockImplementation((path: string) =>
      path.includes("provider-defaults")
        ? Promise.resolve([])
        : Promise.resolve([
            { id: "p1", name: "好的那条", enabled: true },
            { id: "p2", name: "另一条", enabled: true },
          ]),
    );
    listCapabilityModels.mockRejectedValue(new Error("端点挂了"));
    mount();
    // 此前:读失败整个控件 return null。
    const trigger = await ready();
    expect(trigger.textContent).toContain("deepseek-v4-flash");
    //: 少了东西要说一声,不能一声不吭。
    expect(await readHint(trigger)).toBe("有连接的模型列表没读出来");
  });

  it.each([false, true])("本机连接停用或移除时说明原因，仍可改选新连接（保留记录 %s）", async (present) => {
    api.mockImplementation(async (path: string) =>
      path.includes("provider-defaults")
        ? [{ capability: "chat", provider_profile_id: "p2", model: "cloud" }]
        : [...(present ? [{ id: "p1", name: "本机", enabled: false }] : []), { id: "p2", name: "云端", enabled: true }],
    );
    listCapabilityModels.mockResolvedValue([{ provider_profile_id: "p2", model: "cloud" }]);
    mount({ id: "s1", provider_profile_id: "p1", model: "private" });
    const picker = await ready();
    expect(picker.textContent).toContain("连接不可用，请重新选择");
    expect(document.querySelector('[data-option="p1::private"]')).toBeNull();
    expect(sessions.updateAgentSession).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "cloud" }));
    await waitFor(() => expect(sessions.updateAgentSession).toHaveBeenCalledWith("s1", {
      provider_profile_id: "p2", model: "cloud",
    }));
  });

  it("没有替代连接也保留失效状态和配置入口", async () => {
    api.mockResolvedValue([]);
    listCapabilityModels.mockResolvedValue([]);
    mount();
    const button = await screen.findByRole("button", { name: /去配置模型/ });
    expect(button.textContent).toContain("连接不可用，请重新选择");
  });

  it("未列出的旧型号只保留当前显示和提示，不塞回可选列表或禁止临时型号", async () => {
    api.mockImplementation(async (path: string) => path.includes("provider-defaults")
      ? [] : [{ id: "p1", name: "本机", enabled: true }]);
    listCapabilityModels.mockResolvedValue([{ provider_profile_id: "p1", model: "installed" }]);
    mount({ id: "s1", provider_profile_id: "p1", model: "temporary" });
    const picker = await ready();
    expect(picker.textContent).toContain("temporary");
    expect(picker.textContent).toContain("不在启用列表");
    expect(await readHint(picker)).toContain("临时模型仍可使用");
    expect(document.querySelector('[data-option="p1::temporary"]')).toBeNull();
  });

  it("无密钥本机服务和可刷新凭据的网关保留可选，取消授权的连接不再列出", async () => {
    api.mockImplementation(async (path: string) => path.includes("provider-defaults")
      ? [] : [
        { id: "p1", name: "本机", enabled: true, is_mine: false, auth_type: "api_key" },
        { id: "p2", name: "订阅", enabled: true, auth_type: "oauth", oauth_linked: true, oauth_expired: true },
        { id: "p3", name: "取消授权", enabled: true, auth_type: "oauth", oauth_linked: false },
      ]);
    listCapabilityModels.mockResolvedValue(["p1", "p2", "p3"].map((id) => ({ provider_profile_id: id, model: id })));
    mount(null);
    await ready();
    expect([...document.querySelectorAll("[data-option]")].map((node) => node.textContent)).toEqual(["本机 · p1", "订阅 · p2"]);
  });

  it("目录给了 display_name 就显示名字:不把 Mosael Cloud 的 UUID 摆给用户", async () => {
    api.mockImplementation((path: string) =>
      path.includes("provider-defaults")
        ? Promise.resolve([])
        : Promise.resolve([{ id: "p1", name: "Mosael Cloud", enabled: true }]),
    );
    const id = "95ca58f2b18b4b39bffec49158d8ec49";
    listCapabilityModels.mockResolvedValue([
      { provider_profile_id: "p1", provider_name: "Mosael Cloud", model: id, display_name: "DeepSeek V4.1 Flash" },
    ]);
    mount({ id: "s1", provider_profile_id: "p1", model: id });
    const trigger = await ready();
    expect(trigger.textContent).toContain("DeepSeek V4.1 Flash");
    expect(trigger.textContent).not.toContain(id);
    expect(document.querySelector(`[data-option="${"p1"}::${id}"]`)?.textContent).toBe("DeepSeek V4.1 Flash");
  });

  it("多连接下受管模型的名字只显示一次", async () => {
    api.mockImplementation(async (path: string) => path.includes("provider-defaults") ? [] : [
      { id: "p1", name: "llama.cpp · tiny.gguf", enabled: true },
      { id: "p2", name: "Ollama", enabled: true },
    ]);
    listCapabilityModels.mockResolvedValue([
      { provider_profile_id: "p1", model: "ms-test", display_name: "tiny.gguf" },
      { provider_profile_id: "p2", model: "tiny" },
    ]);
    mount({ id: "s1", provider_profile_id: "p1", model: "ms-test" });
    await ready();
    expect([...document.querySelectorAll("[data-option]")].map((option) => option.textContent))
      .toEqual(["llama.cpp · tiny.gguf", "Ollama · tiny"]);
  });

  it("只列会对话、配置了的模型 —— 不是每条连接的整份目录", async () => {
    //: 付费实测:百炼一条连接的目录 277 行,生视频的 wan2.2-s2v、作曲的 fun-music、没配置的 kimi-k3 都摊在对话模型的下拉里。
    api.mockImplementation((path: string) =>
      path.includes("provider-defaults")
        ? Promise.resolve([{ capability: "chat", provider_profile_id: "p2", model: "qwen-plus" }])
        : Promise.resolve([
            { id: "p1", name: "Kimi", enabled: true },
            { id: "p2", name: "阿里云百炼", enabled: true },
            { id: "p3", name: "火山方舟", enabled: true },
          ]),
    );
    listCapabilityModels.mockResolvedValue([
      { provider_profile_id: "p1", provider_name: "Kimi", model: "k3" },
      { provider_profile_id: "p2", provider_name: "阿里云百炼", model: "qwen-plus" },
    ]);
    listProviderModels.mockResolvedValue([{ id: "wan2.2-s2v" }, { id: "fun-music-v1" }, { id: "kimi-k3" }]);
    mount({ id: "s1", provider_profile_id: "p1", model: "k3" });
    await ready();
    const offered = [...document.querySelectorAll("[data-option]")].map((one) => one.textContent);
    expect(offered).toEqual(["Kimi · k3", "阿里云百炼 · qwen-plus"]);
    expect(listCapabilityModels).toHaveBeenCalledWith("chat");
    expect(listProviderModels).not.toHaveBeenCalled();
  });
});

describe("还没有会话时(草稿)", () => {
  it("照样能选模型:记在草稿上,不为它建一段空对话;第一句话发出去建会话时一起带上", async () => {
    window.sessionStorage.clear();
    api.mockImplementation((path: string) =>
      path.includes("provider-defaults")
        ? Promise.resolve([])
        : Promise.resolve([{ id: "p1", name: "连接", enabled: true }]),
    );
    listCapabilityModels.mockResolvedValue([
      { provider_profile_id: "p1", provider_name: "连接", model: "m-fast" },
      { provider_profile_id: "p1", provider_name: "连接", model: "m-deep" },
    ]);
    sessions.listAgentSessions.mockResolvedValue([]);
    mount(null);

    //: 此前这里是一个点不动的占位 —— 空工作区里第一条消息只能用默认模型发。
    fireEvent.click(await screen.findByRole("button", { name: "m-deep" }));
    await waitFor(() =>
      expect(readDraftSettings("ws", { kind: "studio", id: "" })).toEqual({ provider_profile_id: "p1", model: "m-deep" }),
    );
    expect(sessions.createAgentSession).not.toHaveBeenCalled();
    expect(sessions.updateAgentSession).not.toHaveBeenCalled();
  });
});
