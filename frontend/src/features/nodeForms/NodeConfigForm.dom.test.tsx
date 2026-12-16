/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

/**
 * 节点表单离开工作流也能用:没有图、没有数据边,只给声明和配置。
 *
 * 创意画板上「跑一个工具」的格子就是这种宿主 —— 它要的是同一张表单(同样的下拉来源、同样的
 * 基础 / 高级分档、同样按素材类型给素材),而不是再抄一份。这里用的节点类型名是假的,钉住
 * 「表单不认识具体节点」。
 */

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { TooltipProvider } from "@/components/ui/tooltip";
import { fieldHeights } from "@/test/fieldTier";
import {
  NodeConfigForm,
  nodeConfigTiers,
  useNodeFieldOptions,
  type ConfigSpec,
} from "@/features/nodeForms/NodeConfigForm";

beforeAll(() => {
  vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
  Object.assign(Element.prototype, {
    hasPointerCapture: () => false,
    setPointerCapture: () => {},
    releasePointerCapture: () => {},
    scrollIntoView: () => {},
  });
});
const originalFetch = globalThis.fetch;
afterEach(() => {
  globalThis.fetch = originalFetch;
});

//: 形状和 /api/workflows/node-types 发下来的一样(label、data_type 由后端贴好)。
const SPECS = {
  video: { type: "template", required: true, label: "视频", data_type: "asset" },
  platform: { type: "string", options_from: "some_source", label: "平台" },
  page: { type: "number", advanced: true, label: "页码" },
  expert: { type: "string", active_when: { platform: "x" }, label: "只对 x 有用" },
} as unknown as Record<string, ConfigSpec>;

function Host({ config, compact = false }: { config: Record<string, unknown>; compact?: boolean }) {
  const fieldOptions = useNodeFieldOptions({ specs: SPECS, config, workspaceId: "w1", nodeType: "plugin.any.tool" });
  const { basic } = nodeConfigTiers(SPECS, config);
  return (
    <NodeConfigForm
      fields={basic}
      config={config}
      workspaceId="w1"
      variables={[]}
      fieldOptions={fieldOptions}
      onSetConfig={vi.fn()}
      onTypeConfig={vi.fn()}
      onPatchConfig={vi.fn()}
      compact={compact}
    />
  );
}

function renderForm(config: Record<string, unknown>, compact = false) {
  const asked: string[] = [];
  globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://x");
    let body: unknown = [];
    if (url.pathname.endsWith("/workflows/field-options")) {
      asked.push(`${url.searchParams.get("source")}:${url.searchParams.get("node_type")}`);
      body = [{ value: "x", label: "X 平台" }];
    } else if (url.pathname.endsWith("/assets")) {
      asked.push("assets");
      body = { items: [{ id: "a1", name: "开场.mp4", original_filename: "open.mp4" }], next_cursor: null, total: 1 };
    }
    return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
  }) as never;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <Host config={config} compact={compact} />
      </TooltipProvider>
    </QueryClientProvider>,
  );
  return { asked, unmount: view.unmount };
}

const fieldKeys = () =>
  Array.from(document.querySelectorAll<HTMLElement>("[data-field-key]")).map((el) => el.dataset.fieldKey);

