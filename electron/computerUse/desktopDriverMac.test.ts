import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { describe, expect, it, vi } from "vitest";

import { DesktopDriverMac } from "./desktopDriverMac.cjs";

function harness() {
  const calls: Array<[string, string[]]> = [];
  const performInputs: Array<Record<string, unknown>> = [];
  const runner = vi.fn(async (file: string, args: string[], _timeout?: number, input?: string) => {
    calls.push([file, args]);
    if (file === "screencapture") {
      fs.writeFileSync(args[2], Buffer.from("fake-png"));
      return { stdout: "", stderr: "" };
    }
    if (file === "sips") {
      return { stdout: "pixelWidth: 800\npixelHeight: 600\n", stderr: "" };
    }
    const kind = args[0];
    if (kind === "permissions") {
      return { stdout: JSON.stringify({ accessibility: true, screen: true }), stderr: "" };
    }
    if (kind === "request-permission") {
      return { stdout: JSON.stringify({ granted: true }), stderr: "" };
    }
    if (kind === "windows") {
      return { stdout: JSON.stringify([{ id: 7, pid: 42, owner: "Finder", title: "Documents", x: 1, y: 2, width: 800, height: 600, layer: 0, alpha: 1, onscreen: true, active: true }]), stderr: "" };
    }
    if (kind === "ax") {
      return { stdout: JSON.stringify({ snapshot_id: "snap-1", elements: [{ id: "snap-1:0", path: "0.1", role: "AXButton", title: "Save", frame: { x: 10, y: 20, width: 100, height: 40 } }] }), stderr: "" };
    }
    if (kind === "perform") {
      const request = JSON.parse(String(input)) as Record<string, unknown>;
      performInputs.push(request);
      return { stdout: JSON.stringify({ ok: true, action: request.action, point: request.point }), stderr: "" };
    }
    throw new Error(`unexpected ${file} ${kind}`);
  });
  return { calls, performInputs, runner };
}

const FINDER = { id: 7, pid: 42, owner: "Finder", title: "Documents", x: 1, y: 2, width: 800, height: 600, layer: 0, alpha: 1, onscreen: true, active: true };

/** 换一份窗口列表(模拟窗口挪了、换了应用)。 */
function windowsRunner(base: ReturnType<typeof harness>, windows: () => unknown[]) {
  return vi.fn(async (file: string, args: string[], timeout?: number, input?: string) => {
    if (file === "/fake/tool" && args[0] === "windows") return { stdout: JSON.stringify(windows()), stderr: "" };
    return base.runner(file, args, timeout, input);
  });
}

