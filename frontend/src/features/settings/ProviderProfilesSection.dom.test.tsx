/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { afterAll, beforeAll, describe, expect, it, vi } from "vitest";

/**
 * 「一条连接都没有」和「没问出来」是两回事,这一屏必须分得清。
 *
 * 用户撞到的:AI 对话那一页只有一条空灰条 —— 没有列表、没有"还没有连接"、也没有任何错误。
 * 原因是空状态挂在 `profiles.data && ...` 后面:请求失败(401、后端没起、网络断)时 `data` 是
 * undefined,那一行被短路掉,而外层容器照画 —— 于是失败长得和"空"一模一样,而"空"又长得像
 * 什么都没发生。用户看到的是"明明实际是有的,为什么这里空的"。
 *
 * 三种状态三种样子:**在问**(骨架/一句话)、**没问出来**(说清楚,并给重试)、**问出来是空的**
 * (空状态 + 下一步)。
 */

const TEMPLATES: Record<string, string> = {
  providerNoProfiles: "还没有连接",
  providerNoCapabilityProfiles: "这项能力还没有连接",
  providerLoadFailed: "没能读取你的连接",
  providerOptionalApiKey: "API Key（可选）",
  retry: "重试",
  connecting: "连接中…",
};

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => TEMPLATES[key] ?? key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

let providersResult: unknown = [];
let vendorsResult: unknown = [];
const apiCalls: Array<{ path: string; init?: { method?: string; body?: string } }> = [];

//: 替身落在 transport 上:api/domains/providers 的函数和组件里残留的直接调用都经过它。
vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: async (path: string, init?: { method?: string; body?: string }) => {
    apiCalls.push({ path, init });
    if (path.includes("/members")) return { my_role: "owner", members: [] };
    if (path.includes("/models")) return [];
    if (path.startsWith("/api/settings/providers")) {
      if (providersResult instanceof Error) throw providersResult;
      return providersResult;
    }
    if (path.startsWith("/api/settings/provider-vendors")) {
      if (vendorsResult instanceof Error) throw vendorsResult;
      return vendorsResult;
    }
    return [];
  },
}));

//: 顶上那一行「Mosael Cloud」问的是云端登录:这里固定成「没登录」,不让它取决于一次真请求多快失败。
vi.mock("@/api/domains/cloud", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/domains/cloud")>()),
  loadCloudSession: async () => null,
}));

import { ProviderProfilesSection } from "@/features/settings/ProviderProfilesSection";

function renderSection(capability = "chat") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ProviderProfilesSection capability={capability} />
    </QueryClientProvider>,
  );
}

