/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockTheme = vi.hoisted(() => ({ value: "light" as "light" | "dark" | "system" }));
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN", theme: mockTheme.value }),
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/api/client", () => ({
  listPublishAccounts: vi.fn(),
  createPublishTask: vi.fn(),
  listAssetPage: vi.fn(async () => ({ items: [], next_cursor: null })),
}));

import { createPublishTask, listPublishAccounts } from "@/api/client";
import { PublishToWechatDialog } from "./PublishToWechatDialog";

function renderDialog(markdown = "正文 **加粗**") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <PublishToWechatDialog open workspaceId="w1" title="标题" markdown={markdown} onClose={() => {}} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  mockTheme.value = "light";
  vi.mocked(listPublishAccounts).mockReset().mockResolvedValue([
    { id: "a1", name: "公众号 A", platform: "wechat-official", enabled: true, binding_status: "bound" },
  ] as never);
  vi.mocked(createPublishTask).mockReset().mockResolvedValue({ id: "t1" } as never);
});

describe("文档编辑器 → 公众号草稿", () => {
  it("直接用文档 Markdown 排版并提交 article 草稿任务", async () => {
    renderDialog();
    await waitFor(() => expect(screen.getByRole("button", { name: /保存为草稿/ })).not.toBeDisabled());
    expect(screen.getByText("标题")).toBeInTheDocument();
    expect(document.querySelector("[data-note-wechat-preview] > div")).toHaveClass("bg-secondary/40");
    await userEvent.click(screen.getByRole("button", { name: /保存为草稿/ }));
    await waitFor(() => expect(createPublishTask).toHaveBeenCalled());
    const payload = vi.mocked(createPublishTask).mock.calls[0][0];
    expect(payload).toMatchObject({
      workspace_id: "w1",
      account_id: "a1",
      asset_ids: [],
      content_kind: "article",
      title: "标题",
    });
    expect(payload.body).toContain("data-wechat-publisher");
    expect(payload.body).toContain("加粗");
  });

  it("深色主题下预览跟随主题渲染色,而不是固定白底深字", async () => {
    mockTheme.value = "dark";
    renderDialog();
    await waitFor(() => expect(screen.getByRole("button", { name: /保存为草稿/ })).not.toBeDisabled());
    const preview = document.querySelector("[data-note-wechat-preview] > div") as HTMLElement;
    expect(preview).toHaveClass("bg-secondary/40");
    expect(preview).not.toHaveClass("bg-white");
    const root = preview.querySelector("[data-wechat-publisher]") as HTMLElement;
    expect(root.style.color).toBe("rgb(230, 230, 230)");
  });

  it("文档含本地图片时禁止提交并提示", async () => {
    renderDialog("正文\n\n![图](mosael-asset:asset-1)");
    await waitFor(() => expect(screen.getByText(/本地图片/)).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /保存为草稿/ })).toBeDisabled();
  });
});
