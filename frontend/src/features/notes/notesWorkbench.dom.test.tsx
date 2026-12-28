/** @vitest-environment jsdom */
/**
 * 笔记页这一轮修的几件事:
 * - 换篇时光标放回开头 —— 此前按旧位置映射到新文档末尾,新笔记以列表结尾时「无序列表」一打开就亮着;
 * - 记住每个工作区最后打开的那篇 —— 此前切到别的页再回来就是一片空;
 * - 拖进来的 .md 直接成笔记,一次可以好几个,不认识的文件不碰。
 */
import React from "react";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { emptyNote, type Note } from "@/api/domains/notes";
import { readHint } from "@/test/hint";

vi.mock("@/app/preferences", () => ({ usePreferences: () => ({ locale: "zh-CN" }), useI18n: () => (key: string) => key }));
const api = vi.hoisted(() => ({
  listNotes: vi.fn(async () => [] as Note[]),
  listNoteTopics: vi.fn(async () => [] as string[]),
  //: 一篇完整的笔记(正文、来源都在):此前只给 `{ id }`,打开它时编辑器读 `markdown`、合并读 `sources` 都是 undefined ——
  //: 按文件顺序跑时前面「切走再回来」换上的完整笔记没撤掉,碰巧盖住了;打乱顺序就是两条未捕获的异常。
  getNote: vi.fn(async (_ws: string, id: string) => ({
    id, workspace_id: "ws", title: "", markdown: "", project_id: null, tags: [], topics: [], sources: [], favorite: false,
    trashed: false, revision: 1, save_seq: 1, created_at: "2026-09-24", updated_at: "2026-09-24",
  } as Note)),
  createNote: vi.fn(async (_ws: string, body: Partial<Note>) => ({ id: `new-${body.title}` } as Note)),
}));
vi.mock("@/api/domains/notes", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/domains/notes")>()),
  listNotes: api.listNotes,
  listNoteTopics: api.listNoteTopics,
  getNote: api.getNote,
  createNote: api.createNote,
}));

// 工具栏吸顶用它判断是否滚过了哨兵;jsdom 没有。
vi.stubGlobal("IntersectionObserver", class { observe() {} disconnect() {} });

const { NoteEditor } = await import("./NoteEditor");
const { NotesView } = await import("./NotesView");

//: `resetAllMocks` 而不是 `clearAllMocks`:用例里换上的实现(mockImplementation / mockResolvedValue)也撤回到上面那一份,不带进下一条。
afterEach(() => { cleanup(); localStorage.clear(); window.location.hash = ""; vi.resetAllMocks(); });

const note = (id: string, title: string): Note => ({ ...emptyNote, id, workspace_id: "ws", title, revision: 1, save_seq: 1, created_at: "2026-09-24", updated_at: "2026-09-24" });

it("换成另一篇以列表结尾的笔记,「无序列表」不会自己亮", async () => {
  const props = { onChange: () => {}, onReference: () => {}, workspaceId: "ws", noteId: "a" };
  const view = render(<NoteEditor {...props} markdown={"第一篇,一段普通文字"} />);
  await screen.findByRole("button", { name: "无序列表" });
  view.rerender(<NoteEditor {...props} noteId="b" markdown={"第二篇\n\n- 甲\n- 乙"} />);
  await waitFor(() => expect(document.querySelector(".ProseMirror")?.textContent).toContain("乙"));
  expect(screen.getByRole("button", { name: "无序列表" })).not.toHaveAttribute("aria-pressed", "true");
});

function mountView(role = "editor") {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <NotesView workspace={{ id: "ws", role } as never} />
    </QueryClientProvider>,
  );
}

it("切走再回来,打开的还是刚才那篇", async () => {
  api.getNote.mockImplementation(async (_ws: string, id: string) => note(id, "刚才那篇"));
  window.location.hash = "#/notes?note=n7";
  const first = mountView();
  await waitFor(() => expect(api.getNote).toHaveBeenCalledWith("ws", "n7"));
  first.unmount();

  // 切到别的页再回来:地址里不再带这篇笔记。
  window.location.hash = "#/notes";
  api.getNote.mockClear();
  mountView();
  await waitFor(() => expect(api.getNote).toHaveBeenCalledWith("ws", "n7"));
  expect(window.location.hash).toContain("note=n7");
});

