import { describe, expect, it, vi } from "vitest";

import { OwnWindowDriver } from "./ownWindowDriver.cjs";

type FakeImage = { isEmpty: () => boolean; getSize: () => { width: number; height: number }; toPNG: () => Buffer };
type FakeWindow = {
  webContents: {
    capturePage: ReturnType<typeof vi.fn>;
    sendInputEvent: ReturnType<typeof vi.fn>;
    insertText: ReturnType<typeof vi.fn>;
    focus: ReturnType<typeof vi.fn>;
    getSize: () => [number, number];
    executeJavaScript?: ReturnType<typeof vi.fn>;
  };
  focus: ReturnType<typeof vi.fn>;
  isDestroyed: () => boolean;
  isMinimized: () => boolean;
};

function fakeWindow(): FakeWindow {
  const image: FakeImage = {
    isEmpty: () => false,
    getSize: () => ({ width: 800, height: 600 }),
    toPNG: () => Buffer.from("png"),
  };
  return {
    webContents: {
      capturePage: vi.fn(async () => image),
      sendInputEvent: vi.fn(),
      insertText: vi.fn(),
      focus: vi.fn(),
      getSize: () => [800, 600],
    },
    focus: vi.fn(),
    isDestroyed: () => false,
    isMinimized: () => false,
  };
}

/** 让 executeJavaScript 对「列元素」回 rows,对别的脚本(落点检查等)回 false。 */
function withElements(win: FakeWindow, rows: Array<Record<string, unknown>>) {
  win.webContents.executeJavaScript = vi.fn(async (script: string) => (script.includes("querySelectorAll") ? rows : false));
}

