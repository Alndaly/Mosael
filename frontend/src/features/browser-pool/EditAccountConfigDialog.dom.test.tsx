/** @vitest-environment jsdom */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";

const patchPublishAccount = vi.fn().mockResolvedValue({});
vi.mock("@/api/client", () => ({
  patchPublishAccount: (...args: unknown[]) => patchPublishAccount(...args),
}));
vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

const { EditAccountConfigDialog } = await import("./EditAccountConfigDialog");

const spec = {
  wechat_api_app_id: { label: "AppID", description: "app id", required: false },
  wechat_api_app_secret: { label: "AppSecret", description: "secret", required: false },
};

function renderDialog() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <EditAccountConfigDialog
        open
        account={
          {
            id: "acc-1",
            platform: "wechat-official",
            name: "公众号",
            config: { wechat_api_app_id: "wx-app", wechat_api_app_secret: "••••••" },
          } as never
        }
        platform={{ platform: "wechat-official", label: "公众号", config: spec } as never}
        onClose={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

it("编辑账号配置：未输入新 Secret 时不下发 Secret，由后端保留原值", async () => {
  renderDialog();
  expect(await screen.findByDisplayValue("wx-app")).toBeInTheDocument();
  const secret = screen.getByPlaceholderText("publishConfigSecretKept");
  expect(secret).toHaveValue("");
  fireEvent.click(screen.getByRole("button", { name: /save/i }));
  await waitFor(() => expect(patchPublishAccount).toHaveBeenCalled());
  const [, body] = patchPublishAccount.mock.calls.at(-1)!;
  expect(body).toEqual({ config: { wechat_api_app_id: "wx-app" } });
});

it("编辑账号配置：输入新 Secret 时一并保存", async () => {
  patchPublishAccount.mockClear();
  renderDialog();
  const secret = await screen.findByPlaceholderText("publishConfigSecretKept");
  fireEvent.change(secret, { target: { value: "new-secret" } });
  fireEvent.click(screen.getByRole("button", { name: /save/i }));
  await waitFor(() => expect(patchPublishAccount).toHaveBeenCalled());
  const [, body] = patchPublishAccount.mock.calls.at(-1)!;
  expect(body).toEqual({ config: { wechat_api_app_id: "wx-app", wechat_api_app_secret: "new-secret" } });
});