it("「全部 / 收藏 / 回收站」切走再回来还在原来那一栏", () => {
  const first = mountView();
  fireEvent.click(screen.getByRole("radio", { name: "回收站" }));
  first.unmount();
  mountView();
  expect(screen.getByRole("radio", { name: "回收站" })).toHaveAttribute("aria-checked", "true");
  expect(screen.getByRole("radio", { name: "全部笔记" })).toHaveAttribute("aria-checked", "false");
});

it("侧栏头部只留新建，列表下方的导入和多选在选择时原位换成批量操作", async () => {
  api.listNotes.mockResolvedValue([note("n1", "旅行清单")]);
  const view = mountView();
  const sidebar = view.container.querySelector(".notes-index") as HTMLElement;
  const list = within(sidebar).getByRole("group", { name: "笔记列表" });
  await within(list).findByText("旅行清单");
  const header = sidebar.querySelector("header")!;
  expect(within(header).getAllByRole("button")).toEqual([within(header).getByRole("button", { name: "新建笔记" })]);
  const footer = sidebar.querySelector("footer")!;
  expect(list.compareDocumentPosition(footer)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  const fileInput = sidebar.querySelector<HTMLInputElement>('input[type="file"]')!;
  const chooseFile = vi.spyOn(fileInput, "click");
  fireEvent.click(within(footer).getByRole("button", { name: "导入 Markdown" }));
  expect(chooseFile).toHaveBeenCalledOnce();

  fireEvent.click(within(footer).getByRole("button", { name: "多选笔记" }));
  expect(list).toHaveFocus();
  expect(within(sidebar).queryByRole("button", { name: "导入 Markdown" })).toBeNull();
  fireEvent.click(within(list).getByRole("checkbox", { name: "选择笔记 旅行清单" }));
  expect(within(footer).getByText("已选 1 篇")).toBeInTheDocument();
  fireEvent.click(within(footer).getByRole("button", { name: "取消多选" }));
  expect(within(footer).getByRole("button", { name: "多选笔记" })).toBeEnabled();
  expect(within(list).queryByRole("checkbox")).toBeNull();
});

it("从窄屏底栏导入后显示最后一篇，收起列表给正文留出空间", async () => {
  const media = window.matchMedia("(max-width: 740px)");
  const match = vi.spyOn(window, "matchMedia").mockImplementation(query => ({
    ...media, media: query, matches: query === "(max-width: 740px)",
  }));
  try {
    const view = mountView();
    const input = view.container.querySelector<HTMLInputElement>('input[type="file"]')!;
    fireEvent.change(input, { target: { files: [new File(["清单"], "旅行.md")] } });
    await waitFor(() => expect(view.container.querySelector(".notes-index")).toBeNull());
    await waitFor(() => expect(api.getNote).toHaveBeenCalledWith("ws", "new-旅行"));
  } finally {
    match.mockRestore();
  }
});

it("拖进来几个 .md 各成一篇,别的文件不碰,建完打开最后一篇", async () => {
  const view = mountView();
  const layout = view.container.querySelector(".notes-layout")!;
  const files = [
    new File(["# 甲\n正文"], "甲.md", { type: "text/markdown" }),
    new File(["x"], "照片.png", { type: "image/png" }),
    new File(["乙的内容"], "乙.markdown", { type: "" }),
  ];
  const dataTransfer = { files, types: ["Files"], items: files.map((f) => ({ kind: "file", type: f.type, getAsFile: () => f })), dropEffect: "none" };
  // 只拖图片:那是往正文里插图,整页不接、不亮遮罩。
  const imageOnly = { files: [files[1]], types: ["Files"], items: [{ kind: "file", type: "image/png", getAsFile: () => files[1] }], dropEffect: "none" };
  fireEvent.dragEnter(layout, { dataTransfer: imageOnly });
  expect(view.container.querySelector(".notes-drop")).toBeNull();

  fireEvent.dragEnter(layout, { dataTransfer });
  expect(view.container.querySelector(".notes-drop")).not.toBeNull();
  fireEvent.drop(layout, { dataTransfer });
  await waitFor(() => expect(api.createNote).toHaveBeenCalledTimes(2));
  expect(api.createNote.mock.calls.map(([, body]) => body)).toEqual([
    { title: "甲", markdown: "# 甲\n正文" },
    { title: "乙", markdown: "乙的内容" },
  ]);
  await waitFor(() => expect(window.location.hash).toContain("note=new-%E4%B9%99"));
});

//: 收藏 / 主题**交给服务端筛**。此前拉回前 200 条再在浏览器里筛:收藏排在后面时空态说「还没有收藏」,
//: 底下却挂着「加载更多」;主题下拉也只列得出已加载的那些笔记里的主题。
it("切到收藏按参数向服务端取;主题下拉的选项来自服务端,不从已加载的那一页凑", async () => {
  api.listNoteTopics.mockResolvedValue(["远处的专题"]);
  mountView();
  await waitFor(() => expect(api.listNotes).toHaveBeenCalledWith("ws", "", { trashed: false, favorite: false, topic: "" }, 0));
  fireEvent.click(screen.getByRole("radio", { name: "收藏" }));
  await waitFor(() => expect(api.listNotes).toHaveBeenLastCalledWith("ws", "", { trashed: false, favorite: true, topic: "" }, 0));
  //: 已加载的一页里一篇都没有,下拉照样列得出服务端说有的那个专题。
  expect(await screen.findByText("专题")).toBeInTheDocument();
  expect(api.listNoteTopics).toHaveBeenCalledWith("ws", false);
});

//: 只读成员(体检 UM-20 / D62):写的入口灰掉并说为什么;打开的那篇只能看 —— 此前打的字存不上,只换来一条报错。
it("只读成员:导入、新建是灰的,拖 .md 进来不建;打开的那篇标题、正文改不了,收藏是灰的", async () => {
  api.listNotes.mockResolvedValue([]);
  api.listNoteTopics.mockResolvedValue([]);
  api.getNote.mockImplementation(async (_ws: string, id: string) => note(id, "同事写的"));
  window.location.hash = "#/notes?note=n7";
  const view = mountView("viewer");

  const importButton = screen.getByRole("button", { name: "导入 Markdown" });
  expect(importButton).toBeDisabled();
  expect(await readHint(importButton)).toContain("roleReadOnlyHint");
  for (const button of screen.getAllByRole("button", { name: "新建笔记" })) expect(button).toBeDisabled();

  const title = await screen.findByDisplayValue("同事写的");
  expect(title).toBeDisabled();
  await waitFor(() => expect(document.querySelector(".ProseMirror")).not.toBeNull());
  expect(document.querySelector(".ProseMirror")).toHaveAttribute("contenteditable", "false");
  const header = view.container.querySelector(".note-document-header") as HTMLElement;
  expect(within(header).getByRole("button", { name: "收藏" })).toBeDisabled();

  const layout = view.container.querySelector(".notes-layout")!;
  const file = new File(["# 甲"], "甲.md", { type: "text/markdown" });
  const dataTransfer = { files: [file], types: ["Files"], items: [{ kind: "file", type: file.type, getAsFile: () => file }], dropEffect: "none" };
  fireEvent.dragEnter(layout, { dataTransfer });
  expect(view.container.querySelector(".notes-drop")).toBeNull();
  fireEvent.drop(layout, { dataTransfer });
  expect(api.createNote).not.toHaveBeenCalled();
});

//: UI 走查:一篇笔记都没有时,一屏摆过三颗「新建笔记」(列表头的 +、列表空态、右侧空态)。
//: 现在列表空态只写文字:列表头常驻那颗 + 加右侧正中一颗主按钮(空页只留一个入口,见 docs/CONVENTIONS.md)。
it("一篇都没有:列表空态不再摆「新建笔记」,一屏只剩列表头和右侧正中两处", async () => {
  api.listNotes.mockResolvedValue([]);
  api.listNoteTopics.mockResolvedValue([]);
  mountView();
  const emptyList = (await screen.findByText("还没有笔记")).closest(".note-empty-state") as HTMLElement;
  expect(within(emptyList).queryByRole("button", { name: /新建笔记/ })).toBeNull();
  expect(screen.getAllByRole("button", { name: "新建笔记" })).toHaveLength(2);
  expect(screen.getByRole("button", { name: "导入 Markdown" })).toBeEnabled();
  expect(screen.getByRole("button", { name: "多选笔记" })).toBeDisabled();
});
