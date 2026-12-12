/**
 * ComputerSession(ADR 0123 P1):三个动词压在两个驱动之上。
 *
 * 驱动用替身 —— 这里钉的是「一帧」的合成与落点换算:
 *   · 截图、控件树、OCR 在同一套像素里，同一个 frame_id;
 *   · 一步的落点(像素 / ref / 一行 OCR 文字)换算到驱动要的坐标，每一步之前复核帧;
 *   · 失败即停，做完再拍一帧;open 单独一步、先开后拍。
 */
import { describe, expect, it, vi } from "vitest";

import { ComputerSession, MAX_FRAME_EDGE } from "./computerSession.cjs";

const NOTES = { id: 9, pid: 77, owner: "Notes", title: "Shopping", x: 100, y: 50, width: 400, height: 300, layer: 0, onscreen: true };

function fakeDesktop(overrides: Record<string, unknown> = {}) {
  const capture = { windowNumber: 9, pid: 77, owner: "Notes", x: 100, y: 50, width: 400, height: 300, imageWidth: 800, imageHeight: 600, scale: 2 };
  const desktop = {
    windows: vi.fn(async () => [NOTES, { ...NOTES, id: 1, pid: 1, owner: "Dock", layer: 20 }]),
    captureWindow: vi.fn(async () => ({ image: "notes-png", width: 800, height: 600, captureId: "cap-1", owner: "Notes", pid: 77, title: "Shopping" })),
    captureFor: vi.fn(async () => capture),
    capturePoint: vi.fn((c: typeof capture, x: number, y: number) => {
      if (x >= c.imageWidth || y >= c.imageHeight) throw Object.assign(new Error("outside"), { code: "desktop_coordinate_invalid" });
      return { x: c.x + x / c.scale, y: c.y + y / c.scale };
    }),
    permissions: vi.fn(async () => ({ accessibility: true, screen: true })),
    accessibilityTree: vi.fn(async () => [
      { path: "0", role: "AXWindow", title: "", frame: { x: 100, y: 50, width: 400, height: 300 } },
      { path: "0.1", role: "AXButton", title: "Save", frame: { x: 110, y: 60, width: 50, height: 20 } },
      { path: "0.2", role: "AXGroup", title: "", frame: { x: 0, y: 0, width: 10, height: 10 } },
    ]),
    currentElement: vi.fn(async () => ({ x: 135, y: 70 })),
    ocrImage: vi.fn(async () => ({ text: "", lines: [{ text: "Milk", confidence: 1, x: 200, y: 100, width: 40, height: 20 }] })),
    perform: vi.fn(async (request: { point: { x: number; y: number } }) => ({ ok: true, point: request.point })),
    launch: vi.fn(async (app: string) => ({ app })),
    captureWindowImage: vi.fn(async () => ({ image: "small", width: 640, height: 480 })),
    ...overrides,
  };
  return desktop;
}

function fakeOwnWindow() {
  return {
    observe: vi.fn(async () => ({
      image: "mosael-png", width: 1000, height: 700, cssPerPixel: 2,
      elements: [{ role: "button", name: "生成", x: 200, y: 100, width: 80, height: 40, disabled: false, token: "snap:0" }],
    })),
    resolveElement: vi.fn(async () => ({ x: 240, y: 120 })),
    act: vi.fn(async () => ({})),
    verifyText: vi.fn(async () => ({ ok: true })),
  };
}

function session(options: { desktop?: ReturnType<typeof fakeDesktop> | null } = {}) {
  const desktop = options.desktop === undefined ? fakeDesktop() : options.desktop;
  const ownWindow = fakeOwnWindow();
  const clipboard = { text: "", readText() { return this.text; }, writeText(text: string) { this.text = text; } };
  const guarded = vi.fn((fn: () => unknown) => fn());
  const showPointer = vi.fn();
  const computer = new ComputerSession({ ownWindow, desktop, clipboard, guarded, showPointer, ownPid: 4242 });
  return { computer, desktop, ownWindow, clipboard, guarded, showPointer };
}

