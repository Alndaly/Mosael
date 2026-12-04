/** @vitest-environment jsdom */
/**
 * 工具结果里交回的图和视频看大图:同一次调用交回的那一批装进一个画廊,图点一下就开,视频由播放器的「全屏」开
 * 同一个灯箱(此前视频那颗走的是浏览器原生全屏,翻不到同一批里的图)。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: async (path: string) => {
    const id = path.split("/").pop() ?? "";
    return { id, name: `素材 ${id}`, kind: id.startsWith("vid") ? "video" : "image", workspace_id: "w" };
  },
}));
const openImagePreview = vi.hoisted(() => vi.fn());
vi.mock("@/components/app/image-preview", () => ({ useImagePreview: () => ({ openImagePreview, isImagePreviewOpen: false }) }));
vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { assetFileUrl, assetPreviewUrl } from "@/api/client";
import { MediaPreviewGrid } from "@/components/app/asset-media";

afterEach(() => {
  cleanup();
  openImagePreview.mockReset();
});

function renderResult() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      {/* 工具行明细和结果区共用这一块(工具行的素材要点开明细才看得到,见 ToolCallCard 的 revealResult)。 */}
      <MediaPreviewGrid assetIds={["img-1", "vid-1"]} />
    </QueryClientProvider>,
  );
}

const batch = [
  { src: assetPreviewUrl("img-1"), title: "素材 img-1", video: false, assetId: "img-1" },
  { src: assetFileUrl("vid-1"), title: "素材 vid-1", video: true, assetId: "vid-1" },
];

it("一批预览横向排列并可滚动，图片和音视频卡同高", async () => {
  const { container } = renderResult();
  await screen.findByRole("button", { name: "素材 img-1" });
  const grid = container.querySelector("[data-media-preview-grid]");
  expect(grid?.className).toContain("overflow-x-auto");
  expect(grid?.className).toContain("flex");
  expect(container.querySelector('img[alt="素材 img-1"]')?.className).toContain("h-[135px]");
  expect(container.querySelector('img[alt="素材 img-1"]')?.className).toContain("object-contain");
});

it("视频的「全屏」开同一个灯箱,和同一批的图一起翻", async () => {
  renderResult();
  fireEvent.click(await screen.findByRole("button", { name: "boardFullscreen" }));
  expect(openImagePreview).toHaveBeenCalledWith({ src: assetFileUrl("vid-1"), title: "素材 vid-1", video: true, assetId: "vid-1", gallery: batch });
});

it("图点一下就开,画廊是同一批", async () => {
  renderResult();
  fireEvent.click(await screen.findByRole("button", { name: "素材 img-1" }));
  expect(openImagePreview).toHaveBeenCalledWith({ src: assetPreviewUrl("img-1"), title: "素材 img-1", assetId: "img-1", gallery: batch });
});
