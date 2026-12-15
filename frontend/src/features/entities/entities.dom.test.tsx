/** @vitest-environment jsdom */
import React from "react";
import { voiceOption } from "@/test/voiceOption";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Entity, EntitySummary } from "@/api/client";

/**
 * 资产库(ADR 0027 / 0057)的页面:页签 + 封面卡片、详情里的设定卡(按组摆的图:换角度、起名字、设封面、组里排先后、
 * 移出、从素材库挂、拖文件进来导入再挂;关键词、配色)、专有字段(真人 / 虚构与授权声明)、「在哪里用过」,
 * 以及素材详情里的「属于哪些资产」、AI Studio 的「引用资产」;
 * 和社区之间:分享(真人要再确认一次)、状态与新版本、从社区导入、导入的真人「授权待你确认」。
 *
 * 接口一律是假的(api/client 整个换掉):判的是**界面发出去的请求**和**拿回来之后画出来的东西**。
 */

const api = vi.hoisted(() => ({
  listEntities: vi.fn(),
  getEntity: vi.fn(),
  createEntity: vi.fn(),
  updateEntity: vi.fn(),
  deleteEntity: vi.fn(),
  createVariant: vi.fn(),
  dismissLostReferences: vi.fn(),
  addEntityReference: vi.fn(),
  updateEntityReference: vi.fn(),
  removeEntityReference: vi.fn(),
  reorderEntityReferences: vi.fn(),
  getEntityUsage: vi.fn(),
  listAssetEntities: vi.fn(),
  getEntityCatalog: vi.fn(),
  listReferenceConnections: vi.fn(),
  importAsset: vi.fn(),
  listAssetPage: vi.fn(),
  fetchWorkflowFieldOptions: vi.fn(),
  fetchVoicePreview: vi.fn(),
  listVoices: vi.fn(),
  listTtsVoices: vi.fn(),
  listScenes: vi.fn(),
  listSceneModels: vi.fn(),
  drawEntity: vi.fn(),
  listGenerationOptions: vi.fn(async (_kind: string): Promise<unknown[]> => []),
  getMissingModel: vi.fn(),
  api: vi.fn(),
}));
//: 生成选项、「记着的模型叫什么」从 api/domains/generation 直接取(lib/generationOptions)
vi.mock("@/api/domains/generation", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/domains/generation")>()),
  listGenerationOptions: (kind: string) => api.listGenerationOptions(kind) as never,
  getMissingModel: (...args: unknown[]) => api.getMissingModel(...args) as never,
}));

//: 引擎音色的目录从 api/domains/speech 直接取(人物资产的音色选择器,和配音面板同一份)。
vi.mock("@/api/domains/speech", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/domains/speech")>()),
  listTtsVoices: (...args: unknown[]) => api.listTtsVoices(...args) as never,
}));

vi.mock("@/api/client", () => ({
  ...api,
  ENTITY_KINDS: ["character", "location", "prop", "pose", "costume"],
  assetThumbnailUrl: (id: string) => `/thumb/${id}`,
  assetPreviewUrl: (id: string) => `/preview/${id}`,
  assetFileUrl: (id: string) => `/file/${id}`,
  entityKeys: {
    all: (ws: string) => ["entities", ws],
    list: (ws: string, filters: Record<string, unknown> = {}) => ["entities", ws, "list", filters],
    detail: (ws: string, id: string) => ["entities", ws, "detail", id],
    usage: (ws: string, id: string) => ["entities", ws, "usage", id],
    ofAsset: (ws: string, id: string) => ["entities", ws, "asset", id],
    catalog: () => ["entity-catalog"],
  },
  entityReceipt: () => [],
  getJob: vi.fn(),
}));
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh" }),
}));
const playback = vi.hoisted(() => ({ playBlob: vi.fn(async () => {}), stopPlayback: vi.fn() }));
vi.mock("@/lib/audioPlayback", () => playback);
vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn(), info: vi.fn() } }));
const lightbox = vi.hoisted(() => ({ openImagePreview: vi.fn() }));
vi.mock("@/components/app/image-preview", () => ({ useImagePreview: () => lightbox }));

import { toast } from "sonner";
import { WithPageTrail } from "@/test/pageTrail";
import { EntitiesView } from "./EntitiesView";
import { readHint } from "@/test/hint";
import { AssetEntitiesList, SetAsReferenceDialog } from "./AssetEntities";

const CATALOG = {
  kinds: [
    { kind: "character", label: "人物" },
    { kind: "location", label: "场景" },
    { kind: "prop", label: "道具" },
  ],
  roles: [
    { role: "front", label: "正面" },
    { role: "three_quarter", label: "3/4 侧" },
    { role: "side", label: "侧面" },
    { role: "back", label: "背面" },
    { role: "turnaround", label: "三视图" },
    { role: "concept", label: "设定图" },
    { role: "expression", label: "表情" },
    { role: "outfit", label: "造型" },
    { role: "detail", label: "细节" },
    { role: "scene", label: "场景参考" },
    { role: "wide", label: "全景" },
    { role: "mood", label: "氛围" },
  ],
  roles_by_kind: {
    character: ["front", "three_quarter", "side", "back", "turnaround", "concept", "expression", "outfit", "detail", "scene"],
    location: ["wide", "concept", "mood", "detail"],
    prop: ["front", "side", "turnaround", "concept", "detail"],
  },
  //: 设定卡的分组(后端 catalog.SECTIONS_BY_KIND):组由角度推出来。
  sections_by_kind: {
    character: [
      { section: "views", label: "多角度", roles: ["front", "three_quarter", "side", "back", "turnaround", "concept"] },
      { section: "expressions", label: "表情", roles: ["expression"] },
      { section: "outfits", label: "造型", roles: ["outfit"] },
      { section: "details", label: "细节", roles: ["detail"] },
      { section: "scenes", label: "场景参考", roles: ["scene"] },
    ],
    location: [
      { section: "views", label: "多角度", roles: ["wide", "concept"] },
      { section: "moods", label: "氛围", roles: ["mood"] },
      { section: "details", label: "细节", roles: ["detail"] },
    ],
    prop: [
      { section: "views", label: "多角度", roles: ["front", "side", "turnaround", "concept"] },
      { section: "details", label: "细节", roles: ["detail"] },
    ],
  },
  view_slots: { character: ["front", "three_quarter", "side", "back"], location: ["wide"], prop: ["front", "side"] },
  focus_roles: { character: ["outfit", "expression"], location: ["mood"], prop: [] },
  consent_kinds: [
    { kind: "self", label: "这是我本人", help: "肖像是你自己的" },
    { kind: "authorized", label: "已取得本人同意", help: "取得了本人单独同意" },
    { kind: "fictional", label: "虚构人物", help: "不是任何真实存在的人" },
  ],
  attach_priority: { character: ["turnaround", "front", "full_body"], location: ["wide", "concept"], prop: ["turnaround", "front"] },
  attributes: { character: ["voice_id"], location: [], prop: [] },
  default_role: { character: "front", location: "concept", prop: "front", pose: "front", costume: "front" },
  attribute_choices: {},
};

