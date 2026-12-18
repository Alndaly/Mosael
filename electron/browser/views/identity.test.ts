import { describe, expect, it } from "vitest";

import { applyBrowserIdentity, type IdentityContentsLike } from "./identity";

const NATIVE_UA =
  "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/156.0.0.0 Electron/45.5.0 Mosael/3.1.2 Safari/537.36";

function fakeHost() {
  const attached = { value: false };
  const calls: string[] = [];
  let lastCommand: { method: string; params: Record<string, unknown> } | null = null;
  const session = {
    setUserAgent: (ua: string) => calls.push(`session:${ua}`),
  };
  const contents: IdentityContentsLike & { debugger: NonNullable<IdentityContentsLike["debugger"]> } = {
    setUserAgent: (ua: string) => calls.push(`contents:${ua}`),
    debugger: {
      isAttached: () => attached.value,
      attach: () => {
        attached.value = true;
        calls.push("attach");
      },
      detach: () => {
        attached.value = false;
        calls.push("detach");
      },
      sendCommand: async (method, params) => {
        lastCommand = { method, params };
        calls.push(`command:${method}`);
        return {};
      },
    },
  };
  return { session, contents, attached, calls, lastCommand: () => lastCommand };
}

const CHROME_OVERRIDE = {
  userAgent: "clean",
  acceptLanguage: "zh-CN",
  platform: "MacIntel",
  userAgentMetadata: { brands: [{ brand: "Google Chrome", version: "156" }] },
};

describe("内嵌视图身份切换", () => {
  it("Chrome 身份同时设置 session、WebContents 并挂 CDP 覆盖", () => {
    const host = fakeHost();
    const owned = new WeakSet<object>();
    applyBrowserIdentity({
      session: host.session,
      contents: host.contents,
      identity: "chrome",
      nativeUserAgent: NATIVE_UA,
      chromeOverride: CHROME_OVERRIDE,
      cdpOwned: owned,
    });
    expect(host.calls.some((line) => line.startsWith("session:") && !line.includes("Electron"))).toBe(true);
    expect(host.calls.some((line) => line.startsWith("contents:") && !line.includes("Electron"))).toBe(true);
    expect(host.calls).toContain("attach");
    expect(host.lastCommand()?.method).toBe("Emulation.setUserAgentOverride");
    expect(owned.has(host.contents)).toBe(true);
  });

  it("切回 Electron 时 detach 自己的 CDP 覆盖，并同时更新 WebContents 与 session", () => {
    const host = fakeHost();
    const owned = new WeakSet<object>();
    applyBrowserIdentity({
      session: host.session,
      contents: host.contents,
      identity: "chrome",
      nativeUserAgent: NATIVE_UA,
      chromeOverride: CHROME_OVERRIDE,
      cdpOwned: owned,
    });
    host.calls.length = 0;
    applyBrowserIdentity({
      session: host.session,
      contents: host.contents,
      identity: "electron",
      nativeUserAgent: NATIVE_UA,
      chromeOverride: null,
      cdpOwned: owned,
    });
    expect(host.calls).toEqual(["detach", `contents:${NATIVE_UA}`, `session:${NATIVE_UA}`]);
    expect(host.attached.value).toBe(false);
    expect(owned.has(host.contents)).toBe(false);
  });

  it("新建视图直接走 Electron 身份时不 attach debugger", () => {
    const host = fakeHost();
    applyBrowserIdentity({
      session: host.session,
      contents: host.contents,
      identity: "electron",
      nativeUserAgent: NATIVE_UA,
      chromeOverride: null,
      cdpOwned: new WeakSet<object>(),
    });
    expect(host.calls).toEqual([`contents:${NATIVE_UA}`, `session:${NATIVE_UA}`]);
    expect(host.attached.value).toBe(false);
  });
});
