/** @vitest-environment jsdom */
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("@/lib/deepLink", async (original) => ({
  ...(await original<typeof import("@/lib/deepLink")>()),
  gotoRecord: vi.fn(),
}));

import { gotoRecord, OPEN_PLUGIN_IN_MARKET } from "@/lib/deepLink";
import { ToolResultCard } from "./toolResultShapes";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("插件设置交接", () => {
  it("点击后打开相应插件详情，不触发安装", () => {
    const id = "dev.mosael.keyed";
    render(<ToolResultCard value={{ plugin_settings: id, requires_user_action: true }} />);
    expect(gotoRecord).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /dev\.mosael\.keyed/ }));
    expect(gotoRecord).toHaveBeenCalledWith("/plugins", OPEN_PLUGIN_IN_MARKET, id);
  });

  it("不接受外部链接作为插件 ID", () => {
    render(<ToolResultCard value={{ plugin_settings: "https://example.org", requires_user_action: true }} />);
    expect(screen.queryByRole("button")).toBeNull();
  });
});
