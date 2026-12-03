/** @vitest-environment jsdom */
/**
 * 剪辑页素材面板的「网络素材」页:平台可用性、搜索词与筛选交给请求、导入只交平台 + id。
 */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import type { StockItem, StockProvider, StockSearchPage } from "@/api/client";
import { importStockMedia, searchStockMedia } from "@/api/client";
import { MediaPool } from "./MediaPool";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
}));
vi.mock("@/components/app/image-preview", () => ({ useImagePreview: () => ({ openImagePreview: vi.fn() }) }));

const PROVIDERS: StockProvider[] = [
  { id: "openverse", label: "Openverse", kinds: ["image", "audio"], requires_key: false, key_url: "", configured: true, key_hint: "" },
  { id: "pexels", label: "Pexels", kinds: ["image", "video"], requires_key: true, key_url: "https://pexels.test/api", configured: false, key_hint: "" },
  { id: "pixabay", label: "Pixabay", kinds: ["image", "video"], requires_key: true, key_url: "https://pixabay.test/api", configured: false, key_hint: "" },
];
const ITEM: StockItem = {
  id: "42",
  provider: "openverse",
  kind: "image",
  title: "Rainy street",
  thumbnail_url: "https://cdn.test/thumb.jpg",
  preview_url: "https://cdn.test/preview.jpg",
  width: 1600,
  height: 900,
  duration: 0,
  creator: "Ada",
  creator_url: "https://example.test/ada",
  page_url: "https://example.test/photo/42",
  license: "CC BY 4.0",
  license_url: "https://creativecommons.org/licenses/by/4.0/",
};
const PAGE: StockSearchPage = { items: [ITEM], page: 1, has_more: false };

vi.mock("@/api/client", async (original) => ({
  ...(await original<typeof import("@/api/client")>()),
  listStockProviders: vi.fn(async () => PROVIDERS),
  searchStockMedia: vi.fn(async () => PAGE),
  importStockMedia: vi.fn(async () => ({ id: "job-1" })),
}));

function renderPool() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MediaPool workspaceId="ws" projectId="p" uploading={false} onImportFiles={vi.fn()} onRecord={vi.fn()} onAddToTimeline={vi.fn()} />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem("mosael:tab:editor-pool-source", "stock");
  vi.mocked(searchStockMedia).mockClear();
  vi.mocked(importStockMedia).mockClear();
});

it("默认用不需要钥匙的 Openverse,搜索词、种类与横竖都交给请求", async () => {
  renderPool();
  const search = await screen.findByRole("textbox", { name: "stockSearchPlaceholder" });
  fireEvent.change(search, { target: { value: "rain" } });
  await waitFor(() => expect(searchStockMedia).toHaveBeenCalled());
  expect(searchStockMedia).toHaveBeenLastCalledWith(
    expect.objectContaining({ workspace_id: "ws", query: "rain", kind: "image", orientation: "", provider: "openverse", page: 1 }),
  );
  expect(await screen.findByText("Rainy street")).toBeInTheDocument();
  expect(screen.getByText(/Ada/)).toBeInTheDocument();
});

it("导入只交平台和 id,不把下载地址交给前端", async () => {
  renderPool();
  fireEvent.change(await screen.findByRole("textbox", { name: "stockSearchPlaceholder" }), { target: { value: "rain" } });
  fireEvent.click(await screen.findByRole("button", { name: "stockImport" }));
  await waitFor(() =>
    expect(importStockMedia).toHaveBeenCalledWith(
      expect.objectContaining({ workspace_id: "ws", project_id: "p", provider: "openverse", item_id: "42", kind: "image" }),
    ),
  );
});

it("切到视频时,没配钥匙的平台明说去哪里填,而不是发一次注定失败的请求", async () => {
  renderPool();
  fireEvent.click(await screen.findByRole("radio", { name: "kindVideo" }));
  await waitFor(() => expect(screen.getByText("stockProviderNeedsKey")).toBeInTheDocument());
  expect(searchStockMedia).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "stockGoToSettings" })).toBeInTheDocument();
});
