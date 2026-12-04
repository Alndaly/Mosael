/** @vitest-environment jsdom */
/**
 * 后台任务产出的素材**不自动摊开**工具行:一条长对话里每一步都展开,历史会变成一墙成品卡。
 * 需要看时点开这一行,素材仍在明细里。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, waitFor } from "@testing-library/react";
import React from "react";
import { expect, it, vi } from "vitest";

vi.mock("@/lib/useJob", () => ({
  useJob: () => ({
    data: {
      status: "succeeded",
      result: { asset_ids: ["vid-1"] },
    },
  }),
}));
vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: async () => ({ id: "vid-1", name: "素材 vid-1", kind: "video", workspace_id: "w" }),
}));
vi.mock("@/components/app/image-preview", () => ({
  useImagePreview: () => ({ openImagePreview: vi.fn() }),
}));
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { ToolCalls } from "@/features/agent/ToolCalls";

it("后台任务成功产出的素材不自动展开,点开才出现", async () => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <ToolCalls tools={[{ id: "t1", name: "render_sequence", status: "done", args: {}, result: { job_id: "j1" } }]} />
    </QueryClientProvider>,
  );
  const row = view.container.querySelector<HTMLElement>("[data-tool-call]")!;
  expect(row.querySelector("[aria-expanded]")?.getAttribute("aria-expanded")).toBe("false");
  expect(row.querySelector("[data-tool-details]")).toBeNull();

  fireEvent.click(row.querySelector("button")!);
  await waitFor(() => {
    expect(row.querySelector("[data-tool-details] [data-media-preview-grid]")).toBeTruthy();
  });
});