describe("apps", () => {
  it("Mosael 排第一;别的应用按 pid 聚合窗口，标出受保护的，跳过非普通层", async () => {
    const desktop = fakeDesktop({
      windows: vi.fn(async () => [NOTES, { ...NOTES, id: 3, pid: 5, owner: "1Password" }, { ...NOTES, id: 4, pid: 4242, owner: "Mosael" }, { ...NOTES, id: 1, layer: 20 }]),
    });
    const { computer } = session({ desktop });
    const { apps } = await computer.apps();
    expect(apps.map((one: { app: string }) => one.app)).toEqual(["Mosael", "Notes", "1Password"]);
    expect(apps[0]).toMatchObject({ target: "mosael" });
    expect(apps[1]).toMatchObject({ pid: 77, protected: false, windows: [{ window_id: 9, title: "Shopping" }] });
    expect(apps[2]).toMatchObject({ protected: true });
  });

  it("不是 macOS(没有桌面驱动)时只有 Mosael", async () => {
    const { computer } = session({ desktop: null });
    await expect(computer.apps()).resolves.toEqual({ apps: [expect.objectContaining({ target: "mosael" })] });
  });
});

describe("observe:一帧 = 截图 + 控件树 + OCR,同一套像素", () => {
  it("别的应用:AX 屏幕点换算成帧像素，只留有内容的节点，按长边上限拍", async () => {
    const { computer, desktop } = session();
    const frame = await computer.observe({ app: "notes" });
    expect(desktop.captureWindow).toHaveBeenCalledWith(9, { maxDimension: MAX_FRAME_EDGE });
    expect(frame).toMatchObject({ frame_id: expect.any(String), width: 800, height: 600, image: "notes-png", target: { app: "Notes", window_id: 9 } });
    //: (110-100)*2 = 20,(60-50)*2 = 20;空标题的普通分组被滤掉。
    expect(frame.tree).toEqual([{ ref: "e1", role: "Button", name: "Save", x: 20, y: 20, width: 100, height: 40 }]);
    expect(frame.ocr).toEqual([expect.objectContaining({ text: "Milk" })]);
    expect(JSON.stringify(frame)).not.toMatch(/captureId|cap-1|"path"/);
  });

  it("include 只决定交回什么;缺辅助功能权限时控件树为空、写进 notes,不弹窗", async () => {
    const desktop = fakeDesktop({ permissions: vi.fn(async () => ({ accessibility: false, screen: true })) });
    const { computer } = session({ desktop });
    const frame = await computer.observe({ window_id: 9 }, ["tree"]);
    expect(frame.image).toBeUndefined();
    expect(frame.ocr).toBeUndefined();
    expect(frame.tree).toEqual([]);
    expect(frame.notes[0]).toMatch(/Accessibility/);
    expect(desktop.accessibilityTree).not.toHaveBeenCalled();
  });

  it("Mosael:DOM 元素的 CSS 坐标除以 cssPerPixel 成为帧像素", async () => {
    const { computer, ownWindow } = session();
    const frame = await computer.observe("mosael");
    expect(ownWindow.observe).toHaveBeenCalledWith({ maxEdge: MAX_FRAME_EDGE });
    expect(frame.tree).toEqual([{ ref: "e1", role: "button", name: "生成", disabled: false, x: 100, y: 50, width: 40, height: 20 }]);
  });

  it("应用没有可见窗口时说清楚该怎么办", async () => {
    const { computer } = session();
    await expect(computer.observe({ app: "Safari" })).rejects.toMatchObject({ code: "computer_app_not_visible" });
  });
});