describe("节点表单", () => {
  //: 一个容器一个档(docs/DESIGN_LANGUAGE.md):字段的 size 是按排法算出来的(`size={size}`),静态棘轮看不见,这里在 DOM 上量。
  it("一张表单里的字段同一档:检查器那一列都是 md(40),画板弹层(compact)都是 sm(32)", async () => {
    for (const compact of [false, true]) {
      const { unmount } = renderForm({ platform: "x", expert: "" }, compact);
      await waitFor(() => expect(document.querySelectorAll("[data-field-key]").length).toBeGreaterThan(1));
      expect(fieldHeights(document.body), compact ? "compact" : "inspector").toEqual([compact ? "h-8" : "h-10"]);
      unmount();
    }
  });

  it("高级项和此刻不参与的字段都不在基础档里", () => {
    expect(nodeConfigTiers(SPECS, {}).basic.map(([key]) => key)).toEqual(["video", "platform"]);
    expect(nodeConfigTiers(SPECS, {}).advanced.map(([key]) => key)).toEqual(["page"]);
    expect(nodeConfigTiers(SPECS, { platform: "x" }).basic.map(([key]) => key)).toEqual(["video", "platform", "expert"]);
    expect(nodeConfigTiers(SPECS, {}, (key) => key === "video").basic.map(([key]) => key)).toEqual(["platform"]);
  });

  it("同组(one_of)前面一格填了字面量,后面那格不出现;前面只是引用 / 接了上游,后面那格留着作兜底", () => {
    const specs: Record<string, ConfigSpec> = {
      asset_id: { type: "template", one_of: "source" },
      file_path: { type: "template", one_of: "source" },
    };
    const keys = (config: Record<string, unknown>, isBound?: (key: string) => boolean) =>
      nodeConfigTiers(specs, config, undefined, isBound).basic.map(([key]) => key);
    expect(keys({})).toEqual(["asset_id", "file_path"]);
    expect(keys({ asset_id: "a1" })).toEqual(["asset_id"]);
    //: 后面那格填了字面量:前面这格还能接上游、把后面那格当兜底,不收。
    expect(keys({ file_path: "/tmp/x.mp4" })).toEqual(["asset_id", "file_path"]);
    expect(keys({}, (key) => key === "asset_id")).toEqual(["asset_id", "file_path"]);
    expect(keys({ asset_id: "{{up.asset_id}}" })).toEqual(["asset_id", "file_path"]);
    expect(keys({ asset_id: "a1", file_path: "/tmp/x.mp4" })).toEqual(["asset_id", "file_path"]);
  });

  it("兜底那格下面说一句:上游为空时才用它", () => {
    globalThis.fetch = vi.fn(async () => new Response("[]", { headers: { "content-type": "application/json" } })) as typeof fetch;
    const specs: Record<string, ConfigSpec> = {
      asset_id: { type: "template", one_of: "source" },
      file_path: { type: "template", one_of: "source" },
    };
    function OneOfHost({ config }: { config: Record<string, unknown> }) {
      const fieldOptions = useNodeFieldOptions({ specs, config, workspaceId: "w1", nodeType: "plugin.any.tool" });
      return (
        <NodeConfigForm
          fields={nodeConfigTiers(specs, config).basic}
          config={config}
          workspaceId="w1"
          variables={[]}
          fieldOptions={fieldOptions}
          onSetConfig={vi.fn()}
          onTypeConfig={vi.fn()}
          onPatchConfig={vi.fn()}
        />
      );
    }
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <OneOfHost config={{ asset_id: "{{up.asset_id}}" }} />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    expect(document.querySelector('[data-field-key="file_path"] [data-one-of-fallback]')?.textContent).toBe("wfOneOfFallbackHint");
    expect(document.querySelector('[data-field-key="asset_id"] [data-one-of-fallback]')).toBeNull();
  });

  it("没有宿主的连线时,字段只有手填 / 下拉,不给「接上游」的开关", async () => {
    renderForm({});
    await waitFor(() => expect(fieldKeys()).toEqual(["video", "platform"]));
    expect(document.body.textContent).not.toContain("wfInputManual");
    expect(screen.getByRole("group", { name: "视频" })).toHaveAttribute("aria-required", "true");
  });

  it("一串、每一项只能是那几个值之一(插件数组的 items.enum):多选,挑出来的一排 —— 不是单选下拉,也不是逐行手写", () => {
    const specs = {
      modes: { type: "list", label: "模式", options: ["fast", "slow", "hq"], option_labels: { hq: "高质量" } },
    } as unknown as Record<string, ConfigSpec>;
    const onSet = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <NodeConfigForm
            fields={Object.entries(specs)}
            config={{ modes: ["fast", "hq"] }}
            workspaceId="w1"
            variables={[]}
            fieldOptions={{ dynamicOptions: () => null, whyEmpty: () => ({ kind: "none" }), assets: [] }}
            onSetConfig={onSet}
            onTypeConfig={vi.fn()}
            onPatchConfig={vi.fn()}
          />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    const picked = document.querySelector("[data-slot='asset-list']");
    expect(picked, "多选控件").not.toBeNull();
    expect(within(picked as HTMLElement).getByText("高质量")).toBeTruthy();
    expect(within(picked as HTMLElement).getByText("fast")).toBeTruthy();
    expect(screen.queryByPlaceholderText("wfListItem")).toBeNull();
    fireEvent.click(screen.getAllByRole("button", { name: "wfAssetListRemove" })[0]);
    expect(onSet).toHaveBeenCalledWith("modes", ["hq"]);
  });

  it("text 字段就是一段字:一个普通的文本框,`{{…}}` 原样是字,不变成引用标签(画板上的模板字段)", () => {
    const specs = { caption: { type: "text", label: "文案", multiline: true } } as unknown as Record<string, ConfigSpec>;
    const onType = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient()}>
        <NodeConfigForm
          fields={Object.entries(specs)}
          config={{ caption: "写 {{不是引用}}" }}
          workspaceId="w1"
          variables={[]}
          fieldOptions={{ dynamicOptions: () => null, whyEmpty: () => ({ kind: "none" }), assets: [] }}
          onSetConfig={vi.fn()}
          onTypeConfig={onType}
          onPatchConfig={vi.fn()}
        />
      </QueryClientProvider>,
    );
    const field = document.querySelector<HTMLElement>('[data-field-key="caption"]')!;
    const box = within(field).getByRole("textbox") as HTMLTextAreaElement;
    expect(box.tagName).toBe("TEXTAREA");
    expect(box.rows).toBe(4);
    expect(box.value).toBe("写 {{不是引用}}");
  });

  describe("挑一样东西(场景 → 镜头)", () => {
    //: 形状和 scene_render 的声明一样,但用的是假节点名 —— 表单只认声明。
    const PICK = {
      scene: { type: "template", required: true, label: "3D 场景", options_from: "scenes" },
      shot: { type: "template", label: "镜头", depends_on: "scene", options_from: "scene_shots", sole_option_default: true },
    } as unknown as Record<string, ConfigSpec>;

    function PickHost({ config, references, boundValues, variables = [], onSet = vi.fn() }: {
      config: Record<string, unknown>;
      references?: boolean;
      boundValues?: Record<string, string>;
      variables?: string[];
      onSet?: (key: string, value: unknown) => void;
    }) {
      const fieldOptions = useNodeFieldOptions({ specs: PICK, config, workspaceId: "w1", nodeType: "x.render", boundValues });
      return (
        <NodeConfigForm
          fields={Object.entries(PICK)}
          config={config}
          workspaceId="w1"
          variables={variables}
          fieldOptions={fieldOptions}
          onSetConfig={onSet}
          onTypeConfig={onSet}
          onPatchConfig={vi.fn()}
          references={references}
        />
      );
    }

    function mountPick(props: React.ComponentProps<typeof PickHost>) {
      const asked: string[] = [];
      globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), "http://x");
        const source = url.searchParams.get("source");
        const parent = url.searchParams.get("parent") ?? "";
        asked.push(`${source}:${parent}`);
        const body = source === "scenes"
          ? [{ value: "s1", label: "客厅" }]
          : parent === "s1" ? [{ value: "shot-1", label: "开场" }] : [];
        return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
      }) as never;
      render(
        <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
          <TooltipProvider>
            <PickHost {...props} />
          </TooltipProvider>
        </QueryClientProvider>,
      );
      return { asked };
    }
    const trigger = (key: string) =>
      within(document.querySelector<HTMLElement>(`[data-field-key="${key}"]`)!).getByRole("combobox");

    it("只有一个镜头:留空就显示它,不替人写进配置", async () => {
      const onSet = vi.fn();
      const { asked } = mountPick({ config: { scene: "s1" }, onSet });
      await waitFor(() => expect(trigger("shot").textContent).toContain("开场"));
      expect(asked).toContain("scene_shots:s1");
      expect(onSet).not.toHaveBeenCalled();
    });

    it("场景接的是上游:值到运行时才有,不去查,说清楚", async () => {
      const { asked } = mountPick({ config: {}, boundValues: { scene: "" } });
      await waitFor(() => expect(trigger("shot").textContent).toContain("wfParentFromUpstream"));
      expect(asked.some((one) => one.startsWith("scene_shots"))).toBe(false);
      expect(trigger("shot")).toBeDisabled();
    });

    it("父字段还没选时不请求子清单,禁用并提示先选父字段", async () => {
      const { asked } = mountPick({ config: {} });
      await waitFor(() => expect(asked).toContain("scenes:"));
      expect(asked.some((one) => one.startsWith("scene_shots"))).toBe(false);
      expect(trigger("shot")).toBeDisabled();
      expect(trigger("shot").textContent).toContain("wfPickParentFirst");
    });

    it("场景是一段 `{{…}}` 引用时同样不查:那不是一个场景 id", async () => {
      const { asked } = mountPick({ config: { scene: "{{input.scene_id}}" }, references: true });
      await waitFor(() => expect(trigger("shot").textContent).toContain("wfParentFromUpstream"));
      expect(asked.some((one) => one.startsWith("scene_shots"))).toBe(false);
    });

    it("工作流里:清单后面列上游的输出,手敲只收引用,存着的引用显示成引用", async () => {
      const user = userEvent.setup();
      const onSet = vi.fn();
      mountPick({
        config: { shot: "shot-{{loop.item.n}}" },
        references: true,
        variables: ["{{build.scene_id}}"],
        onSet,
      });
      //: 官方模板里写的是 `shot-{{loop.item.shot_number}}` —— 下拉不能把它显示成空白;字和引用混写,
      //: 和提示词同一个编辑器显示(引用是整块的标签),不摆双括号。
      const shot = document.querySelector<HTMLElement>('[data-field-key="shot"]')!;
      await waitFor(() => expect([...shot.querySelectorAll("[data-ref-chip]")].map((chip) => chip.textContent)).toEqual(["loop · item · n"]));
      expect(shot.textContent).toContain("shot-");
      expect(shot.textContent).not.toContain("{{");

      await user.click(trigger("scene"));
      expect(await screen.findByRole("option", { name: /客厅/ })).toBeTruthy();
      expect(screen.getByRole("option", { name: "build · scene_id" })).toBeTruthy();
      //: 随手敲一串字不是一个场景:不给「使用」。
      await user.keyboard("随便写写");
      expect(screen.queryByText(/wfUseReference/)).toBeNull();
      await user.clear(document.querySelector<HTMLInputElement>("[cmdk-input]")!);
      await user.keyboard("{{{{input.scene_id}}");
      await user.click(await screen.findByText(/wfUseReference/));
      expect(onSet).toHaveBeenLastCalledWith("scene", "{{input.scene_id}}");
    });
  });

  it("素材字段声明了收哪几种(转写:音频和视频),下拉只列那几种", async () => {
    const specs = { clip: { type: "text", label: "音视频", data_type: "asset", media: ["audio", "video"] } } as unknown as Record<string, ConfigSpec>;
    globalThis.fetch = vi.fn(async () => new Response(JSON.stringify({ items: [
      { id: "i1", name: "封面.png", kind: "image" },
      { id: "a1", name: "口播.wav", kind: "audio" },
      { id: "v1", name: "开场.mp4", kind: "video" },
    ], next_cursor: null, total: 3 }), { status: 200, headers: { "content-type": "application/json" } })) as never;
    function MediaHost() {
      const fieldOptions = useNodeFieldOptions({ specs, config: {}, workspaceId: "w1", nodeType: "x.transcribe" });
      return (
        <NodeConfigForm fields={Object.entries(specs)} config={{}} workspaceId="w1" variables={[]}
                        fieldOptions={fieldOptions} onSetConfig={vi.fn()} onTypeConfig={vi.fn()} onPatchConfig={vi.fn()} />
      );
    }
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MediaHost />
      </QueryClientProvider>,
    );
    const trigger = within(document.querySelector<HTMLElement>('[data-field-key="clip"]')!).getByRole("combobox");
    await waitFor(() => expect(trigger).not.toBeDisabled());
    fireEvent.keyDown(trigger, { key: "Enter" });
    expect(await screen.findByRole("option", { name: "口播.wav" })).toBeTruthy();
    expect(screen.getByRole("option", { name: "开场.mp4" })).toBeTruthy();
    expect(screen.queryByRole("option", { name: "封面.png" })).toBeNull();
  });

  it("下拉按声明去问后端,素材型字段给工作区素材", async () => {
    const { asked } = renderForm({ video: "a1" });
    await waitFor(() => expect(asked).toEqual(expect.arrayContaining(["some_source:plugin.any.tool", "assets"])));
    const video = document.querySelector<HTMLElement>('[data-field-key="video"]')!;
    await waitFor(() => expect(within(video).getByRole("combobox").textContent).toContain("开场.mp4"));
  });

  it("代码字段不给「接上游」的开关:上游的值会整段变成代码(接到 input 上才对)", () => {
    const specs = {
      expression: { type: "code", label: "脚本" },
      title: { type: "template", label: "标题" },
    } as unknown as Record<string, ConfigSpec>;
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <NodeConfigForm
            fields={Object.entries(specs)}
            config={{}}
            workspaceId="w1"
            variables={[]}
            fieldOptions={{ dynamicOptions: () => null, whyEmpty: () => ({ kind: "none" }) } as never}
            onSetConfig={vi.fn()}
            onTypeConfig={vi.fn()}
            onPatchConfig={vi.fn()}
            binding={{ isBound: () => false, setBound: vi.fn(), renderBound: () => null }}
          />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    const field = (key: string) => document.querySelector<HTMLElement>(`[data-field-key="${key}"]`)!;
    expect(within(field("expression")).queryByText("wfInputManual")).toBeNull();
    expect(within(field("title")).getByText("wfInputManual")).toBeTruthy();
  });

  it("列表字段使用本字段的作用域变量,不混入节点外层变量", async () => {
    const user = userEvent.setup();
    const specs = { rows: { type: "list", label: "行" } } as unknown as Record<string, ConfigSpec>;
    render(
      <QueryClientProvider client={new QueryClient()}>
        <TooltipProvider>
          <NodeConfigForm
            fields={Object.entries(specs)}
            config={{ rows: [] }}
            workspaceId="w1"
            variables={["{{outside.text}}"]}
            fieldVariables={{ rows: ["{{inside.text}}"] }}
            fieldOptions={{ dynamicOptions: () => null, whyEmpty: () => ({ kind: "none" }), assets: [] }}
            onSetConfig={vi.fn()}
            onTypeConfig={vi.fn()}
            onPatchConfig={vi.fn()}
          />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    await user.click(screen.getByRole("button", { name: "wfMapAdd" }));
    await user.click(screen.getByRole("combobox"));
    expect(await screen.findByRole("option", { name: "inside · text" })).toBeTruthy();
    expect(screen.queryByRole("option", { name: "outside · text" })).toBeNull();
  });
});