function summary(over: Partial<EntitySummary> = {}): EntitySummary {
  return {
    id: "e1",
    kind: "character",
    parent_id: null,
    parent_name: "",
    name: "张三",
    cover_asset_id: "a-front",
    tags: ["主角"],
    reference_count: 2,
    variant_count: 1,
    updated_at: "2026-09-27T10:00:00",
    ...over,
  };
}

//: 一张参考图:文件名默认是「角度.png」(正面.png、侧面.png),组由角度推出来(和后端 section_of 同一条)。
const SECTION_OF: Record<string, string> = { expression: "expressions", outfit: "outfits", detail: "details", scene: "scenes", mood: "moods" };
function ref(assetId: string, role: string, over: Partial<Entity["references"][number]> = {}): Entity["references"][number] {
  const names: Record<string, string> = { front: "正面", side: "侧面", wide: "全景", concept: "设定图" };
  return {
    asset_id: assetId,
    role,
    label: "",
    section: SECTION_OF[role] ?? "views",
    position: 0,
    asset_kind: "image",
    asset_name: `${names[role] ?? assetId}.png`,
    ...over,
  };
}

function entity(over: Partial<Entity> = {}): Entity {
  return {
    id: "e1",
    workspace_id: "ws",
    kind: "character",
    parent_id: null,
    parent_name: "",
    name: "张三",
    description: "主角",
    prompt: "黑色短发",
    cover_asset_id: null,
    display_cover_asset_id: "a-front",
    attributes: { real_person: false },
    tags: ["主角"],
    keywords: [],
    palette: [],
    lost_references: [],
    references: [ref("a-front", "front"), ref("a-side", "side")],
    variants: [],
    usable_for_digital_human: true,
    created_at: "2026-09-27T10:00:00",
    updated_at: "2026-09-27T10:00:00",
    ...over,
  };
}