describe("DesktopDriverMac(ADR 0081):只给底层能力", () => {
  it("windows 枚举在屏窗口(CGWindowList 的字段原样交回)", async () => {
    const { runner, calls } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const windows = await driver.windows();
    expect(windows[0]).toMatchObject({ id: 7, owner: "Finder", width: 800, height: 600, onscreen: true });
    expect(calls[0]).toEqual(["/fake/tool", ["windows"]]);
  });

  it("captureWindow 拍一张、按长边缩，登记的 scale 是缩过之后的「图像素 / 屏幕点」", async () => {
    const { runner, calls } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const shot = await driver.captureWindow(7, { maxDimension: 1568 });
    expect(shot).toMatchObject({ width: 800, height: 600, owner: "Finder", pid: 42, title: "Documents", captureId: expect.any(String) });
    expect(shot.image).toBe(Buffer.from("fake-png").toString("base64"));
    expect(calls.some(([file, args]) => file === "sips" && args[0] === "-Z" && args[1] === "1568")).toBe(true);
    const capture = await driver.captureFor(shot.captureId);
    expect(capture).toMatchObject({ windowNumber: 7, x: 1, y: 2, imageWidth: 800, scale: 1 });
    expect(driver.capturePoint(capture, 100, 50)).toEqual({ x: 101, y: 52 });
    expect(() => driver.capturePoint(capture, 800, 10)).toThrow(/outside/);
  });

  it("accessibilityTree 原样交回 AX 元素(frame 是屏幕点)", async () => {
    const { runner } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    await expect(driver.accessibilityTree(42)).resolves.toEqual([
      { id: "snap-1:0", path: "0.1", role: "AXButton", title: "Save", frame: { x: 10, y: 20, width: 100, height: 40 } },
    ]);
  });

  it("受保护应用的截图、AX、输入与启动都拒绝，而且不先申请权限", async () => {
    const calls: string[] = [];
    const runner = vi.fn(async (file: string, args: string[]) => {
      calls.push(file === "/fake/tool" ? args[0] : file);
      if (args[0] === "windows") return { stdout: JSON.stringify([{ ...FINDER, owner: "1Password", title: "Vault" }]), stderr: "" };
      return { stdout: JSON.stringify({ accessibility: true, screen: true }), stderr: "" };
    });
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    await expect(driver.captureWindow(7)).rejects.toMatchObject({ code: "desktop_protected_app" });
    await expect(driver.accessibilityTree(42)).rejects.toMatchObject({ code: "desktop_protected_app" });
    await expect(driver.perform({ action: "click", pid: 42, point: { x: 1, y: 1 } })).rejects.toMatchObject({ code: "desktop_protected_app" });
    await expect(driver.launch("1Password")).rejects.toMatchObject({ code: "desktop_protected_app" });
    expect(calls.filter((one) => one !== "windows")).toEqual([]);
  });

  it("窗口挪了 / 改了大小 / 换了应用，帧就不作数", async () => {
    const base = harness();
    let current = { ...FINDER };
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner: windowsRunner(base, () => [current]) });
    const { captureId } = await driver.captureWindow(7);
    current = { ...FINDER, x: 40 };
    await expect(driver.captureFor(captureId)).rejects.toMatchObject({ code: "desktop_stale_capture" });
    current = { ...FINDER, owner: "Notes" };
    await expect(driver.captureFor(captureId)).rejects.toMatchObject({ code: "desktop_stale_capture" });
    current = { ...FINDER, onscreen: false };
    await expect(driver.captureFor(captureId)).rejects.toMatchObject({ code: "desktop_target_not_visible" });
    await expect(driver.captureFor("nope")).rejects.toMatchObject({ code: "desktop_stale_capture" });
  });

  it("currentElement 按路径重读、比对指纹，没变才给中心点", async () => {
    const { runner } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const before = { path: "0.1", role: "AXButton", title: "Save", frame: { x: 10, y: 20, width: 100, height: 40 } };
    await expect(driver.currentElement(42, before)).resolves.toEqual({ x: 60, y: 40 });
    await expect(driver.currentElement(42, { ...before, title: "Delete" })).rejects.toMatchObject({ code: "desktop_stale_element" });
    await expect(driver.currentElement(42, { ...before, path: "0.9" })).rejects.toMatchObject({ code: "desktop_stale_element" });
  });

  it("perform 把请求原样交给 Swift 工具", async () => {
    const { runner, performInputs } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const request = { action: "key", pid: 42, point: { x: 5, y: 6 }, key: "s", modifiers: ["cmd"], clickTarget: false };
    await expect(driver.perform(request)).resolves.toMatchObject({ ok: true, action: "key" });
    expect(performInputs).toEqual([request]);
  });

  it("launch 用 open -a,可带一个文件或网址", async () => {
    const calls: string[][] = [];
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner: async (file: string, args: string[]) => { calls.push([file, ...args]); return { stdout: "", stderr: "" }; } });
    await driver.launch("Notes");
    await driver.launch("Safari", "https://example.com");
    expect(calls).toEqual([["open", "-a", "Notes"], ["open", "-a", "Safari", "https://example.com"]]);
  });

  it("ocrImage 交回每行的文字与它在这张图里的像素框", async () => {
    const runner = vi.fn(async () => ({
      stdout: JSON.stringify({ text: "保存\n取消", lines: [{ text: "保存", confidence: 0.9, x: 10.4, y: 20, width: 30, height: 12 }] }),
      stderr: "",
    }));
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    await expect(driver.ocrImage("png")).resolves.toEqual({
      text: "保存\n取消",
      lines: [{ text: "保存", confidence: 0.9, x: 10, y: 20, width: 30, height: 12 }],
    });
  });

  it("工具回错时把原文带出来,不静默降级", async () => {
    const driver = new DesktopDriverMac({
      binaryPath: "/fake/tool",
      runner: async () => { throw new Error("screen recording permission required"); },
    });
    await expect(driver.captureWindow(7)).rejects.toThrow("screen recording permission required");
  });

  it("权限状态查询不申请权限,也不弹引导", async () => {
    const { runner, calls } = harness();
    const permissionGuide = vi.fn();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner, permissionGuide });
    await expect(driver.permissions()).resolves.toEqual({ accessibility: true, screen: true });
    expect(permissionGuide).not.toHaveBeenCalled();
    expect(calls).toEqual([["/fake/tool", ["permissions"]]]);
  });

  it("缺权限时先给用户引导,仍未授权则报结构化错误", async () => {
    const runner = vi.fn(async (_binary: string, args: string[]) => {
      if (args[0] === "windows") {
        return { stdout: JSON.stringify([{ id: 7, pid: 42, owner: "Finder", title: "Documents", x: 1, y: 2, width: 800, height: 600, layer: 0, alpha: 1, onscreen: true, active: true }]), stderr: "" };
      }
      return { stdout: JSON.stringify({ accessibility: false, screen: false }), stderr: "" };
    });
    const permissionGuide = vi.fn().mockResolvedValue({ action: "settings", opened: true });
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner, permissionGuide });
    const failure = await driver.accessibilityTree(42).catch((error) => error);
    expect(permissionGuide).toHaveBeenCalledWith("accessibility");
    expect(failure).toMatchObject({ code: "desktop_permission_required", permission: "accessibility" });
    expect(runner).toHaveBeenCalledTimes(3); // windows + permissions ×2
  });

  it("用户在引导里授权后,同一次观察继续执行", async () => {
    let granted = false;
    const runner = vi.fn(async (_binary: string, args: string[]) => {
      if (args[0] === "permissions") {
        return { stdout: JSON.stringify({ accessibility: granted, screen: true }), stderr: "" };
      }
      if (args[0] === "windows") {
        return { stdout: JSON.stringify([{ id: 7, pid: 42, owner: "Finder", title: "Documents", x: 1, y: 2, width: 800, height: 600, layer: 0, alpha: 1, onscreen: true, active: true }]), stderr: "" };
      }
      return { stdout: JSON.stringify({ snapshot_id: "snap-2", elements: [] }), stderr: "" };
    });
    const permissionGuide = vi.fn(async () => { granted = true; });
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner, permissionGuide });
    await expect(driver.accessibilityTree(42)).resolves.toEqual([]);
    expect(permissionGuide).toHaveBeenCalledWith("accessibility");
  });

  it("只有显式 requestPermission 才触发系统申请", async () => {
    const { runner, calls } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    await expect(driver.requestPermission("screen")).resolves.toBe(true);
    expect(calls).toEqual([["/fake/tool", ["request-permission", "screen"]]]);
    await expect(driver.requestPermission("camera")).rejects.toThrow("Unsupported desktop permission");
  });
});
