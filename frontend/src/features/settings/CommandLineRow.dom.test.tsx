/** @vitest-environment jsdom */
import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));

import { CommandLineRow } from "./CommandLineRow";

const BASE: CommandLineStatus = {
  file: "/Users/a/.local/bin/mosael",
  dir: "/Users/a/.local/bin",
  onPath: true,
  installed: false,
  outdated: false,
  foreign: false,
};

function withBridge(status: CommandLineStatus | null, installed: CommandLineStatus | null = status) {
  const install = vi.fn(async () => installed);
  vi.stubGlobal("mosaelDesktop", { commandLine: { status: vi.fn(async () => status), install } });
  return install;
}

afterEach(() => vi.unstubAllGlobals());

describe("CommandLineRow", () => {
  it("浏览器里(没有桥)、开发模式(主进程回 null)都不摆", async () => {
    const { container } = render(<CommandLineRow />);
    expect(container).toBeEmptyDOMElement();
    withBridge(null);
    const dev = render(<CommandLineRow />);
    await waitFor(() => expect(window.mosaelDesktop!.commandLine.status).toHaveBeenCalled());
    expect(dev.container).toBeEmptyDOMElement();
  });

  it("没装就给安装;装好之后说装在哪、按钮变成重新安装", async () => {
    const install = withBridge(BASE, { ...BASE, installed: true });
    render(<CommandLineRow />);
    expect(await screen.findByText("cliNotInstalled")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "cliInstall" }));
    expect(install).toHaveBeenCalledOnce();
    expect(await screen.findByText("cliReady")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "cliReinstall" })).toBeEnabled();
  });

  it("装了但不在 PATH 上,说要加哪一行", async () => {
    withBridge({ ...BASE, installed: true, onPath: false });
    render(<CommandLineRow />);
    expect(await screen.findByText("cliNotOnPath")).toBeInTheDocument();
  });

  it("同名的是别的程序:说明白,按钮不让点", async () => {
    withBridge({ ...BASE, foreign: true });
    render(<CommandLineRow />);
    expect(await screen.findByText("cliForeign")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "cliInstall" })).toBeDisabled();
  });
});