describe("收件人那一格:哪台机器人跟着一起写", () => {
  /**
   * 「收件人」存的是**某个飞书应用眼里**的 open_id / chat_id —— open_id 按应用隔离,同一个人的两串
   * id 互不通用。而清单本来就是按机器人列出来的(后端 field_options 的 `_feishu_bound_users` /
   * `_feishu_chats`),所以"这一项属于哪台"只有**清单**知道:选了 B 的人却让运行拿 A 去发,飞书直接拒
   * (维护者报的那一条)。选项里带着哪台就写哪台;没带就**什么都不写** —— 按 label 里的机器人名反推是猜。
   */
  const specs = {
    channel: { type: "string", default: "user", options: ["user", "chat"], label: "往哪发" },
    to: { type: "string", required: true, depends_on: "channel", options_from: "feishu_targets", allow_custom: true, label: "收件人" },
    bot: { type: "string", options_from: "feishu_bots", advanced: true, label: "机器人" },
  } as unknown as Record<string, ConfigSpec>;

  function renderRecipient(recipients: unknown[]) {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://x");
      const body = url.searchParams.get("source") === "feishu_targets" ? recipients : [];
      return new Response(JSON.stringify(body), { status: 200, headers: { "content-type": "application/json" } });
    }) as never;
    const onSetConfig = vi.fn();
    const onPatchConfig = vi.fn();
    function Host() {
      const config = { channel: "user" };
      const fieldOptions = useNodeFieldOptions({ specs, config, workspaceId: "w1", nodeType: "feishu_message" });
      return (
        <NodeConfigForm
          fields={Object.entries(specs)}
          config={config}
          workspaceId="w1"
          variables={[]}
          fieldOptions={fieldOptions}
          onSetConfig={onSetConfig}
          onTypeConfig={vi.fn()}
          onPatchConfig={onPatchConfig}
        />
      );
    }
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider>
          <Host />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    return { onSetConfig, onPatchConfig };
  }

  async function pick(label: string) {
    const user = userEvent.setup();
    const field = document.querySelector<HTMLElement>('[data-field-key="to"]')!;
    await user.click(within(field).getByRole("combobox"));
    await user.click(await screen.findByRole("option", { name: label }));
  }

  it("选了某一台机器人的收件人,`bot` 那一格跟着写成它", async () => {
    const { onPatchConfig } = renderRecipient([
      { value: "ou_b", label: "张三 · 机器人 B", bot_id: "bot-b" },
      { value: "ou_a", label: "张三 · 机器人 A", bot_id: "bot-a" },
    ]);
    await pick("张三 · 机器人 B");
    expect(onPatchConfig).toHaveBeenLastCalledWith("to", { to: "ou_b", bot: "bot-b" }, false);
  });

  it("清单没带是哪台的:只写这一格,绝不按名字猜一个机器人", async () => {
    const { onSetConfig, onPatchConfig } = renderRecipient([{ value: "ou_b", label: "张三 · 机器人 B" }]);
    await pick("张三 · 机器人 B");
    expect(onSetConfig).toHaveBeenLastCalledWith("to", "ou_b");
    expect(onPatchConfig).not.toHaveBeenCalled();
  });
});

describe("清单里已经没有这个值时,给出这一格的具体原因", () => {
  it("plugin_tools 存着的工具不在清单里:显示宿主给的插件原因,不只是「重新挑一个」", () => {
    const specs = {
      tool_name: { type: "string", required: true, label: "工具", options_from: "plugin_tools" },
    } as unknown as Record<string, ConfigSpec>;
    render(
      <TooltipProvider>
        <NodeConfigForm
          fields={Object.entries(specs)}
          config={{ tool_name: "douyin_web_fetch_one_video" }}
          workspaceId="w1"
          variables={[]}
          references
          fieldOptions={{
            dynamicOptions: () => [{ value: "other_tool", label: "其它工具" }],
            whyEmpty: () => ({ kind: "none" }),
            missingText: (key) => (key === "tool_name" ? "连接没有勾选这个工具:在插件页勾上它" : null),
            assets: [],
          }}
          onSetConfig={vi.fn()}
          onTypeConfig={vi.fn()}
          onPatchConfig={vi.fn()}
        />
      </TooltipProvider>,
    );
    expect(screen.getByRole("note").textContent).toBe("连接没有勾选这个工具:在插件页勾上它");
  });
});