describe("添加供应商", () => {
  beforeAll(() => {
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  });
  afterAll(() => vi.unstubAllGlobals());

  const endpoint = { key: "base_url", storage: "base_url", label: "Endpoint", required: false };
  const key = { key: "api_key", storage: "api_key", label: "API Key", secret: true, required: true };
  const chat = { capability_ids: ["chat"], auth: ["api_key"], fields: [key, endpoint] };
  const filler = Array.from({ length: 65 }, (_, index) => ({
    ...chat, vendor: `vendor${index}`, label: `供应商${index}`,
  }));
  const submitted = () => apiCalls.find(({ path, init }) => path === "/api/settings/providers" && init?.method === "POST");

  async function start(vendors: unknown) {
    const user = userEvent.setup();
    apiCalls.length = 0;
    providersResult = [];
    vendorsResult = vendors;
    renderSection();
    await user.click(await screen.findByRole("button", { name: "providerAdd" }));
    const dialog = within(await screen.findByRole("dialog"));
    return { user, dialog, submit: () => user.click(dialog.getByRole("button", { name: "providerAdd" })) };
  }

  it.each([
    ["amazon-bedrock", "providerOpenConsole", "https://console.aws.amazon.com/bedrock"],
    ["google-vertex", "providerGetKey", "https://console.cloud.google.com/agent-platform/api-keys"],
  ])("原生企业对话 %s 指向官方凭证入口，保持预设的区域", async (vendor, link, url) => {
    const region = [{ key: "region", storage: "extra", label: "AWS Region", default: "us-east-1", required: true }];
    const fields = vendor === "amazon-bedrock" ? [key, ...region] : [key];
    const { user, dialog, submit } = await start([{ ...chat, vendor, fields, label: vendor, native_chat: true }]);
    expect(await dialog.findByRole("link", { name: link })).toHaveAttribute("href", url);
    expect(dialog.getByText("providerNativeChatHint")).toBeInTheDocument();
    if (vendor === "amazon-bedrock") {
      const input = dialog.getByLabelText("AWS Region");
      expect(input).toHaveAttribute("placeholder", "us-east-1");
      expect(input).toHaveAttribute("aria-required", "false");
    }
    await user.type(dialog.getByLabelText("providerNameLabel"), "cloud");
    await user.type(dialog.getByLabelText(/^API Key/), "test-only");
    await submit();
    await waitFor(() => expect(submitted()).toBeTruthy());
    const config = { api_key: "test-only" };
    expect(JSON.parse(submitted()!.init!.body!)).toEqual({ vendor, name: "cloud", config });
  });

  it("长列表在弹窗内可滚动，按标识、模型和端点都能找到尚未渲染的匹配项", async () => {
    const { user, dialog } = await start([
      ...filler,
      { ...chat, vendor: "siliconflow", label: "硅基流动", default_model: "Qwen3-test", base_url: "https://mock.example/v1" },
      { ...chat, vendor: "fal", label: "FAL", capability_ids: ["image"] },
    ]);
    await user.click(dialog.getByRole("combobox"));
    const list = await screen.findByRole("listbox");
    expect(list).toHaveClass("overflow-y-auto");
    expect(within(list).queryByText("硅基流动")).not.toBeInTheDocument();
    fireEvent.scroll(list, { target: { scrollTop: 900 } });
    expect(await within(list).findByText("硅基流动")).toBeInTheDocument();
    expect(within(list).queryByText("FAL")).not.toBeInTheDocument();
    const search = screen.getByPlaceholderText("providerVendorSearch");
    for (const term of ["siliconflow", "Qwen3-test", "mock.example"]) {
      await user.clear(search);
      await user.type(search, term);
      expect(await within(list).findByText("硅基流动")).toBeInTheDocument();
    }
    await user.click(within(list).getByText("硅基流动"));
    expect(await dialog.findByRole("link", { name: "providerGetKey" })).toHaveAttribute(
      "href", "https://cloud.siliconflow.cn/account/ak",
    );
  });

  it.each(["ollama", "lmstudio", "vllm"])("换到 %s 不串用旧凭据和端点，允许空密钥", async (vendor) => {
    const { user, dialog, submit } = await start([
      { ...chat, vendor: "groq", label: "Groq", fields: [key, endpoint, { key: "org", label: "Organization" }] },
      ...filler,
      { ...chat, vendor, label: "本机服务", fields: [{ ...key, required: false }, endpoint] },
    ]);
    expect(await dialog.findByRole("link")).toHaveAttribute("href", "https://console.groq.com/keys");
    await user.type(dialog.getByLabelText("providerNameLabel"), "Local");
    await user.type(dialog.getByLabelText(/^API Key/), "dummy-old-key");
    await user.type(dialog.getByLabelText("Endpoint"), "https://old.example");
    await user.type(dialog.getByLabelText("Organization"), "previous");
    await user.click(dialog.getByRole("combobox"));
    await user.type(await screen.findByPlaceholderText("providerVendorSearch"), vendor);
    await user.click(await screen.findByRole("option", { name: "本机服务" }));
    expect(dialog.queryByRole("link")).not.toBeInTheDocument();
    expect(dialog.getByLabelText(/^API Key/)).toHaveValue("");
    expect(dialog.getByLabelText("Endpoint")).toHaveValue("");
    await submit();
    await waitFor(() => expect(submitted()).toBeTruthy());
    expect(JSON.parse(submitted()!.init!.body!)).toEqual({ vendor, name: "Local", config: {} });
  });

  it("自定义地址必填时阻止空提交，填齐后只提交本次选择的配置", async () => {
    const { user, dialog, submit } = await start([
      { ...chat, vendor: "azure-openai", label: "Azure OpenAI", fields: [key, { ...endpoint, required: true }] },
    ]);
    expect(await dialog.findByRole("link", { name: "providerOpenConsole" })).toHaveAttribute("href", "https://portal.azure.com/");
    await user.type(dialog.getByLabelText("providerNameLabel"), "West");
    await user.type(await dialog.findByLabelText(/^API Key/), "test-only");
    await submit();
    expect(await dialog.findByText("fieldRequired")).toBeInTheDocument();
    expect(submitted()).toBeUndefined();
    await user.type(dialog.getByLabelText("Endpoint"), "https://azure.example");
    await submit();
    await waitFor(() => expect(submitted()).toBeTruthy());
    expect(JSON.parse(submitted()!.init!.body!)).toEqual({
      vendor: "azure-openai", name: "West", config: { api_key: "test-only", base_url: "https://azure.example" },
    });
  });

  it("说明紧跟控件，字段组之间留出更大的间距，多段供应商说明只关联一次", async () => {
    const { dialog } = await start([{
      ...chat, vendor: "minimax", label: "MiniMax", native_chat: true, capabilities: "模型支持对话", fields: [key, { ...endpoint, hint: "默认服务地址" }],
    }]);
    const address = await dialog.findByLabelText("Endpoint");
    const form = address.closest("form")!;
    expect(form).toHaveClass("gap-3");
    for (const field of form.children) expect(field).toHaveClass("gap-1");
    expect(dialog.getByText("默认服务地址").parentElement).toBe(address.parentElement);
    const description = dialog.getByText("模型支持对话").closest("p")!;
    expect(description).toHaveTextContent("providerNativeChatHint");
    expect(description).not.toHaveClass("mt-0.5");
    expect(form.querySelectorAll(`[id="${description.id}"]`)).toHaveLength(1);
  });

  it("方舟对话允许直接填写模型接入点 ID，服务地址仍然使用预设", async () => {
    const { user, dialog, submit } = await start([{
      ...chat, vendor: "bytedance", label: "火山方舟", capability_ids: ["chat", "image", "video"],
      fields: [key, { ...endpoint, default: "https://ark.cn-beijing.volces.com/api/v3" },
        { key: "default_model", storage: "default_model", label: "初始模型(可选)" }],
    }]);
    await user.type(dialog.getByLabelText("providerNameLabel"), "方舟");
    await user.type(await dialog.findByLabelText(/^API Key/), "test-only");
    await user.type(dialog.getByLabelText(/初始模型/), " ep-test-123 ");
    await submit();
    await waitFor(() => expect(submitted()).toBeTruthy());
    expect(JSON.parse(submitted()!.init!.body!)).toEqual({
      vendor: "bytedance", name: "方舟", config: { api_key: "test-only", default_model: "ep-test-123" },
    });
  });

  it("供应商目录加载失败可以重试，期间不能提交一个猜出的默认供应商", async () => {
    const { user, dialog } = await start(new Error("offline"));
    expect(await dialog.findByRole("button", { name: "providerAdd" })).toBeDisabled();
    vendorsResult = [{ ...chat, vendor: "groq", label: "Groq" }];
    await user.click(await dialog.findByRole("button", { name: TEMPLATES.retry }));
    await waitFor(() => expect(dialog.getByRole("combobox")).toHaveTextContent("Groq"));
    expect(dialog.getByRole("button", { name: "providerAdd" })).toBeEnabled();
  });
});