function mount(ui: React.ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const WORKSPACE = { id: "ws", name: "W", role: "editor" } as never;
//: 素材库一页页给,种类在服务端筛(参考图只要图片和视频)。
const servedAssets = (rows: { id: string; kind: string; name: string }[]) => async (query: { kind?: string[] }) => {
  const items = rows
    .filter((one) => !query.kind || query.kind.includes(one.kind))
    .map((one) => ({ ...one, original_filename: one.name, source: "imported", derived: false, ai_generated: false, media_info: { width: 1024, height: 1024 } }));
  return { items, next_cursor: null, total: items.length };
};

beforeEach(() => {
  for (const one of Object.values(api)) one.mockReset();
  api.getEntityCatalog.mockResolvedValue(CATALOG);
  api.listReferenceConnections.mockResolvedValue([]);
  api.listAssetPage.mockImplementation(servedAssets([]));
  api.fetchWorkflowFieldOptions.mockImplementation(async (source: string, _ws: string, parent?: string) => {
    if (source === "speech_engines") return [{ value: "builtin:clone", label: "本地克隆" }, { value: "builtin:edge", label: "Edge" }];
    void parent;
    if (source === "reference_image_models") return [{ value: "p1:image:edit", label: "连接 · 能改图 · 默认" }];
    if (source === "speech_video_models") return [{ value: "p1:video:wan2.2-s2v", label: "百炼 · 说话照片", model: "wan2.2-s2v", profile_name: "百炼", is_default: true }];
    return [];
  });
  api.listVoices.mockResolvedValue([{ id: "v1", name: "我的声音" }]);
  api.listTtsVoices.mockImplementation(async (engine: string) =>
    engine === "builtin:edge" ? [voiceOption("zh-CN-XiaoxiaoNeural", "晓晓")] : []);
  api.listScenes.mockResolvedValue([]);
  api.listSceneModels.mockResolvedValue([]);
  api.getEntityUsage.mockResolvedValue({ boards: [], generations: [], workflows: [] });
  window.location.hash = "#/entities";
  //: 页签记在 localStorage 里(usePersistentTab),上一条测试点过「场景」的话这一条会从场景开始。
  window.localStorage.clear();
  Element.prototype.scrollIntoView ??= () => {};
});
afterEach(cleanup);

describe("资产页", () => {
  it("没接参考库时仍能进参考库,空态指向插件页", async () => {
    api.listEntities.mockResolvedValue([summary()]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    await screen.findByText("张三");
    fireEvent.click(await screen.findByRole("radio", { name: "referenceLibraryTab" }));
    await waitFor(() => expect(api.listReferenceConnections).toHaveBeenCalled());
    expect(await screen.findByText("referenceLibraryNoConnection")).toBeTruthy();
    expect(screen.getByRole("link", { name: "referenceLibraryGoPlugins" }).getAttribute("href")).toBe("#/plugins");
  });

  //: UI 走查:开关曾是 32px,挂在页签行右端,正下方右对齐着 40px 的「选择」。它换的是整页,放页头、和页头按钮同高。
  it("「资产库 / 参考库」开关在页头、不在筛选条里;切到参考库它还在原位", async () => {
    api.listEntities.mockResolvedValue([summary()]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    await screen.findByText("张三");
    const inHeader = () => screen.getByRole("radio", { name: "referenceLibraryTab" }).closest("[data-slot=page-heading]");
    expect(inHeader(), "开关在页头里").not.toBeNull();
    expect(screen.getByRole("radio", { name: "referenceLibraryTab" }).closest(".workspace-sticky")).toBeNull();
    fireEvent.click(screen.getByRole("radio", { name: "referenceLibraryTab" }));
    expect(await screen.findByText("referenceLibraryNoConnection")).toBeTruthy();
    expect(screen.getAllByRole("radio", { name: "referenceLibraryTab" })).toHaveLength(1);
    expect(inHeader()).not.toBeNull();
  });

  it("接着参考库时切换器照常可用", async () => {
    api.listEntities.mockResolvedValue([summary()]);
    api.listReferenceConnections.mockResolvedValue([{ id: "c1", name: "PoseAtlas" }]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    expect(await screen.findByRole("radio", { name: "referenceLibraryTab" })).toBeTruthy();
  });

  it("上次停在参考库、这次插件已经关掉:保留入口并说明去插件页", async () => {
    window.localStorage.setItem("mosael:tab:entities-mode", "references");
    api.listEntities.mockResolvedValue([summary()]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    expect(await screen.findByText("referenceLibraryNoConnection")).toBeTruthy();
    expect(window.localStorage.getItem("mosael:tab:entities-mode")).toBe("references");
  });

  it("按人物 / 场景 / 道具分页签,卡片是封面 + 名字 + 张数", async () => {
    api.listEntities.mockResolvedValue([
      summary(),
      summary({ id: "e2", kind: "location", name: "老街", cover_asset_id: null, tags: [], variant_count: 0 }),
    ]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    const card = await screen.findByText("张三");
    const tile = card.closest("[data-entity-card]") as HTMLElement;
    expect(tile.querySelector("img")?.getAttribute("src")).toBe("/thumb/a-front");
    expect(within(tile).getByText(/entityRefCount/)).toBeTruthy();
    expect(screen.queryByText("老街")).toBeNull();

    const tabs = screen.getByRole("tablist", { name: "entitiesKinds" });
    fireEvent.click(within(tabs).getByRole("tab", { name: /场景/ }));
    expect(await screen.findByText("老街")).toBeTruthy();
    expect(screen.queryByText("张三")).toBeNull();
  });

  //: 体检 UM-34:点开资产后地址此前仍是 `#/entities`,刷新回到列表、地址也没法分享。
  it("开着哪个资产写进地址,回到列表时拿掉", async () => {
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity());
    mount(<WithPageTrail><EntitiesView workspace={WORKSPACE} /></WithPageTrail>);
    fireEvent.click(await screen.findByText("张三"));
    await waitFor(() => expect(window.location.hash).toBe("#/entities?entity=e1"));
    await screen.findByRole("region", { name: "entitySheet" });
    fireEvent.click(screen.getByRole("button", { name: "trail-root" }));
    await waitFor(() => expect(window.location.hash).toBe("#/entities"));
  });

  it("搜索在路上说在加载、搜挂了说出错 —— 都不是「没有匹配的内容」", async () => {
    let answer!: (rows: EntitySummary[]) => void;
    let refuse!: (error: Error) => void;
    api.listEntities.mockImplementation((_ws: string, filters?: { q?: string }) => {
      if (!filters?.q) return Promise.resolve([summary()]);
      return new Promise<EntitySummary[]>((resolve, reject) => {
        answer = resolve;
        refuse = reject;
      });
    });
    mount(<EntitiesView workspace={WORKSPACE} />);
    await screen.findByText("张三");
    fireEvent.change(screen.getByRole("textbox", { name: "entitiesSearch" }), { target: { value: "李" } });
    expect(await screen.findByRole("status")).toBeTruthy();
    expect(screen.queryByText("studioNoMatches")).toBeNull();
    await act(async () => refuse(new Error("搜索服务挂了")));
    expect(await screen.findByText("pageLoadError")).toBeTruthy();
    expect(screen.getByText("搜索服务挂了")).toBeTruthy();
    expect(screen.queryByText("studioNoMatches")).toBeNull();
    //: 真的搜完了、一个都没有,才说没有匹配的。
    fireEvent.click(screen.getByRole("button", { name: "retry" }));
    await act(async () => answer([]));
    expect(await screen.findByText("studioNoMatches")).toBeTruthy();
  });

  it("新建一个就打开它的详情", async () => {
    api.listEntities.mockResolvedValue([]);
    api.createEntity.mockResolvedValue(entity({ id: "new", name: "李四", references: [] }));
    api.getEntity.mockResolvedValue(entity({ id: "new", name: "李四", references: [] }));
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click((await screen.findAllByRole("button", { name: /entitiesNew/ }))[0]);
    const dialog = await screen.findByRole("dialog");
    const input = within(dialog).getByRole("textbox");
    fireEvent.change(input, { target: { value: "李四" } });
    fireEvent.submit(input.closest("form")!);
    await waitFor(() =>
      expect(api.createEntity).toHaveBeenCalledWith({ workspace_id: "ws", kind: "character", name: "李四" }),
    );
    expect(await screen.findByRole("region", { name: "entitySheet" })).toBeTruthy();
  });

  it("空态长在「剩余空间」的中间:容器自己撑满,空态才能居中(和工作台一致)", async () => {
    //: 维护者 2026-10-23:资产页的空态一直贴在搜索条下面,没有像工作台那样落在中间。
    //: 根子是这一格只是 `pt-5` 的普通块 —— 空态的 `m-auto` 没有可分配的余量。
    api.listEntities.mockResolvedValue([]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    const empty = (await screen.findByText("entitiesEmptyTitle")).closest(".empty-state")!;
    const container = empty.parentElement!;
    expect(container.className).toContain("flex-1");
    expect(container.className).toContain("items-center");
  });

  it("这一类一个都没有:「新建」只在空状态里摆一颗,页头不再摆第二颗;切到有东西的那一类,页头那颗回来", async () => {
    api.listEntities.mockResolvedValue([summary({ id: "e2", kind: "location", name: "老街", cover_asset_id: null, tags: [], variant_count: 0 })]);
    mount(<EntitiesView workspace={WORKSPACE} />);
    await screen.findByText("entitiesEmptyTitle");
    const only = screen.getAllByRole("button", { name: /entitiesNew/ });
    expect(only).toHaveLength(1);
    expect(only[0].closest(".empty-state")).not.toBeNull();

    fireEvent.click(within(screen.getByRole("tablist", { name: "entitiesKinds" })).getByRole("tab", { name: /场景/ }));
    await screen.findByText("老街");
    const header = screen.getAllByRole("button", { name: /entitiesNew/ });
    expect(header).toHaveLength(1);
    expect(header[0].closest(".empty-state")).toBeNull();
  });
});

describe("资产页的操作", () => {
  const ROWS = [
    summary({ id: "e1", name: "张三", updated_at: "2026-09-27T10:00:00", variant_count: 1 }),
    summary({ id: "e2", name: "阿澄", updated_at: "2026-09-27T12:00:00", variant_count: 0, tags: ["配角"] }),
  ];

  it("右键一张卡片:重命名", async () => {
    api.listEntities.mockResolvedValue(ROWS);
    api.updateEntity.mockResolvedValue(entity());
    mount(<EntitiesView workspace={WORKSPACE} />);
    const card = (await screen.findByText("张三")).closest("[data-entity-tile]") as HTMLElement;
    fireEvent.contextMenu(card);
    fireEvent.click(await screen.findByRole("menuitem", { name: /rename/ }));
    const dialog = await screen.findByRole("dialog");
    const input = within(dialog).getByRole("textbox");
    fireEvent.change(input, { target: { value: "张三丰" } });
    fireEvent.submit(input.closest("form")!);
    await waitFor(() => expect(api.updateEntity).toHaveBeenCalledWith("e1", { name: "张三丰" }));
  });

  it("选择模式:点卡片是选中不是打开,批量删除连变体一起删", async () => {
    api.listEntities.mockResolvedValue(ROWS);
    api.deleteEntity.mockResolvedValue(undefined);
    mount(<EntitiesView workspace={WORKSPACE} />);
    await screen.findByText("张三");
    fireEvent.click(screen.getByRole("button", { name: /mediaSelectMode/ }));
    fireEvent.click(screen.getByText("张三").closest("button")!);
    fireEvent.click(screen.getByText("阿澄").closest("button")!);
    expect(api.getEntity).not.toHaveBeenCalled();
    expect(screen.getByText("mediaSelectedCount")).toBeTruthy();
    const bar = screen.getByRole("group", { name: "mediaSelectMode" });
    fireEvent.click(within(bar).getByRole("button", { name: /delete/ }));
    const dialog = await screen.findByRole("alertdialog").catch(() => screen.findByRole("dialog"));
    expect(dialog.textContent).toContain("entityDeleteWithVariants");
    fireEvent.click(within(dialog).getByRole("button", { name: "delete" }));
    await waitFor(() => expect(api.deleteEntity).toHaveBeenCalledTimes(2));
    expect(api.deleteEntity).toHaveBeenCalledWith("e1", true);
    expect(api.deleteEntity).toHaveBeenCalledWith("e2", false);
  });

  it("默认最近更新的在前", async () => {
    api.listEntities.mockResolvedValue(ROWS);
    mount(<EntitiesView workspace={WORKSPACE} />);
    await screen.findByText("张三");
    const names = [...document.querySelectorAll("[data-entity-tile] strong")].map((one) => one.textContent);
    expect(names).toEqual(["阿澄", "张三"]);
  });

  //: 只读成员(体检 UM-20 / D62):新建、改名、打标签、建变体、删除都是灰的并说为什么;打开、选择照常。
  it("只读成员:新建是灰的并说为什么;右键里改名、删除和批量删除都是灰的", async () => {
    api.listEntities.mockResolvedValue(ROWS);
    mount(<EntitiesView workspace={{ id: "ws", name: "W", role: "viewer" } as never} />);
    await screen.findByText("张三");
    const create = screen.getAllByRole("button", { name: /entitiesNew/ })[0];
    expect(create).toBeDisabled();
    expect(await readHint(create)).toBe("roleReadOnlyHint");

    fireEvent.contextMenu(screen.getByText("张三").closest("[data-entity-tile]") as HTMLElement);
    expect(await screen.findByRole("menuitem", { name: /^rename/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByRole("menuitem", { name: /^delete/ })).toHaveAttribute("aria-disabled", "true");
    fireEvent.keyDown(screen.getByRole("menu"), { key: "Escape" });

    fireEvent.click(screen.getByRole("button", { name: /mediaSelectMode/ }));
    fireEvent.click(screen.getByText("张三").closest("button")!);
    const bar = screen.getByRole("group", { name: "mediaSelectMode" });
    expect(within(bar).getByRole("button", { name: /delete/ })).toBeDisabled();
    expect(api.deleteEntity).not.toHaveBeenCalled();
  });
});

describe("设定卡", () => {
  async function openDetail(over: Partial<Entity> = {}) {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity(over));
    mount(<EntitiesView workspace={WORKSPACE} />);
    return screen.findByRole("region", { name: "entitySheet" });
  }

  it("每张标着角度,封面有角标", async () => {
    const wall = await openDetail();
    const front = wall.querySelector('[data-reference="a-front"]') as HTMLElement;
    expect(front.querySelector('[data-reference-role="front"]')?.textContent).toBe("正面");
    expect(within(front).getByText("entityCoverBadge")).toBeTruthy();
    expect(wall.querySelector('[data-reference="a-side"] [data-reference-role="side"]')?.textContent).toBe("侧面");
  });

  it("外框包住整张卡:名字在框里,图自己不再画第二圈框;封面描的也是这一圈", async () => {
    const wall = await openDetail();
    const front = wall.querySelector('[data-reference="a-front"]') as HTMLElement;
    const face = front.querySelector("img")?.parentElement as HTMLElement;
    expect(front.classList).toContain("border");
    expect(front.classList).toContain("border-primary");
    expect(front.querySelector("figcaption")).not.toBeNull();
    expect(face.className).not.toMatch(/(^| )(border|rounded)/);
  });

  it("点图上的角度就能换,图下面不再另摆一个下拉", async () => {
    api.updateEntityReference.mockResolvedValue(entity());
    const wall = await openDetail();
    const side = wall.querySelector('[data-reference="a-side"]') as HTMLElement;
    expect(within(side).queryByRole("combobox")).toBeNull();
    expect(side.querySelector("figcaption")?.textContent).toBe("侧面.png");
    fireEvent.click(within(side).getByRole("button", { name: "entityRole: 侧面.png" }));
    fireEvent.click(await screen.findByRole("menuitemradio", { name: "三视图" }));
    await waitFor(() => expect(api.updateEntityReference).toHaveBeenCalledWith("e1", "a-side", { role: "turnaround" }));
  });

  it("场景的角度是机位:角度菜单里只有全景、设定图这些,没有三视图", async () => {
    const wall = await openDetail({ kind: "location", references: [ref("a-wide", "wide"), ref("a-concept", "concept")] });
    const concept = wall.querySelector('[data-reference="a-concept"]') as HTMLElement;
    fireEvent.click(within(concept).getByRole("button", { name: "entityRole: 设定图.png" }));
    expect(await screen.findByRole("menuitemradio", { name: "全景" })).toBeTruthy();
    expect(screen.queryByRole("menuitemradio", { name: "三视图" })).toBeNull();
  });

  it("AI 补画按种类给:场景只有补全多角度(画机位),没有生成表情", async () => {
    await openDetail({ kind: "location" });
    fireEvent.click(screen.getByRole("button", { name: "entityDraw" }));
    //: 每一项下面那句说明是这一项的描述,不拼进名字。
    expect(await screen.findByRole("menuitem", { name: "entityDrawAngles" })).toHaveAccessibleDescription("entityDrawAnglesHint_location");
    expect(screen.queryByRole("menuitem", { name: /entityDrawExpressions/ })).toBeNull();
  });

  it("人物:挑「生成表情」、写几种,开始画就发一个请求,按钮跟着任务忙", async () => {
    api.drawEntity.mockResolvedValue({ id: "job-1", status: "queued" });
    api.api.mockResolvedValue({ id: "job-1", status: "running" });
    await openDetail();
    fireEvent.click(screen.getByRole("button", { name: "entityDraw" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "entityDrawExpressions" }));
    const dialog = await waitFor(() => document.querySelector('[data-draw-dialog="expressions"]') as HTMLElement);
    fireEvent.change(within(dialog).getByRole("textbox", { name: "entityDrawExpressionList" }), { target: { value: "开心, 哭" } });
    fireEvent.click(screen.getByRole("button", { name: "entityDrawStart" }));
    await waitFor(() =>
      expect(api.drawEntity).toHaveBeenCalledWith("e1", { ability: "expressions", model: "", scope: "missing", expressions: "开心, 哭", text: "" }),
    );
    expect(await screen.findByRole("button", { name: "entityDrawRunning" })).toBeTruthy();
  });

  it("人物能「让它说话」:写一段话开始就发一个请求;场景、道具没有这个按钮;服务端说不通的原因写在弹窗里", async () => {
    api.drawEntity.mockRejectedValueOnce(new Error("「小美」是真人,还没有声明"));
    api.api.mockResolvedValue({ id: "job-2", status: "running" });
    await openDetail();
    fireEvent.click(screen.getByRole("button", { name: "entitySpeak" }));
    const dialog = await waitFor(() => document.querySelector("[data-speak-dialog]") as HTMLElement);
    fireEvent.change(within(dialog).getByRole("textbox", { name: "entitySpeakText" }), { target: { value: "大家好" } });
    expect(within(dialog).getByRole("combobox", { name: "entitySpeakModel" }).textContent).toContain("百炼 · 说话照片");
    fireEvent.click(screen.getByRole("button", { name: "entitySpeakStart" }));
    await waitFor(() =>
      expect(api.drawEntity).toHaveBeenCalledWith("e1", { ability: "speak", text: "大家好", model: "p1:video:wan2.2-s2v", scope: "missing", expressions: "" }),
    );
    expect((await screen.findByRole("alert")).textContent).toContain("还没有声明");
    cleanup();
    await openDetail({ kind: "location" });
    expect(screen.queryByRole("button", { name: "entitySpeak" })).toBeNull();
  });

  it("点一张放大看,灯箱里翻的是整张设定卡;点角度不放大", async () => {
    lightbox.openImagePreview.mockClear();
    const wall = await openDetail();
    const side = wall.querySelector('[data-reference="a-side"]') as HTMLElement;
    fireEvent.click(within(side).getByRole("button", { name: "entityRole: 侧面.png" }));
    expect(lightbox.openImagePreview).not.toHaveBeenCalled();
    fireEvent.click(within(side).getByRole("button", { name: /侧面\.png · / }));
    const opened = lightbox.openImagePreview.mock.calls[0][0];
    expect(opened.src).toBe("/preview/a-side");
    expect(opened.gallery.map((one: { src: string }) => one.src)).toContain("/preview/a-front");
  });

  it("点封面放大看:翻的是这个资产的全部参考图(按挂的先后),从封面那张开始", async () => {
    lightbox.openImagePreview.mockClear();
    await openDetail({ display_cover_asset_id: "a-side" });
    const hero = document.querySelector("[data-entity-hero]") as HTMLElement;
    fireEvent.click(within(hero).getByRole("button", { name: "imagePreviewTitle" }));
    expect(lightbox.openImagePreview).toHaveBeenCalledWith({
      src: "/preview/a-side",
      title: "侧面.png",
      video: false,
      assetId: "a-side",
      gallery: [
        { src: "/preview/a-front", title: "正面.png", video: false, assetId: "a-front" },
        { src: "/preview/a-side", title: "侧面.png", video: false, assetId: "a-side" },
      ],
    });
  });

  it("封面不在这个资产上(变体沿用母本的封面):只看这一张,不塞进别人的画廊(那样会从第一张而不是封面开始)", async () => {
    lightbox.openImagePreview.mockClear();
    await openDetail({ display_cover_asset_id: "parent-cover" });
    const hero = document.querySelector("[data-entity-hero]") as HTMLElement;
    fireEvent.click(within(hero).getByRole("button", { name: "imagePreviewTitle" }));
    expect(lightbox.openImagePreview).toHaveBeenCalledWith({ src: "/preview/parent-cover", title: "张三", assetId: "parent-cover" });
  });

  it("设封面、往后挪、移出 —— 各发各的请求;多角度里占着格子的不能前后挪,组里的只在组里挪", async () => {
    //: 每个请求回来的都是同一张卡(四张图),这样一步做完、下一步面对的还是那四张。
    const references = [ref("a-front", "front"), ref("a-smile", "expression", { label: "微笑" }), ref("a-side", "side"), ref("a-angry", "expression", { label: "生气" })];
    api.updateEntity.mockResolvedValue(entity({ references, cover_asset_id: "a-side", display_cover_asset_id: "a-side" }));
    api.reorderEntityReferences.mockResolvedValue(entity({ references }));
    api.removeEntityReference.mockResolvedValue(entity({ references }));
    const wall = await openDetail({ references });

    fireEvent.click(within(wall).getByRole("button", { name: "studioActions: 侧面.png" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "entitySetCover" }));
    await waitFor(() => expect(api.updateEntity).toHaveBeenCalledWith("e1", { cover_asset_id: "a-side" }));

    fireEvent.click(within(wall).getByRole("button", { name: "studioActions: 正面.png" }));
    expect(await screen.findByRole("menuitem", { name: "entityRemoveReference" })).toBeTruthy();
    expect(screen.queryByRole("menuitem", { name: "entityMoveLater" })).toBeNull();
    fireEvent.click(within(wall).getByRole("button", { name: "studioActions: 正面.png" }));
    await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());

    //: 「微笑」往后挪,越过的是同组的「生气」(中间隔着的侧面不算),整份先后照此改。
    fireEvent.click(within(wall).getByRole("button", { name: "studioActions: a-smile.png" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "entityMoveLater" }));
    await waitFor(() => expect(api.reorderEntityReferences).toHaveBeenCalledWith("e1", ["a-front", "a-side", "a-angry", "a-smile"]));

    fireEvent.click(within(wall).getByRole("button", { name: "studioActions: 侧面.png" }));
    fireEvent.click(await screen.findByRole("menuitem", { name: "entityRemoveReference" }));
    await waitFor(() => expect(api.removeEntityReference).toHaveBeenCalledWith("e1", "a-side"));
  });

  it("从素材库挑一张挂上;已经挂着的不给再挂", async () => {
    api.listAssetPage.mockImplementation(servedAssets([
      { id: "a-front", kind: "image", name: "正面.png" },
      { id: "a-new", kind: "image", name: "背面.png" },
      { id: "a-song", kind: "audio", name: "歌.mp3" },
    ]));
    api.addEntityReference.mockResolvedValue(entity());
    const wall = await openDetail();
    //: 从「多角度」这一组末尾加:先填空着的格子(3/4 侧),不是落在默认的正面上。
    fireEvent.click(within(within(wall).getByRole("group", { name: "entitySheetMoreViews" })).getByRole("button", { name: "entityFromLibrary" }));
    const dialog = await screen.findByRole("dialog");
    const library = await within(dialog).findByRole("listbox", { name: "entityFromLibrary" });
    //: 已经挂着的那张照样列出来,但标着「已挂上」、选不了;音频不是参考图,不列。
    const attached = within(library).getByRole("option", { name: "正面.png" });
    expect(attached).toHaveAttribute("aria-disabled", "true");
    expect(within(attached).getByText("entityLibraryAttached")).toBeTruthy();
    fireEvent.click(attached);
    expect(attached).toHaveAttribute("aria-selected", "false");
    expect(within(library).queryByRole("option", { name: "歌.mp3" })).toBeNull();
    const add = within(dialog).getByRole("button", { name: "entityLibraryAttach" }) as HTMLButtonElement;
    expect(add.disabled).toBe(true);
    fireEvent.click(within(library).getByRole("option", { name: "背面.png" }));
    expect(within(library).getByRole("option", { name: "背面.png" }).getAttribute("aria-selected")).toBe("true");
    fireEvent.click(within(dialog).getByRole("button", { name: "entityLibraryAdd" }));
    await waitFor(() => expect(api.addEntityReference).toHaveBeenCalledWith("e1", { asset_id: "a-new", role: "three_quarter" }));
  });

  it("把图片文件拖到一组上:先导进素材库,再挂进这一组(多角度先填空着的格子)", async () => {
    api.importAsset.mockResolvedValue({ id: "a-dropped", kind: "image", name: "新.png" });
    api.addEntityReference.mockResolvedValue(entity());
    const wall = await openDetail();
    const target = wall.querySelector("[data-reference-drop]") as HTMLElement;
    const file = new File(["x"], "新.png", { type: "image/png" });
    const text = new File(["x"], "说明.pdf", { type: "application/pdf" });
    await act(async () => {
      fireEvent.drop(target, { dataTransfer: { types: ["Files"], files: [file, text], items: [] } });
    });
    await waitFor(() => expect(api.importAsset).toHaveBeenCalledWith({ workspaceId: "ws", file }));
    expect(api.importAsset).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(api.addEntityReference).toHaveBeenCalledWith("e1", { asset_id: "a-dropped", role: "three_quarter" }));
  });

  it("拖一批文件,中间一个导不进来:后面的照样导入、挂上,最后说清几个没进来;设定卡照实重取", async () => {
    api.importAsset
      .mockRejectedValueOnce(new Error("格式不支持"))
      .mockResolvedValueOnce({ id: "a-second", kind: "image", name: "二.png" });
    api.addEntityReference.mockResolvedValue(entity());
    const wall = await openDetail();
    const fetched = api.getEntity.mock.calls.length;
    const target = wall.querySelector("[data-reference-drop]") as HTMLElement;
    const first = new File(["x"], "一.png", { type: "image/png" });
    const second = new File(["x"], "二.png", { type: "image/png" });
    await act(async () => {
      fireEvent.drop(target, { dataTransfer: { types: ["Files"], files: [first, second], items: [] } });
    });
    await waitFor(() => expect(api.addEntityReference).toHaveBeenCalledWith("e1", { asset_id: "a-second", role: "back" }));
    expect(api.importAsset).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("mediaImportPartial"));
    await waitFor(() => expect(api.getEntity.mock.calls.length).toBeGreaterThan(fetched));
  });

  it("从素材库挂一批,挂到一半失败:前面挂上的照实显示 —— 失败也重取这个资产", async () => {
    api.listAssetPage.mockImplementation(servedAssets([
      { id: "a-new", kind: "image", name: "背面.png" },
      { id: "a-two", kind: "image", name: "侧脸.png" },
    ]));
    api.addEntityReference.mockResolvedValueOnce(entity()).mockRejectedValueOnce(new Error("挂不上"));
    const wall = await openDetail();
    fireEvent.click(within(within(wall).getByRole("group", { name: "entitySheetMoreViews" })).getByRole("button", { name: "entityFromLibrary" }));
    const dialog = await screen.findByRole("dialog");
    const library = await within(dialog).findByRole("listbox", { name: "entityFromLibrary" });
    fireEvent.click(within(library).getByRole("option", { name: "背面.png" }));
    fireEvent.click(within(library).getByRole("option", { name: "侧脸.png" }));
    const fetched = api.getEntity.mock.calls.length;
    fireEvent.click(within(dialog).getByRole("button", { name: "entityLibraryAdd" }));
    await waitFor(() => expect(api.addEntityReference).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith("挂不上"));
    await waitFor(() => expect(api.getEntity.mock.calls.length).toBeGreaterThan(fetched));
  });

  it("按组摆:多角度固定几格(缺的空着写明是哪个角度),表情、造型、细节、场景参考各一组", async () => {
    const wall = await openDetail({ references: [ref("a-front", "front"), ref("a-smile", "expression", { label: "微笑" })] });
    const sections = [...wall.querySelectorAll("[data-sheet-section]")].map((one) => one.getAttribute("data-sheet-section"));
    expect(sections).toEqual(["views", "expressions", "outfits", "details", "scenes"]);
    const views = within(wall).getByRole("region", { name: "多角度" });
    expect(views.querySelector('[data-reference="a-front"]')).not.toBeNull();
    expect([...views.querySelectorAll("[data-sheet-slot]")].map((one) => one.getAttribute("data-sheet-slot"))).toEqual(["three_quarter", "side", "back"]);
    expect(within(views).getByRole("group", { name: "背面" })).toBeTruthy();
    //: 每组一句「这组怎么用」;表情那组的图在表情组里,不在多角度里。
    expect(views.querySelector("[data-section-hint]")?.textContent).toBe("entitySectionHint_views");
    expect(within(wall).getByRole("region", { name: "表情" }).querySelector('[data-reference="a-smile"]')).not.toBeNull();
  });

  it("点空着的「背面」那格从素材库挑:挂上的就是背面", async () => {
    api.listAssetPage.mockImplementation(servedAssets([{ id: "a-new", kind: "image", name: "背影.png" }]));
    api.addEntityReference.mockResolvedValue(entity());
    const wall = await openDetail();
    fireEvent.click(within(within(wall).getByRole("group", { name: "背面" })).getByRole("button", { name: "entityFromLibrary" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(await within(dialog).findByRole("option", { name: "背影.png" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "entityLibraryAdd" }));
    await waitFor(() => expect(api.addEntityReference).toHaveBeenCalledWith("e1", { asset_id: "a-new", role: "back" }));
  });

  it("表情组里加的图落成表情;图下面是它的名字,改了离开时存", async () => {
    api.listAssetPage.mockImplementation(servedAssets([{ id: "a-cry", kind: "image", name: "哭.png" }]));
    api.addEntityReference.mockResolvedValue(entity());
    api.updateEntityReference.mockResolvedValue(entity());
    const wall = await openDetail({ references: [ref("a-front", "front"), ref("a-smile", "expression", { label: "微笑" })] });
    const expressions = within(wall).getByRole("region", { name: "表情" });
    const name = within(expressions).getByRole("textbox", { name: "entityRefLabel: a-smile.png" }) as HTMLInputElement;
    expect(name.value).toBe("微笑");
    fireEvent.change(name, { target: { value: " 大笑 " } });
    fireEvent.blur(name);
    await waitFor(() => expect(api.updateEntityReference).toHaveBeenCalledWith("e1", "a-smile", { label: "大笑" }));
    //: 多角度的图下面是文件名,不是名字框。
    expect(within(within(wall).getByRole("region", { name: "多角度" })).queryByRole("textbox")).toBeNull();

    fireEvent.click(within(within(expressions).getByRole("group", { name: "entitySheetAdd" })).getByRole("button", { name: "entityFromLibrary" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(await within(dialog).findByRole("option", { name: "哭.png" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "entityLibraryAdd" }));
    await waitFor(() => expect(api.addEntityReference).toHaveBeenCalledWith("e1", { asset_id: "a-cry", role: "expression" }));
  });

  it("关键词:一次贴一串(顿号、逗号分开),重复的只留一个;每个能去掉", async () => {
    api.updateEntity.mockResolvedValue(entity());
    await openDetail({ keywords: ["银发"] });
    const traits = screen.getByRole("complementary", { name: "entityTraits" });
    const input = within(traits).getByRole("textbox", { name: "entityKeywordAdd" });
    fireEvent.change(input, { target: { value: "机械义肢、冷静,银发" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(api.updateEntity).toHaveBeenCalledWith("e1", { keywords: ["银发", "机械义肢", "冷静"] }));
    fireEvent.click(within(traits).getByRole("button", { name: "entityKeywordRemove" }));
    await waitFor(() => expect(api.updateEntity).toHaveBeenLastCalledWith("e1", { keywords: [] }));
  });

  it("配色:加一格、改名字、贴色值;写错的色值不存", async () => {
    api.updateEntity.mockResolvedValue(entity());
    await openDetail({ palette: [{ hex: "#d9dde3", name: "银白" }] });
    const traits = screen.getByRole("complementary", { name: "entityTraits" });
    expect(traits.querySelector('[data-palette-color="#d9dde3"]')).not.toBeNull();

    const hex = within(traits).getByRole("textbox", { name: "entityPaletteHex 1" });
    fireEvent.change(hex, { target: { value: "not-a-color" } });
    fireEvent.blur(hex);
    expect(api.updateEntity).not.toHaveBeenCalled();
    fireEvent.change(within(traits).getByRole("textbox", { name: "entityPaletteHex 1" }), { target: { value: "2F4B8F" } });
    fireEvent.blur(within(traits).getByRole("textbox", { name: "entityPaletteHex 1" }));
    await waitFor(() => expect(api.updateEntity).toHaveBeenCalledWith("e1", { palette: [{ hex: "#2f4b8f", name: "银白" }] }));

    const name = within(traits).getByRole("textbox", { name: "entityPaletteName 1" });
    fireEvent.change(name, { target: { value: "发色" } });
    fireEvent.blur(name);
    await waitFor(() => expect(api.updateEntity).toHaveBeenLastCalledWith("e1", { palette: [{ hex: "#d9dde3", name: "发色" }] }));

    fireEvent.click(within(traits).getByRole("button", { name: "entityPaletteAdd" }));
    await waitFor(() =>
      expect(api.updateEntity).toHaveBeenLastCalledWith("e1", { palette: [{ hex: "#d9dde3", name: "银白" }, { hex: "#9aa0a6", name: "" }] }),
    );
  });

  it("「用它生成」:跳到 AI Studio 创作,带着这个资产", async () => {
    const opened = vi.fn();
    window.addEventListener("mosael:creation-entity", opened as EventListener);
    await openDetail();
    fireEvent.click(within(document.querySelector("[data-entity-hero]") as HTMLElement).getByRole("button", { name: /entityUseToGenerate/ }));
    expect(window.location.hash).toBe("#/ai?tab=create");
    expect((opened.mock.calls[0][0] as CustomEvent).detail).toBe("e1");
    window.removeEventListener("mosael:creation-entity", opened as EventListener);
  });

  it("素材删了之后说得出少了哪一张,看过能清掉", async () => {
    api.dismissLostReferences.mockResolvedValue(entity());
    await openDetail({ lost_references: [{ name: "正脸.png", role: "front", at: "2026-09-27T10:00:00+00:00" }] });
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("entityLostReferences");
    fireEvent.click(within(alert).getByRole("button", { name: "entityDismiss" }));
    await waitFor(() => expect(api.dismissLostReferences).toHaveBeenCalledWith("e1"));
  });
});

describe("真人 / 虚构与授权声明", () => {
  it("每个选项写着它是什么意思;选中发的是种类,不替服务端记是谁", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity({ attributes: { real_person: true }, usable_for_digital_human: false }));
    api.updateEntity.mockResolvedValue(entity());
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click(await screen.findByRole("tab", { name: "entitySettings" }));
    const consent = await screen.findByRole("radiogroup", { name: "entityConsentTitle" });
    expect(consent.textContent).toContain("肖像是你自己的");
    expect(consent.textContent).toContain("取得了本人单独同意");
    expect(consent.textContent).not.toContain("虚构人物");
    expect(screen.getByText("entityDigitalHumanBlocked")).toBeTruthy();
    fireEvent.click(within(consent).getByRole("radio", { name: /这是我本人/ }));
    await waitFor(() =>
      expect(api.updateEntity).toHaveBeenCalledWith("e1", { attributes: { real_person: true, consent: { kind: "self" } } }),
    );
  });
});

describe("音色", () => {
  it("先挑引擎再挑嗓子,存的是引擎 + 嗓子;速览里写着嗓子的名字", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    //: 服务端的样子:第一次读到的带着音色库里那把嗓子,清掉之后再读就没有了。
    api.getEntity
      .mockResolvedValueOnce(entity({ attributes: { real_person: false, voice: { engine: "builtin:clone", cloned_voice: "v1" } } }))
      .mockResolvedValue(entity({ attributes: { real_person: false } }));
    api.updateEntity.mockResolvedValue(entity({ attributes: { real_person: false } }));
    mount(<EntitiesView workspace={WORKSPACE} />);
    const facts = await screen.findByText(/entityVoice · 我的声音/);
    expect(facts).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "entitySettings" }));
    const engine = await screen.findByRole("combobox", { name: "entityVoiceEngine" });
    fireEvent.keyDown(engine, { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "Edge" }));
    //: 换了引擎,原来那把嗓子(音色库里的)清掉。
    await waitFor(() => expect(api.updateEntity).toHaveBeenCalledWith("e1", { attributes: { real_person: false } }));
    //: 存回来(再读一遍)的是「没有音色」,引擎那一格不能被拨回默认。
    await waitFor(() => expect(api.getEntity.mock.calls.length).toBeGreaterThan(1));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.getByRole("combobox", { name: "entityVoiceEngine" }).textContent).toContain("Edge");
    const voice = screen.getByRole("combobox", { name: "entityVoice" });
    fireEvent.keyDown(voice, { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "晓晓" }));
    await waitFor(() =>
      expect(api.updateEntity).toHaveBeenLastCalledWith("e1", {
        attributes: { real_person: false, voice: { engine: "builtin:edge", voice: "zh-CN-XiaoxiaoNeural" } },
      }),
    );
  });
});

describe("变体页签", () => {
  it("和列表同一套:右键没有「新建变体」,能多选、批量删", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity({
      variants: [
        summary({ id: "v1", name: "冬装", parent_id: "e1", parent_name: "张三", variant_count: 0 }),
        summary({ id: "v2", name: "少年", parent_id: "e1", parent_name: "张三", variant_count: 0 }),
      ],
    }));
    api.deleteEntity.mockResolvedValue(undefined);
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click(await screen.findByRole("tab", { name: /entityVariants/ }));
    const tile = (await screen.findByText("冬装")).closest("[data-entity-tile]") as HTMLElement;
    fireEvent.contextMenu(tile);
    expect(await screen.findByRole("menuitem", { name: /rename/ })).toBeTruthy();
    expect(screen.queryByRole("menuitem", { name: /entityVariantNew/ })).toBeNull();
    fireEvent.keyDown(document.activeElement ?? document.body, { key: "Escape" });

    const section = screen.getByRole("region", { name: "entityVariants" });
    fireEvent.click(within(section).getByRole("button", { name: /mediaSelectMode/ }));
    fireEvent.click(within(section).getByText("冬装").closest("button")!);
    fireEvent.click(within(section).getByText("少年").closest("button")!);
    expect(api.getEntity).not.toHaveBeenCalledWith("v1");
    const bar = within(section).getByRole("group", { name: "mediaSelectMode" });
    fireEvent.click(within(bar).getByRole("button", { name: /delete/ }));
    const dialog = await screen.findByRole("alertdialog").catch(() => screen.findByRole("dialog"));
    fireEvent.click(within(dialog).getByRole("button", { name: "delete" }));
    await waitFor(() => expect(api.deleteEntity).toHaveBeenCalledTimes(2));
    expect(api.deleteEntity).toHaveBeenCalledWith("v1", false);
  });
});

describe("音色试听", () => {
  it("没挑嗓子时不能试听;挑了就念「你好,我是…」,克隆的放参考录音", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity({ attributes: { real_person: false, voice: { engine: "builtin:clone", cloned_voice: "v1" } } }));
    const audio = new Blob(["x"], { type: "audio/wav" });
    api.fetchVoicePreview.mockResolvedValue(audio);
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click(await screen.findByRole("tab", { name: "entitySettings" }));
    const preview = await screen.findByRole("button", { name: "voicePreview" });
    fireEvent.click(preview);
    await waitFor(() =>
      expect(api.fetchVoicePreview).toHaveBeenCalledWith({
        workspace_id: "ws", voice: { engine: "builtin:clone", cloned_voice: "v1" }, text: "entityVoicePreviewText",
      }),
    );
    await waitFor(() => expect(playback.playBlob).toHaveBeenCalledWith(audio));
  });

  it("没挑嗓子时按钮是灰的", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity({ attributes: { real_person: false } }));
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click(await screen.findByRole("tab", { name: "entitySettings" }));
    expect(((await screen.findByRole("button", { name: "voicePreview" })) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("在哪里用过", () => {
  it("画板、生成记录、工作流各一行", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity());
    api.getEntityUsage.mockResolvedValue({
      boards: [{ id: "b1", name: "分镜板", how: "cell" }],
      generations: [{ id: "g1", session_id: null, kind: "image", model: "seedream", prompt: "街口", result_asset_id: null, created_at: "2026-09-27T10:00:00" }],
      workflows: [{ id: "w1", name: "出图流程" }],
    });
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click(await screen.findByRole("tab", { name: "entityUsage" }));
    const usage = await screen.findByRole("region", { name: "entityUsage" });
    await within(usage).findByText("分镜板");
    expect(within(usage).getByText("entityUsageCell")).toBeTruthy();
    expect(within(usage).getByText("街口")).toBeTruthy();
    expect(within(usage).getByText("出图流程")).toBeTruthy();
  });

  //: D65:生成记录的模型写和别处一样的两层名字,不写原始模型编号
  it("生成记录写模型的两层名字:主名在行上、副名在悬停里;不在选项里的问后端它叫什么,不露编号", async () => {
    window.location.hash = "#/entities?entity=e1";
    api.listEntities.mockResolvedValue([summary()]);
    api.getEntity.mockResolvedValue(entity());
    api.listGenerationOptions.mockImplementation(async () => [
      { id: "p9:image:krea2-text-2-image.json#app", provider_profile_id: "p9", provider: "plugin:dev.mosael.comfyui", kind: "image",
        model: "krea2-text-2-image.json#app", model_label: "快速用krea2生图", profile_name: "ComfyUI · http://192.168.3.15:8188",
        group: { id: "krea2-text-2-image.json", label: "krea2-text-2-image", entry: "form" }, is_default: false },
    ] as never);
    api.getMissingModel.mockResolvedValue({ provider_profile_id: "gone", model: "girl.json#app", model_label: "girl 的表单",
      profile_name: "", group: null, reason: "连接已经删了", upgrade: false, plugin_instance_id: null } as never);
    api.getEntityUsage.mockResolvedValue({
      boards: [],
      generations: [
        { id: "g1", session_id: null, kind: "image", provider_profile_id: "p9", model: "krea2-text-2-image.json#app", prompt: "街口",
          result_asset_id: null, created_at: "2026-09-27T10:00:00" },
        { id: "g2", session_id: null, kind: "image", provider_profile_id: "gone", model: "girl.json#app", prompt: "",
          result_asset_id: null, created_at: "2026-09-28T10:00:00" },
      ],
      workflows: [],
    });
    mount(<EntitiesView workspace={WORKSPACE} />);
    fireEvent.click(await screen.findByRole("tab", { name: "entityUsage" }));
    const usage = await screen.findByRole("region", { name: "entityUsage" });
    await waitFor(() => expect(usage.textContent).toContain("快速用krea2生图 · 2026-09-27"));
    await waitFor(() => expect(usage.textContent).toContain("girl 的表单 · 2026-09-28"));
    expect(usage.textContent, "没写提示词的那条,标题也是名字").not.toContain("girl.json");
    expect(usage.textContent).not.toContain("#app");
    expect(usage.textContent).not.toContain("plugin:");
  });
});

describe("素材这一侧", () => {
  it("素材详情里列出它属于哪些资产", async () => {
    api.listAssetEntities.mockResolvedValue([
      { id: "e1", kind: "character", name: "张三", parent_id: null, parent_name: "", role: "front" },
      { id: "e2", kind: "character", name: "冬装", parent_id: "e1", parent_name: "张三", role: "side" },
    ]);
    mount(<AssetEntitiesList asset={{ id: "a1", workspace_id: "ws" }} />);
    await screen.findByText("张三 · 冬装");
    expect(screen.getByText("正面")).toBeTruthy();
    fireEvent.click(screen.getByText("张三"));
    expect(window.location.hash).toBe("#/entities?entity=e1");
  });

  it("右键「设为某个资产的参考图…」:挑资产、挑角度、顺手设封面", async () => {
    api.listEntities.mockResolvedValue([summary(), summary({ id: "e2", kind: "location", name: "老街" })]);
    api.addEntityReference.mockResolvedValue(entity());
    const asset = { id: "a9", workspace_id: "ws", kind: "image", name: "侧脸.png" } as never;
    mount(<SetAsReferenceDialog asset={asset} onClose={() => {}} />);
    await waitFor(() => expect(api.listEntities).toHaveBeenCalled());
    const picker = await screen.findByRole("combobox", { name: "entityPickTitle" });
    await waitFor(() => expect(picker.hasAttribute("disabled")).toBe(false));
    fireEvent.keyDown(picker, { key: "Enter" });
    fireEvent.click(await screen.findByRole("option", { name: "人物 · 张三" }));
    fireEvent.click(screen.getByRole("checkbox"));
    fireEvent.click(screen.getByRole("button", { name: "confirm" }));
    await waitFor(() =>
      expect(api.addEntityReference).toHaveBeenCalledWith("e1", { asset_id: "a9", role: "front", cover: true }),
    );
  });
});

describe("AI 工作台的 @ 资产", () => {
  it("底栏的 @ 按钮挑资产,交出去的是资产;挑中的变成输入卡顶上的小条,能去掉", async () => {
    const { EntityMentionButton, entityMentionChips } = await import("./EntityMention");
    api.listEntities.mockResolvedValue([summary(), summary({ id: "e2", name: "老街", kind: "location" })]);
    const onChange = vi.fn();
    mount(<EntityMentionButton workspaceId="ws" value={[]} onChange={onChange} />);
    const trigger = screen.getByRole("button", { name: "entityMention" });
    fireEvent.click(trigger);
    fireEvent.click(await screen.findByText("老街"));
    expect(onChange).toHaveBeenCalledWith([expect.objectContaining({ id: "e2" })]);
    //: 挑中就收起;FocusScope 在卸载后的下一拍才把焦点还给按钮 —— 等它还完,别让那一拍落到环境拆掉之后。
    await waitFor(() => expect(document.activeElement).toBe(trigger));

    const removed = vi.fn();
    const [chip] = entityMentionChips([summary()], removed);
    expect(chip.label).toBe("@张三");
    chip.onRemove();
    expect(removed).toHaveBeenCalledWith([]);
  });

  it("挂不全参考图时说清楚挂了几张、为什么;全挂上的不说", async () => {
    const { receiptLines } = await import("./entityMeta");
    const lines = receiptLines(
      [
        { id: "e1", name: "张三", kind: "character", attached: ["a", "b"], dropped: ["c"], notes: ["limit"] },
        { id: "e2", name: "老街", kind: "location", attached: ["d"], dropped: [], notes: [] },
      ],
      (key) => key,
    );
    expect(lines).toEqual(["entityReceiptLine —— entityNote_limit"]);
  });
});
