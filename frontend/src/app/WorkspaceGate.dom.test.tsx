/** @vitest-environment jsdom */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { listWorkspaces } from "@/api/client";
import { workspaceKeys } from "@/api/queryKeys";
import { ImagePreviewProvider } from "@/components/app/image-preview";
import { WorkspaceGate } from "./App";
import { PreferencesProvider } from "./preferences";

vi.mock("@/app/auth", () => ({ useAuth: () => ({ user: { id: "me", username: "小林" } }) }));
vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  listWorkspaces: vi.fn(),
  listProjects: async () => [],
  listConfirmations: async () => [],
  getAssetRevision: async () => ({ count: 0, latest: null }),
}));
// 工作台只显示选中的工作区，避免真的拉起各个页面。
vi.mock("@/components/layout/AppShell", () => ({
  AppShell: ({ workspaceName }: { workspaceName: string }) => <main>{workspaceName}</main>,
}));

function mount() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <PreferencesProvider>
        <ImagePreviewProvider>
          <WorkspaceGate />
        </ImagePreviewProvider>
      </PreferencesProvider>
    </QueryClientProvider>,
  );
  return client;
}

const team = { id: "team", name: "剪辑组", role: "owner" };

it("首次读取失败时提示重试，不引导创建；重试成功后打开已有工作区", async () => {
  vi.mocked(listWorkspaces)
    .mockRejectedValueOnce(new Error("服务暂时不可用"))
    .mockResolvedValueOnce([team]);
  mount();

  expect(await screen.findByText("服务暂时不可用")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "暂时无法加载工作区" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "创建工作区" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  expect(await screen.findByRole("main")).toHaveTextContent(team.name);
});

it("读到空列表时仍然可以创建第一个工作区", async () => {
  vi.mocked(listWorkspaces).mockResolvedValueOnce([]);
  mount();
  expect(await screen.findByRole("button", { name: "创建工作区" })).toBeEnabled();
});

it("后台刷新失败时保留正在使用的工作台", async () => {
  vi.mocked(listWorkspaces)
    .mockResolvedValueOnce([team])
    .mockRejectedValueOnce(new Error("服务暂时不可用"));
  const client = mount();
  const studio = await screen.findByRole("main");

  await act(() => client.invalidateQueries({ queryKey: workspaceKeys.all() }));
  expect(screen.getByRole("main")).toBe(studio);
  expect(screen.queryByRole("button", { name: "重试" })).not.toBeInTheDocument();
});