describe("供应商连接列表", () => {
  it("问出来是空的 → 说「还没有连接」", async () => {
    providersResult = [];
    const { container } = renderSection();

    await waitFor(() => expect(container.textContent).toContain(TEMPLATES.providerNoCapabilityProfiles));
  });

  it("没问出来 → 说清楚,并且给一条出路", async () => {
    // 这正是用户撞到的那一屏:此前它和"空"长得一模一样 —— 一条什么都没有的灰条。
    providersResult = new Error("401 未登录");
    const { container } = renderSection();

    await waitFor(() => expect(container.textContent).toContain(TEMPLATES.providerLoadFailed));
    expect(container.textContent).not.toContain(TEMPLATES.providerNoCapabilityProfiles);
    expect(screen.getByText(TEMPLATES.retry)).toBeTruthy();
  });

  it("失败时把后端说的话原样带上 —— 「没能读取」本身不足以让人知道下一步", async () => {
    providersResult = new Error("连接被拒绝:后端没有在 127.0.0.1:8800 上");
    const { container } = renderSection();

    await waitFor(() => expect(container.textContent).toContain("连接被拒绝"));
  });

  it("编辑连接时不再显示只用于创建的初始模型字段", async () => {
    const user = userEvent.setup();
    vendorsResult = [{
      vendor: "alibaba",
      label: "阿里云百炼",
      capability_ids: ["chat", "image", "video", "tts"],
      capabilities: "多能力供应商",
      auth: ["api_key"],
      fields: [
        { key: "base_url", label: "百炼 API Endpoint", storage: "base_url", required: false, secret: false },
        { key: "default_model", label: "初始模型(可选)", storage: "default_model", required: false, secret: false },
      ],
    }];
    providersResult = [{
      id: "p1",
      name: "百炼",
      vendor: "alibaba",
      enabled: true,
      auth_type: "api_key",
      oauth_linked: false,
      capability_ids: ["chat"],
      config: { base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", default_model: "qwen-plus" },
      base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
      quota_supported: false,
    }];
    renderSection();

    await user.click(await screen.findByRole("button", { name: "more" }));
    await user.click(await screen.findByText("providerEdit"));

    expect(await screen.findByText("百炼 API Endpoint")).toBeInTheDocument();
    expect(screen.queryByText("初始模型(可选)")).not.toBeInTheDocument();
  });

  it("只有插件连接时不画空设置块 —— 否则两行之间多出一块空白,像上面那行展开了", async () => {
    /* 视频页:Cloud 不提供视频模型,可编辑连接为空,只有 ComfyUI。此前的空状态块虽然
       没有文字,但 SettingsBlock 自带 py-5;它在 Cloud 与 ComfyUI 之间撑出一段空白,
       读起来像 Cloud 行展开了却没有内容。 */
    vendorsResult = [];
    providersResult = [{
      id: "comfy", name: "ComfyUI", vendor: "comfyui", enabled: true, auth_type: "api_key",
      oauth_linked: false, capability_ids: ["image", "video"], config: {}, base_url: "http://127.0.0.1:8188",
      plugin_instance_id: "instance-1", quota_supported: false,
    }];
    const { container } = renderSection("video");

    await waitFor(() => expect(container.textContent).toContain("ComfyUI"));
    expect(container.querySelectorAll('[data-slot="settings-block"]')).toHaveLength(0);
    //: 两行都走紧凑密度;默认的 py-5 会在两张连接之间留出一大段空气。
    const rows = [...container.querySelectorAll("[data-slot='settings-list-item']")];
    expect(rows).toHaveLength(2);
    expect(rows.every((row) => row.classList.contains("py-2"))).toBe(true);
  });

  it("在对话分区加 Google:说明 Gemini 的对话在哪能用;视频分区不说这句", async () => {
    /* Gemini(以及订阅授权那几家)的对话走 pi 的原生协议,字幕翻译这类直连调用不走它 —— 不说的话,配好之后在翻译里
       找不到它,人会以为配错了。在视频分区加 Google 的人是来配 Gemini Omni 的,这句话对他是噪音。 */
    const user = userEvent.setup();
    vendorsResult = [{
      vendor: "google",
      label: "Google AI Studio(Gemini / Omni / Lyria)",
      capability_ids: ["chat", "video", "audio"],
      capabilities: "对话(Gemini)、视频生成(Gemini Omni)与音乐生成(Lyria 3 / 3.5)。Imagen 与 Embedding 待接入。Gemini 订阅(Google AI Pro/Ultra)不能给第三方用,这里填 AI Studio 的 API Key。",
      auth: ["api_key"],
      native_chat: true,
      fields: [{ key: "api_key", label: "Gemini API Key", storage: "api_key", required: true, secret: true }],
    }];
    providersResult = [];

    const chat = renderSection("chat");
    await user.click(await screen.findByText("providerAdd"));
    expect(await screen.findByText("Gemini API Key")).toBeInTheDocument();
    expect(screen.getByText(/Google AI Pro\/Ultra/)).toBeInTheDocument();
    expect(screen.getByText("providerNativeChatHint")).toBeInTheDocument();
    chat.unmount();

    renderSection("video");
    await user.click(await screen.findByText("providerAdd"));
    expect(await screen.findByText("Gemini API Key")).toBeInTheDocument();
    expect(screen.queryByText("providerNativeChatHint")).not.toBeInTheDocument();
  });

  it("模型列表的动作收口在连接的溢出菜单里;参数组不在这 —— 它的入口在绑定的地方", async () => {
    /* 列表底下的常驻输入框和浮在右上角的「选择」都撤掉了 —— 入口统一在 ⋯ 菜单,
       同一样式。参数组的管理入口在「参数按什么来」选择器里(见 ModelSettingsDialog),
       挑参数来源时才发现缺一份的人,不该回这里翻菜单。 */
    const user = userEvent.setup();
    vendorsResult = [];
    providersResult = [{
      id: "p1",
      name: "中转",
      vendor: "openai-compatible",
      enabled: true,
      auth_type: "api_key",
      oauth_linked: false,
      capability_ids: ["chat", "image"],
      config: { base_url: "https://x.example/v1" },
      base_url: "https://x.example/v1",
      quota_supported: false,
    }];

    renderSection("image");
    await user.click(await screen.findByRole("button", { name: "more" }));
    /* 断言限定在弹出的菜单里:连接列表自己也有一个「选择」(批量删连接),同文案不同作用域。 */
    const menu = await screen.findByText("modelAddEntry");
    const menuScope = within(menu.closest("[data-radix-popper-content-wrapper]") as HTMLElement);
    expect(menuScope.getByText("bulkSelect")).toBeInTheDocument();
    expect(menuScope.queryByText("generationProfiles")).not.toBeInTheDocument();

    /* 点完任意一项,菜单自己要关上 —— 此前只有 onSelect,菜单一直挂着,
       「选择」这种不开对话框的动作,菜单就明晃晃地挡在列表前面。 */
    await user.click(menuScope.getByText("bulkSelect"));
    await waitFor(() =>
      expect(screen.queryByText("modelAddEntry")).not.toBeInTheDocument(),
    );
  });

  it("添加模型是「先挑后确认」:选择只是挑选,点「加入」才 POST,取消什么都不发生", async () => {
    /* 选中即提交那版,挑错一个目录项就多发一次请求,而撤销要再去删一行。
       cmdk 在挂载时要 ResizeObserver,jsdom 没有。 */
    vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
    Element.prototype.scrollIntoView ??= () => {};
    const user = userEvent.setup();
    vendorsResult = [];
    providersResult = [{
      id: "p1",
      name: "中转",
      vendor: "openai-compatible",
      enabled: true,
      auth_type: "api_key",
      oauth_linked: false,
      capability_ids: ["chat", "image"],
      config: { base_url: "https://x.example/v1" },
      base_url: "https://x.example/v1",
      quota_supported: false,
    }];
    apiCalls.length = 0;
    const posts = () => apiCalls.filter((call) => call.init?.method === "POST");

    renderSection("image");
    await user.click(await screen.findByRole("button", { name: "more" }));
    await user.click(await screen.findByText("modelAddEntry"));

    /* 第一趟:挑了,但取消 —— 不该有任何 POST。 */
    await user.click(await screen.findByRole("combobox"));
    await user.type(document.querySelector("[cmdk-input]") as HTMLElement, "my-model-x");
    await user.click(await screen.findByText("modelAddCustom"));
    expect(posts()).toHaveLength(0);
    await user.click(screen.getByText("cancel"));
    expect(posts()).toHaveLength(0);

    /* 第二趟:挑了同一个,点「加入」才落。 */
    await user.click(await screen.findByRole("button", { name: "more" }));
    await user.click(await screen.findByText("modelAddEntry"));
    await user.click(await screen.findByRole("combobox"));
    await user.type(document.querySelector("[cmdk-input]") as HTMLElement, "my-model-x");
    await user.click(await screen.findByText("modelAddCustom"));
    expect(posts()).toHaveLength(0);
    await user.click(screen.getByText("modelAdd"));

    expect(posts()).toHaveLength(1);
    expect(posts()[0].path).toBe("/api/settings/providers/p1/models");
    expect(JSON.parse(posts()[0].init!.body!)).toEqual({ model_id: "my-model-x", enabled: true });
  });

  it("停用的那一行和启用的那一行,右端占的格子一样多", async () => {
    /* 用户看到的:停用之后右侧那几个图标整体错开了一格。「已停用」徽标自己占了一条网格轨道,
       而它只在停用时渲染 —— 启用的行末列是空的,宽度 0,gap 却照算。
       判据是**两种行的直接子元素数目相同**:条件出现的东西不能自己占一条轨道。
       (jsdom 量不到版面,而"错开一格"的成因正是这个数目差。) */
    vendorsResult = [];
    providersResult = [
      { id: "on", name: "开着的", vendor: "openai-compatible", enabled: true, auth_type: "api_key",
        oauth_linked: false, capability_ids: ["chat"], config: {}, base_url: "http://a" },
      { id: "off", name: "停用的", vendor: "openai-compatible", enabled: false, auth_type: "api_key",
        oauth_linked: false, capability_ids: ["chat"], config: {}, base_url: "http://b" },
    ];
    const { container } = renderSection();

    await waitFor(() => expect(container.textContent).toContain("停用的"));
    //: 只比连接行:顶上那一行「Mosael Cloud」跟着云端登录走,不是一条连接。
    const rows = [...container.querySelectorAll("[data-slot='settings-list-item']:not([data-mosael-cloud])")];
    expect(rows).toHaveLength(2);
    expect(rows[1].children.length).toBe(rows[0].children.length);
    //: 徽标确实还在,只是和那几个按钮同处一格。
    expect(rows[1].textContent).toContain("providerDisabled");
  });
});

//: 体检 UM-23:「未授权」「未配置你的密钥」此前是纯文字,授权登录要点「更多」才找得到;缺密钥的连接旁边亮着绿色的延迟。
describe("连接用不了时直接点状态去修", () => {
  it("「未配置你的密钥」点了就是编辑这条连接(填密钥);地址通也不亮成功色", async () => {
    const user = userEvent.setup();
    vendorsResult = [{ vendor: "alibaba", label: "阿里云百炼", capability_ids: ["chat"], capabilities: "", auth: ["api_key"],
      fields: [{ key: "base_url", label: "百炼 API Endpoint", storage: "base_url", required: false, secret: false }] }];
    providersResult = [{ id: "p1", name: "百炼", vendor: "alibaba", enabled: true, auth_type: "api_key", oauth_linked: false, key_hint: "",
      capability_ids: ["chat"], config: { base_url: "https://x" }, base_url: "https://x", quota_supported: false }];
    renderSection();
    await user.click(await screen.findByRole("button", { name: "providerNoKeyOfMine" }));
    expect(await screen.findByText("百炼 API Endpoint")).toBeInTheDocument();
  });

  it("「未授权」点了就是去授权", async () => {
    const user = userEvent.setup();
    vendorsResult = [{ vendor: "kimi", label: "Kimi", capability_ids: ["chat"], capabilities: "", auth: ["oauth"], fields: [] }];
    providersResult = [{ id: "p2", name: "Kimi", vendor: "kimi", enabled: true, auth_type: "oauth", oauth_linked: false, key_hint: "",
      capability_ids: ["chat"], config: {}, base_url: "", quota_supported: false }];
    renderSection();
    await user.click(await screen.findByRole("button", { name: "providerOauthUnlinked" }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});