describe("act:在一帧上按顺序做，失败即停，做完再拍", () => {
  it("像素、ref、OCR 文字三种落点都换算成屏幕点再交给驱动", async () => {
    const { computer, desktop, showPointer } = session();
    const { frame_id } = await computer.observe({ app: "Notes" });
    const result = await computer.act({ app: "Notes" }, frame_id, [
      { do: "click", x: 40, y: 20 },
      { do: "click", ref: "e1" },
      { do: "click", text: "milk" },
      { do: "type", text: "eggs" },
    ]);
    expect(result.completed).toBe(true);
    const points = desktop.perform.mock.calls.map(([request]) => (request as { point: unknown }).point);
    expect(points.slice(0, 3)).toEqual([{ x: 120, y: 60 }, { x: 135, y: 70 }, { x: 210, y: 105 }]);
    expect(desktop.perform.mock.calls[3][0]).toMatchObject({ action: "type", text: "eggs", clickTarget: false });
    expect(desktop.currentElement).toHaveBeenCalledWith(77, expect.objectContaining({ path: "0.1" }));
    expect(showPointer).toHaveBeenCalledTimes(4);
    expect(result.frame).toMatchObject({ frame_id: expect.any(String) });
    expect(result.frame.frame_id).not.toBe(frame_id);
  });

  it("每一步都过守卫、都复核帧;某一步失败就停，后面的不做", async () => {
    const { computer, desktop, guarded } = session();
    const { frame_id } = await computer.observe({ app: "Notes" });
    desktop.captureFor.mockClear();
    const result = await computer.act({ app: "Notes" }, frame_id, [
      { do: "click", x: 10, y: 10 },
      { do: "click", x: 900, y: 10 },
      { do: "press", key: "Return" },
    ]);
    expect(result.completed).toBe(false);
    expect(result.steps).toEqual([
      expect.objectContaining({ index: 0, ok: true }),
      expect.objectContaining({ index: 1, ok: false, code: "desktop_coordinate_invalid" }),
    ]);
    expect(desktop.perform).toHaveBeenCalledTimes(1);
    expect(guarded).toHaveBeenCalledTimes(2);
    //: 两步各复核一次，再加动作后拍新帧的那一次。
    expect(desktop.captureFor).toHaveBeenCalledTimes(3);
  });

  it("OCR 文字对不上一行、或对上好几行，都拒绝，不猜", async () => {
    const desktop = fakeDesktop({
      ocrImage: vi.fn(async () => ({ text: "", lines: [{ text: "Save", x: 0, y: 0, width: 10, height: 10 }, { text: "Save as…", x: 0, y: 40, width: 10, height: 10 }, { text: "Save all", x: 0, y: 80, width: 10, height: 10 }] })),
    });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    //: 完全相同的一行优先 —— "Save" 不算歧义。
    expect((await computer.act({ app: "Notes" }, frame_id, [{ do: "click", text: "save" }])).completed).toBe(true);
    const ambiguous = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", text: "save a" }]);
    expect(ambiguous.steps[0]).toMatchObject({ ok: false, code: "computer_text_ambiguous" });
    const missing = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", text: "Delete" }]);
    expect(missing.steps[0]).toMatchObject({ ok: false, code: "computer_text_not_found" });
  });

  it("没拍 OCR 的帧不能按文字点", async () => {
    const { computer } = session();
    const { frame_id } = await computer.observe({ app: "Notes" }, ["screenshot"]);
    const result = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", text: "Milk" }]);
    expect(result.steps[0]).toMatchObject({ ok: false, code: "computer_text_needs_ocr" });
  });

  it("帧过期 / 不认识 / 属于别的窗口，一步都不做", async () => {
    const { computer, desktop } = session();
    await expect(computer.act({ app: "Notes" }, "00000000-0000-0000-0000-000000000000", [{ do: "click", x: 1, y: 1 }]))
      .rejects.toMatchObject({ code: "computer_stale_frame" });
    const { frame_id } = await computer.observe("mosael");
    await expect(computer.act({ app: "Notes" }, frame_id, [{ do: "click", x: 1, y: 1 }]))
      .rejects.toMatchObject({ code: "computer_frame_mismatch" });
    expect(desktop.perform).not.toHaveBeenCalled();
  });

  it("Mosael:帧像素乘 cssPerPixel 交给驱动;ref 经驱动重读 DOM", async () => {
    const { computer, ownWindow } = session();
    const { frame_id } = await computer.observe("mosael");
    await computer.act("mosael", frame_id, [
      { do: "click", x: 10, y: 20 },
      { do: "click", ref: "e1" },
      { do: "drag", from: { x: 1, y: 2 }, to: { ref: "e1" } },
    ]);
    expect(ownWindow.act.mock.calls[0][0]).toMatchObject({ kind: "click", x: 20, y: 40 });
    expect(ownWindow.resolveElement).toHaveBeenCalledWith("snap:0");
    expect(ownWindow.act.mock.calls[1][0]).toMatchObject({ kind: "click", x: 240, y: 120 });
    expect(ownWindow.act.mock.calls[2][0]).toMatchObject({ kind: "drag", fromX: 2, fromY: 4, toX: 240, toY: 120 });
  });

  it("剪贴板与等待也是步骤;replay 时前后各拍一张小图", async () => {
    const { computer, clipboard, desktop } = session();
    const { frame_id } = await computer.observe({ app: "Notes" });
    const result = await computer.act({ app: "Notes" }, frame_id, [
      { do: "clipboard_write", text: "hello" },
      { do: "clipboard_read" },
      { do: "wait", ms: 1 },
    ], { replay: true });
    expect(clipboard.text).toBe("hello");
    expect(result.steps[1]).toMatchObject({ text: "hello" });
    expect(result.replay).toEqual({ at: expect.any(String), before: { image: "small", width: 640, height: 480 }, after: { image: "small", width: 640, height: 480 } });
    expect(desktop.captureWindowImage).toHaveBeenCalledWith(9, 1280);
  });

  it("verify 先读控件树，树里没有再拍一张做 OCR", async () => {
    const { computer, desktop } = session();
    const { frame_id } = await computer.observe({ app: "Notes" });
    expect((await computer.act({ app: "Notes" }, frame_id, [{ do: "verify", text: "Save" }])).completed).toBe(true);
    const ocrBefore = desktop.ocrImage.mock.calls.length;
    expect((await computer.act({ app: "Notes" }, frame_id, [{ do: "verify", text: "Milk" }])).completed).toBe(true);
    expect(desktop.ocrImage.mock.calls.length).toBeGreaterThan(ocrBefore);
    const absent = await computer.act({ app: "Notes" }, frame_id, [{ do: "verify", text: "Save", absent: true }]);
    expect(absent.steps[0]).toMatchObject({ ok: false, code: "computer_verify_failed" });
  });
});

describe("open:单独一步，先开后拍", () => {
  it("应用还没有窗口也能开;开完等窗口出现再拍第一帧", async () => {
    let launched = false;
    const desktop = fakeDesktop({
      windows: vi.fn(async () => (launched ? [NOTES] : [])),
      launch: vi.fn(async (app: string) => { launched = true; return { app }; }),
    });
    const { computer } = session({ desktop });
    const result = await computer.act({ app: "Notes" }, "", [{ do: "open", path_or_url: "" }]);
    expect(desktop.launch).toHaveBeenCalledWith("Notes", "");
    expect(result).toMatchObject({ completed: true, steps: [{ do: "open", ok: true }], frame: { frame_id: expect.any(String) } });
  });

  it("不能和别的步骤混在一次里;Mosael 不需要开", async () => {
    const { computer } = session();
    await expect(computer.act({ app: "Notes" }, "", [{ do: "open" }, { do: "click", x: 1, y: 1 }]))
      .rejects.toMatchObject({ code: "computer_steps_invalid" });
    await expect(computer.act("mosael", "", [{ do: "open" }])).rejects.toMatchObject({ code: "computer_open_mosael" });
  });
});
