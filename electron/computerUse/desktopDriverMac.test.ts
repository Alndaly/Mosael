import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { describe, expect, it, vi } from "vitest";

import { DesktopDriverMac, isAppWindow } from "./desktopDriverMac.cjs";

function harness() {
  const calls: Array<[string, string[]]> = [];
  const performInputs: Array<Record<string, unknown>> = [];
  const runner = vi.fn(async (file: string, args: string[], _timeout?: number, input?: string) => {
    calls.push([file, args]);
    if (file === "screencapture") {
      fs.writeFileSync(args.at(-1) as string, Buffer.from("fake-png"));
      return { stdout: "", stderr: "" };
    }
    if (file === "sips") {
      //: 缩过(-z 高 宽)之后再读尺寸，读到的就是缩过的。
      const resized = calls.filter(([one, a]) => one === "sips" && a[0] === "-z").at(-1)?.[1];
      const [height, width] = resized ? [resized[1], resized[2]] : ["600", "800"];
      return { stdout: `pixelWidth: ${width}\npixelHeight: ${height}\n`, stderr: "" };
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
      return { stdout: JSON.stringify({ elements: [{ path: "0.1", role: "AXButton", title: "Save", press: true, frame: { x: 10, y: 20, width: 100, height: 40 } }] }), stderr: "" };
    }
    if (kind === "ocr") {
      return { stdout: JSON.stringify({ text: "Save", lines: [{ text: "Save", confidence: 1, x: 100, y: 50, width: 200, height: 40 }] }), stderr: "" };
    }
    if (kind === "ax-act") {
      const request = JSON.parse(String(input)) as Record<string, unknown>;
      performInputs.push(request);
      if (request.action === "insert_text") return { stdout: JSON.stringify({ error: { code: "ax_no_effect", message: "value unchanged" } }), stderr: "" };
      return { stdout: JSON.stringify({ ok: true, via: "ax", action: request.action }), stderr: "" };
    }
    if (kind === "front") return { stdout: JSON.stringify({ pid: 500, x: 3, y: 4 }), stderr: "" };
    if (kind === "restore") {
      performInputs.push(JSON.parse(String(input)) as Record<string, unknown>);
      return { stdout: JSON.stringify({ ok: true }), stderr: "" };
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

  it("captureWindow 拍一张;放得进帧预算就不缩，登记的 scale 是「图像素 / 屏幕点」", async () => {
    const { runner, calls } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const shot = await driver.captureWindow(7, { budget: { longEdge: 1280, shortEdge: 768 } });
    expect(shot).toMatchObject({ width: 800, height: 600, owner: "Finder", pid: 42, title: "Documents", captureId: expect.any(String) });
    expect(shot.image).toBe(Buffer.from("fake-png").toString("base64"));
    expect(calls.some(([file, args]) => file === "sips" && args[0] === "-z")).toBe(false);
    //: 不放快门声、不带阴影 —— 带阴影的图比窗口大一圈，坐标换算会偏。
    expect(calls.find(([file]) => file === "screencapture")?.[1].slice(0, 4)).toEqual(["-x", "-o", "-l", "7"]);
    const capture = await driver.captureFor(shot.captureId);
    expect(capture).toMatchObject({ windowNumber: 7, x: 1, y: 2, imageWidth: 800, scale: 1 });
    expect(driver.capturePoint(capture, 100, 50)).toEqual({ x: 101, y: 52 });
    expect(() => driver.capturePoint(capture, 800, 10)).toThrow(/outside/);
  });

  it("放不进预算(短边超了)就按比例缩;OCR 在原尺寸上做，框换算到帧像素", async () => {
    const { runner, calls } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    //: 800×600 放进短边 300:缩一半 → 400×300。
    const shot = await driver.captureWindow(7, { budget: { longEdge: 1280, shortEdge: 300 }, ocr: true });
    expect(calls.find(([file, args]) => file === "sips" && args[0] === "-z")?.[1].slice(0, 3)).toEqual(["-z", "300", "400"]);
    expect(shot).toMatchObject({ width: 400, height: 300 });
    expect(shot.ocr.lines).toEqual([{ text: "Save", confidence: 1, x: 50, y: 25, width: 100, height: 20 }]);
    expect(shot).not.toHaveProperty("full");
    const capture = await driver.captureFor(shot.captureId);
    expect(capture.scale).toBe(0.5);
  });

  it("accessibilityTree 原样交回 AX 元素(frame 是屏幕点,带能不能按 / 写 / 插字)", async () => {
    const { runner } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    await expect(driver.accessibilityTree(42)).resolves.toEqual([
      { path: "0.1", role: "AXButton", title: "Save", press: true, frame: { x: 10, y: 20, width: 100, height: 40 } },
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
    await expect(driver.axAct(42, { action: "menu", path: ["File"] })).rejects.toMatchObject({ code: "desktop_protected_app" });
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
    //: 被全屏应用挤到别的空间:框没变，帧照样作数(按位置的步骤接管时会切过去)。
    current = { ...FINDER, onscreen: false };
    await expect(driver.captureFor(captureId)).resolves.toMatchObject({ windowNumber: 7 });
    const gone = new DesktopDriverMac({ binaryPath: "/fake/tool", runner: windowsRunner(base, () => []) });
    await expect(gone.captureFor(captureId)).rejects.toMatchObject({ code: "desktop_stale_capture" });
    await expect(driver.captureFor("nope")).rejects.toMatchObject({ code: "desktop_stale_capture" });
  });

  it("axAct 把 pid 并进请求交给 Swift;它报的错带 code,上层据此决定退不退到接管", async () => {
    const { runner, performInputs } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const target = { path: "0.1", expected: { role: "AXButton", title: "Save", identifier: "" } };
    await expect(driver.axAct(42, { action: "press", ...target })).resolves.toMatchObject({ ok: true, via: "ax" });
    expect(performInputs[0]).toEqual({ pid: 42, action: "press", ...target });
    await expect(driver.axAct(42, { action: "insert_text", ...target, text: "a" })).rejects.toMatchObject({ code: "ax_no_effect", message: "value unchanged" });
  });

  it("接管前后:frontState 记下前台与指针,restore 原样交回去", async () => {
    const { runner, performInputs } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const state = await driver.frontState();
    expect(state).toEqual({ pid: 500, x: 3, y: 4 });
    await driver.restore(state);
    expect(performInputs).toEqual([state]);
    expect(driver.capabilities()).toEqual({ delivery: ["ax", "takeover"], text: ["ax", "keys", "unicode", "paste"] });
  });

  it("isAppWindow:当前空间里的普通窗口;别的空间里的要有标题(屏外无标题的多是辅助窗口)", () => {
    expect(isAppWindow(FINDER)).toBe(true);
    expect(isAppWindow({ ...FINDER, onscreen: false })).toBe(true);
    expect(isAppWindow({ ...FINDER, onscreen: false, title: "" })).toBe(false);
    expect(isAppWindow({ ...FINDER, layer: 20 })).toBe(false);
    expect(isAppWindow({ ...FINDER, width: 30 })).toBe(false);
    expect(isAppWindow({ ...FINDER, alpha: 0 })).toBe(false);
  });

  it("perform 把请求原样交给 Swift 工具", async () => {
    const { runner, performInputs } = harness();
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner });
    const request = { action: "key", pid: 42, point: { x: 5, y: 6 }, key: "s", modifiers: ["cmd"], clickTarget: false };
    await expect(driver.perform(request)).resolves.toMatchObject({ ok: true, action: "key" });
    expect(performInputs).toEqual([request]);
  });

  it("launch 用 open -g -a 在后台开(不抢前台),可带一个文件或网址", async () => {
    const calls: string[][] = [];
    const driver = new DesktopDriverMac({ binaryPath: "/fake/tool", runner: async (file: string, args: string[]) => { calls.push([file, ...args]); return { stdout: "", stderr: "" }; } });
    await driver.launch("Notes");
    await driver.launch("Safari", "https://example.com");
    expect(calls).toEqual([["open", "-g", "-a", "Notes"], ["open", "-g", "-a", "Safari", "https://example.com"]]);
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
