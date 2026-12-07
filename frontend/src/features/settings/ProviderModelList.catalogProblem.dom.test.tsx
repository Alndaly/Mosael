/** @vitest-environment jsdom */
/**
 * 目录取不到时，「添加模型」弹窗要说出为什么。
 *
 * 用户撞到的:一条 OpenAI 兼容连接的密钥失效，下拉里只剩寥寥几项,以为端点就这几个模型。后端照旧回模型行
 * (不该因为端点不通就 500),原因另由 `catalog-status` 交出来 —— 这里钉住弹窗把那句话摆出来，取到目录时什么都不说。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

const answers = vi.hoisted(() => ({ status: {} as Record<string, unknown> }));
vi.mock("@/api/transport", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/transport")>()),
  api: (path: string) => {
    if (path.endsWith("/catalog-status")) return Promise.resolve(answers.status);
    if (path.endsWith("/models")) return Promise.resolve([]);
    return Promise.resolve([]);
  },
}));

import { providerKeys } from "@/api/queryKeys";

import { ProviderModelList } from "./ProviderModelList";

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ProviderModelList profileId="p1" vendor="openai-compatible" action={{ kind: "add", at: 1 }} />
    </QueryClientProvider>,
  );
  return client;
}

it("目录取不到时把原因摆在下拉上面", async () => {
  answers.status = { problem: "unauthorized", status: 401, message: "灵通云 的模型目录取不到：密钥无效或没有权限(401)。" };
  mount();
  expect(await screen.findByRole("status")).toHaveTextContent("密钥无效或没有权限(401)");
});

it("取到目录时什么都不说", async () => {
  answers.status = { problem: null, status: null, message: null };
  const client = mount();
  //: 等目录状态的查询落定再看:原因是异步来的,太早断言「没有」会恒真。
  await waitFor(() => expect(client.getQueryState(providerKeys.catalogStatus("p1"))?.status).toBe("success"));
  expect(screen.queryByRole("status")).toBeNull();
});