describe("OwnWindowDriver:Mosael 自己的窗口", () => {
  it("observe 返回主窗口的图;没有可操作元素时 elements 为空", async () => {
    const driver = new OwnWindowDriver(() => fakeWindow());
    const shot = await driver.observe();
    expect(shot).toMatchObject({ width: 800, height: 600, cssPerPixel: 1, elements: [], meta: { window: "main" } });
    expect(shot.image).toBe(Buffer.from("png").toString("base64"));
  });

  it("observe 给出可操作元素的 CSS 坐标清单，每个元素带一个 token", async () => {
    const win = fakeWindow();
    withElements(win, [
      { role: "button", name: "保存", x: 10, y: 20, width: 80, height: 30, disabled: false },
      { role: "input", name: "搜索", x: 100, y: 20, width: 200, height: 30, disabled: false },
    ]);
    const shot = await new OwnWindowDriver(() => win).observe();
    expect(shot.elements).toHaveLength(2);
    expect(shot.elements[0]).toMatchObject({ role: "button", name: "保存", x: 10, y: 20, token: expect.stringMatching(/:0$/) });
  });

  it("放不进帧预算时缩图，并报出「一个图像素 = 多少 CSS 像素」", async () => {
    const win = fakeWindow();
    const resized = { isEmpty: () => false, getSize: () => ({ width: 400, height: 300 }), toPNG: () => Buffer.from("small"), resize: vi.fn() };
    const image = { isEmpty: () => false, getSize: () => ({ width: 800, height: 600 }), toPNG: () => Buffer.from("png"), resize: vi.fn(() => resized) };
    win.webContents.capturePage = vi.fn(async () => image);
    const shot = await new OwnWindowDriver(() => win).observe({ budget: { longEdge: 400, shortEdge: 400 } });
    expect(image.resize).toHaveBeenCalledWith({ width: 400, height: 300, quality: "best" });
    expect(shot).toMatchObject({ width: 400, height: 300, cssPerPixel: 2 });
  });

  it("resolveElement 重读 DOM 找回同一个元素的中心;元素变了就拒", async () => {
    const win = fakeWindow();
    const rows = [{ role: "button", name: "保存", x: 100, y: 200, width: 80, height: 40, disabled: false }];
    withElements(win, rows);
    const driver = new OwnWindowDriver(() => win);
    const token = (await driver.observe()).elements[0].token;
    await expect(driver.resolveElement(token)).resolves.toMatchObject({ x: 140, y: 220, name: "保存" });
    //: 快照没过期就能反复用 —— 一串步骤里同一个元素可能被点两次。
    await expect(driver.resolveElement(token)).resolves.toMatchObject({ x: 140, y: 220 });
    rows[0] = { ...rows[0], name: "删除" };
    await expect(driver.resolveElement(token)).rejects.toThrow(/changed or disappeared/);
    await expect(driver.resolveElement("garbage")).rejects.toThrow(/invalid/);
  });

  it("waitForText 重读 DOM 直到文字出现或超时", async () => {
    const win = fakeWindow();
    let calls = 0;
    win.webContents.executeJavaScript = vi.fn(async () => {
      calls += 1;
      return calls >= 2;
    });
    const result = await new OwnWindowDriver(() => win).waitForText("保存", 500);
    expect(result.found).toBe(true);
    expect(calls).toBe(2);
  });

  it("verifyText 立即判断文字存在 / 不存在", async () => {
    const win = fakeWindow();
    win.webContents.executeJavaScript = vi.fn(async () => true);
    const driver = new OwnWindowDriver(() => win);
    expect(await driver.verifyText("保存")).toMatchObject({ ok: true, reason: "found" });
    expect(await driver.verifyText("保存", true)).toMatchObject({ ok: false, reason: "found" });
    win.webContents.executeJavaScript = vi.fn(async () => false);
    expect(await driver.verifyText("保存", true)).toMatchObject({ ok: true, reason: "absent" });
  });

  it("act 只收 CSS 坐标:click / type / scroll / key / drag 各走各的实现", async () => {
    const win = fakeWindow();
    const driver = new OwnWindowDriver(() => win);
    expect(await driver.act({ kind: "click", x: 10, y: 20, button: "left", clickCount: 1 }))
      .toEqual({ x: 10, y: 20, button: "left", clickCount: 1, modifiers: [] });
    expect(await driver.act({ kind: "type", typing: [{ text: "h", delayMs: 0 }, { text: "i", delayMs: 0 }] })).toEqual({ typed: 2 });
    expect(win.webContents.insertText).toHaveBeenLastCalledWith("i");
    const scrolled = await driver.act({ kind: "scroll", dy: 0, dx: 2, x: 10, y: 20 });
    expect(scrolled.dx).toBe(2);
    const pressed = await driver.act({ kind: "key", key: "Enter", modifiers: ["cmd"] });
    expect(pressed).toMatchObject({ key: "Enter", modifiers: ["cmd"], keyCode: "Enter", holdMs: 0 });
    expect(win.webContents.sendInputEvent).toHaveBeenLastCalledWith({ type: "keyUp", keyCode: "Enter", modifiers: ["command"] });
    const dragged = await driver.act({ kind: "drag", fromX: 10, fromY: 20, toX: 100, toY: 200, durationMs: 200 });
    expect(dragged).toMatchObject({ fromX: 10, fromY: 20, toX: 100, toY: 200 });
    expect(win.webContents.sendInputEvent).toHaveBeenLastCalledWith({ type: "mouseUp", x: 100, y: 200, button: "left", clickCount: 1 });
  });

  it("CSS 坐标换成屏幕点(窗口内容原点 + CSS 坐标),给代理指针用;没有窗口就是 null", async () => {
    const win = { ...fakeWindow(), getContentBounds: () => ({ x: 1000, y: 200, width: 800, height: 600 }) };
    expect(await new OwnWindowDriver(() => win).screenPoint({ x: 120, y: 80 })).toEqual({ x: 1120, y: 280 });
    expect(await new OwnWindowDriver(() => null).screenPoint({ x: 1, y: 1 })).toBeNull();
  });

  it("未知动作直接拒", async () => {
    const driver = new OwnWindowDriver(() => fakeWindow());
    await expect(driver.act({ kind: "evaluate" })).rejects.toThrow(/Unknown computer-use action/);
  });
});
