/**
 * ComputerSession(ADR 0123 P1 / P3):三个动词压在两个驱动之上。
 *
 * 驱动用替身 —— 这里钉的是「一帧」的合成、落点换算与投递方式:
 *   · 截图、控件树、OCR 在同一套像素里，同一个 frame_id;帧按预算拍,OCR 由驱动在原尺寸上做;
 *   · ref 跨帧稳定，执行时按身份找回控件，挪了照样点得中;
 *   · 别的应用上能走 AX 的走 AX(后台),其余接管 —— 一次 act 只记一次前台、结束一律还回去;
 *   · `type` 的输入方式按接收者挑;失败即停，做完再拍一帧;open 单独一步、后台开。
 */
import { describe, expect, it, vi } from "vitest";

import { ComputerSession } from "./computerSession.cjs";
import { FRAME_BUDGET, REPLAY_BUDGET } from "./frameBudget.cjs";

const NOTES = { id: 9, pid: 77, owner: "Notes", title: "Shopping", x: 100, y: 50, width: 400, height: 300, layer: 0, onscreen: true };

type AxNode = Record<string, unknown> & { path: string; role: string; title: string; frame: { x: number; y: number; width: number; height: number } };

const NOTES_TREE: AxNode[] = [
  { path: "0", role: "AXWindow", title: "", frame: { x: 100, y: 50, width: 400, height: 300 } },
  { path: "0.1", role: "AXButton", title: "Save", frame: { x: 110, y: 60, width: 50, height: 20 } },
  { path: "0.2", role: "AXGroup", title: "", frame: { x: 0, y: 0, width: 10, height: 10 } },
];

function fakeDesktop(overrides: Record<string, unknown> = {}) {
  const capture = { windowNumber: 9, pid: 77, owner: "Notes", x: 100, y: 50, width: 400, height: 300, imageWidth: 800, imageHeight: 600, scale: 2 };
  const desktop: Record<string, ReturnType<typeof vi.fn>> = {
    windows: vi.fn(async () => [NOTES, { ...NOTES, id: 1, pid: 1, owner: "Dock", layer: 20 }]),
    ocrImage: vi.fn(async () => ({ text: "", lines: [{ text: "Milk", confidence: 1, x: 200, y: 100, width: 40, height: 20 }] })),
    captureFor: vi.fn(async () => capture),
    capturePoint: vi.fn((c: typeof capture, x: number, y: number) => {
      if (x >= c.imageWidth || y >= c.imageHeight) throw Object.assign(new Error("outside"), { code: "desktop_coordinate_invalid" });
      return { x: c.x + x / c.scale, y: c.y + y / c.scale };
    }),
    permissions: vi.fn(async () => ({ accessibility: true, screen: true })),
    accessibilityTree: vi.fn(async () => NOTES_TREE),
    axAct: vi.fn(async () => ({ ok: true, via: "ax" })),
    frontState: vi.fn(async () => ({ pid: 500, x: 10, y: 20 })),
    restore: vi.fn(async () => ({ ok: true })),
    perform: vi.fn(async (request: { point: { x: number; y: number } }) => ({ ok: true, point: request.point })),
    launch: vi.fn(async (app: string) => ({ app })),
    captureWindowImage: vi.fn(async () => ({ image: "small", width: 640, height: 480 })),
    ...overrides,
  };
  //: 驱动的 OCR 在原尺寸那张上做、框换算到帧像素;替身直接借 ocrImage 的结果。
  desktop.captureWindow ??= vi.fn(async (_id: number, { ocr = false }: { ocr?: boolean } = {}) => ({
    image: "notes-png", width: 800, height: 600, captureId: "cap-1", owner: "Notes", pid: 77, title: "Shopping",
    ...(ocr ? { ocr: await desktop.ocrImage("full") } : {}),
  }));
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
    screenPoint: vi.fn(async ({ x, y }: { x: number; y: number }) => ({ x: 1000 + x, y: 200 + y })),
  };
}

function session(options: { desktop?: ReturnType<typeof fakeDesktop> | null } = {}) {
  const desktop = options.desktop === undefined ? fakeDesktop() : options.desktop;
  const ownWindow = fakeOwnWindow();
  const clipboard = { text: "", readText() { return this.text; }, writeText(text: string) { this.text = text; } };
  const guarded = vi.fn((fn: () => unknown) => fn());
  //: 代理指针替身：记下每一次滑动与打字状态，和驱动的调用排在同一条时间线上。
  const timeline: string[] = [];
  const pointer = {
    moveTo: vi.fn(async (point: { x: number; y: number }) => { timeline.push(`move ${point.x},${point.y}`); }),
    typing: vi.fn(async (active: boolean) => { timeline.push(active ? "typing" : "typed"); }),
    linger: vi.fn(() => { timeline.push("linger"); }),
  };
  const computer = new ComputerSession({ ownWindow, desktop, clipboard, guarded, pointer, ownPid: 4242 });
  return { computer, desktop: desktop as ReturnType<typeof fakeDesktop>, ownWindow, clipboard, guarded, pointer, timeline };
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
  it("别的应用:按帧预算拍、OCR 交给驱动;AX 屏幕点换算成帧像素，只留有内容的节点", async () => {
    const { computer, desktop } = session();
    const frame = await computer.observe({ app: "notes" });
    expect(desktop.captureWindow).toHaveBeenCalledWith(9, { budget: FRAME_BUDGET, ocr: true });
    expect(frame).toMatchObject({ frame_id: expect.any(String), width: 800, height: 600, image: "notes-png", target: { app: "Notes", window_id: 9 } });
    //: (110-100)*2 = 20,(60-50)*2 = 20;空标题的普通分组被滤掉。
    expect(frame.tree).toEqual([{ ref: "e1", role: "Button", name: "Save", x: 20, y: 20, width: 100, height: 40 }]);
    expect(frame.ocr).toEqual([expect.objectContaining({ text: "Milk" })]);
    expect(JSON.stringify(frame)).not.toMatch(/captureId|cap-1|"path"|identity/);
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

  it("OCR 失败不拖垮这一帧，原因写进 notes", async () => {
    const desktop = fakeDesktop({
      captureWindow: vi.fn(async () => ({ image: "notes-png", width: 800, height: 600, captureId: "cap-1", owner: "Notes", pid: 77, title: "Shopping", ocr: { error: "Vision unavailable" } })),
    });
    const { computer } = session({ desktop });
    const frame = await computer.observe({ app: "Notes" });
    expect(frame.ocr).toEqual([]);
    expect(frame.notes).toContain("OCR failed: Vision unavailable");
  });

  it("Mosael:按帧预算拍;DOM 元素的 CSS 坐标除以 cssPerPixel 成为帧像素", async () => {
    const { computer, ownWindow } = session();
    const frame = await computer.observe("mosael");
    expect(ownWindow.observe).toHaveBeenCalledWith({ budget: FRAME_BUDGET });
    expect(frame.tree).toEqual([{ ref: "e1", role: "button", name: "生成", disabled: false, x: 100, y: 50, width: 40, height: 20 }]);
  });

  it("应用没有可见窗口时说清楚该怎么办", async () => {
    const { computer } = session();
    await expect(computer.observe({ app: "Safari" })).rejects.toMatchObject({ code: "computer_app_not_visible" });
  });
});

describe("ref 跨帧稳定", () => {
  it("同一个控件在后面的帧里还是同一个 ref;新冒出来的控件拿新号，不顶替旧号", async () => {
    let tree = NOTES_TREE;
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => tree) });
    const { computer } = session({ desktop });
    const first = await computer.observe({ app: "Notes" });
    tree = [
      NOTES_TREE[0],
      { path: "0.1", role: "AXTextField", title: "Search", frame: { x: 110, y: 90, width: 120, height: 20 } },
      { ...NOTES_TREE[1], path: "0.2", frame: { x: 110, y: 120, width: 50, height: 20 } },
    ];
    const second = await computer.observe({ app: "Notes" });
    expect(first.tree.map((row: { ref: string; name: string }) => [row.ref, row.name])).toEqual([["e1", "Save"]]);
    expect(second.tree.map((row: { ref: string; name: string }) => [row.ref, row.name])).toEqual([["e2", "Search"], ["e1", "Save"]]);
  });

  it("有 AXIdentifier 的按它认 —— 改了标题还是同一个", async () => {
    let title = "Save";
    const desktop = fakeDesktop({
      accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...NOTES_TREE[1], title, identifier: "save-button" }]),
    });
    const { computer } = session({ desktop });
    const first = await computer.observe({ app: "Notes" });
    title = "Saved";
    const second = await computer.observe({ app: "Notes" });
    expect(second.tree[0]).toMatchObject({ ref: first.tree[0].ref, name: "Saved" });
  });

  it("执行时按身份找回控件、用它现在的位置;控件没了就拒，不猜", async () => {
    let tree: AxNode[] = NOTES_TREE;
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => tree) });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    tree = [NOTES_TREE[0], { ...NOTES_TREE[1], frame: { x: 300, y: 200, width: 50, height: 20 } }];
    await computer.act({ app: "Notes" }, frame_id, [{ do: "hover", ref: "e1" }]);
    expect(desktop.perform.mock.calls[0][0]).toMatchObject({ action: "hover", point: { x: 325, y: 210 } });
    tree = [NOTES_TREE[0]];
    const gone = await computer.act({ app: "Notes" }, frame_id, [{ do: "hover", ref: "e1" }]);
    expect(gone.steps[0]).toMatchObject({ ok: false, code: "computer_stale_element" });
    expect(gone.steps[0].error).toMatch(/e1 \(Save Button\)/);
  });
});

describe("别的空间里的窗口(全屏应用把它挤过去了)", () => {
  const ELSEWHERE = { ...NOTES, onscreen: false };

  it("列得出来、标 visible: false;按应用名找时当前空间里的优先", async () => {
    const desktop = fakeDesktop({ windows: vi.fn(async () => [{ ...ELSEWHERE, id: 8, title: "Other" }, NOTES]) });
    const { computer } = session({ desktop });
    const { apps } = await computer.apps();
    expect(apps[1].windows).toEqual([
      expect.objectContaining({ window_id: 8, visible: false }),
      expect.objectContaining({ window_id: 9, visible: true }),
    ]);
    expect((await computer.observe({ app: "Notes" })).target).toMatchObject({ window_id: 9 });
  });

  it("拍得到、有 OCR,但树里没有这个窗口 —— 控件树为空，notes 说清楚怎么做", async () => {
    const desktop = fakeDesktop({
      windows: vi.fn(async () => [ELSEWHERE]),
      accessibilityTree: vi.fn(async () => [{ path: "1", role: "AXWindow", title: "Here", frame: { x: 0, y: 0, width: 300, height: 200 } }]),
    });
    const { computer } = session({ desktop });
    const frame = await computer.observe({ app: "Notes" });
    expect(frame).toMatchObject({ image: "notes-png", tree: [], ocr: [expect.objectContaining({ text: "Milk" })] });
    expect(frame.notes.join(" ")).toMatch(/another Space/);
  });
});

describe("控件树只取目标窗口自己的那一支", () => {
  it("同一个应用叠在同一处的别的窗口，它的控件不进这一帧，verify 也不算它", async () => {
    const desktop = fakeDesktop({
      accessibilityTree: vi.fn(async () => [
        ...NOTES_TREE,
        { path: "1", role: "AXWindow", title: "Other", frame: { x: 120, y: 60, width: 300, height: 200 } },
        { path: "1.0", role: "AXButton", title: "Delete", frame: { x: 130, y: 70, width: 50, height: 20 } },
      ]),
      ocrImage: vi.fn(async () => ({ text: "", lines: [] })),
    });
    const { computer } = session({ desktop });
    const frame = await computer.observe({ app: "Notes" });
    expect(frame.tree.map((row: { name: string }) => row.name)).toEqual(["Save"]);
    const result = await computer.act({ app: "Notes" }, frame.frame_id, [{ do: "verify", text: "Delete", absent: true }]);
    expect(result.completed).toBe(true);
  });
});

describe("act:别的应用上，能走 AX 的走 AX,其余接管", () => {
  it("按 ref 单击一个能 AXPress 的控件 → 后台按下，不接管", async () => {
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...NOTES_TREE[1], press: true }]) });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    const result = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", ref: "e1" }]);
    expect(result).toMatchObject({ completed: true, takeover: false, steps: [{ ok: true, via: "ax" }] });
    expect(desktop.axAct).toHaveBeenCalledWith(77, { action: "press", path: "0.1", expected: { role: "AXButton", title: "Save", identifier: "" } });
    expect(desktop.frontState).not.toHaveBeenCalled();
    expect(desktop.perform).not.toHaveBeenCalled();
  });

  it("应用拒了 AX 动作 → 退到接管、结果里写明;元素被禁用这类不退", async () => {
    const desktop = fakeDesktop({
      accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...NOTES_TREE[1], press: true }]),
      axAct: vi.fn(async () => { throw Object.assign(new Error("AXPress returned -25205"), { code: "ax_failed" }); }),
    });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    const result = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", ref: "e1" }]);
    expect(result).toMatchObject({ takeover: true, steps: [{ ok: true, via: "takeover", ax_fallback: "AXPress returned -25205", point: { x: 135, y: 70 } }] });
    desktop.axAct.mockImplementation(async () => { throw Object.assign(new Error("disabled"), { code: "ax_disabled" }); });
    const disabled = await computer.act({ app: "Notes" }, result.frame.frame_id, [{ do: "click", ref: "e1" }]);
    expect(disabled.steps[0]).toMatchObject({ ok: false, code: "ax_disabled" });
  });

  it("接管:一次 act 只记一次前台;做完、失败都还回去", async () => {
    const { computer, desktop, pointer } = session();
    const { frame_id } = await computer.observe({ app: "Notes" });
    const result = await computer.act({ app: "Notes" }, frame_id, [
      { do: "click", x: 40, y: 20 },
      { do: "click", text: "milk" },
      { do: "click", x: 900, y: 10 },
      { do: "press", key: "Return" },
    ]);
    expect(result).toMatchObject({ completed: false, takeover: true });
    expect(desktop.perform.mock.calls.map(([request]) => (request as { point: unknown }).point)).toEqual([{ x: 120, y: 60 }, { x: 210, y: 105 }]);
    expect(desktop.frontState).toHaveBeenCalledTimes(1);
    expect(desktop.restore).toHaveBeenCalledWith({ pid: 500, x: 10, y: 20 });
    //: 每一下真点击之前，代理指针先滑到那个点。
    expect(pointer.moveTo.mock.calls.map(([point]) => point)).toEqual([{ x: 120, y: 60 }, { x: 210, y: 105 }]);
  });

  it("急停挡下某一步也还回去;还不回去不算动作失败，原因写进结果", async () => {
    const desktop = fakeDesktop({ restore: vi.fn(async () => { throw new Error("app quit"); }) });
    const { computer, guarded } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    guarded.mockImplementationOnce((fn: () => unknown) => fn()).mockImplementationOnce(() => { throw Object.assign(new Error("stopped"), { code: "computer_stopped" }); });
    const result = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", x: 1, y: 1 }, { do: "click", x: 2, y: 2 }]);
    expect(result).toMatchObject({ completed: false, takeover: true, restore_error: "app quit", steps: [{ ok: true }, { ok: false, code: "computer_stopped" }] });
  });

  it("set_value 与 menu 走 AX;控件不收值就拒", async () => {
    const desktop = fakeDesktop({
      accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...NOTES_TREE[1], role: "AXTextField", title: "Qty", settable: true }, { ...NOTES_TREE[1], path: "0.3" }]),
      axAct: vi.fn(async (_pid: number, request: { action: string; typing?: { text: string }[]; path: unknown }) => (request.action === "menu"
        ? { ok: true, menu: request.path }
        : { ok: true, value: (request.typing ?? []).map((stroke) => stroke.text).join("") })),
    });
    const { computer } = session({ desktop });
    const { frame_id, tree } = await computer.observe({ app: "Notes" });
    expect(tree.map((row: { ref: string; settable?: boolean }) => [row.ref, Boolean(row.settable)])).toEqual([["e1", true], ["e2", false]]);
    const result = await computer.act({ app: "Notes" }, frame_id, [
      { do: "set_value", ref: "e1", value: "3" },
      { do: "menu", path: ["File", "Export…"] },
      { do: "set_value", ref: "e2", value: "x" },
    ]);
    expect(result.steps).toEqual([
      expect.objectContaining({ ok: true, via: "ax", value: "3" }),
      expect.objectContaining({ ok: true, via: "ax", menu: ["File", "Export…"] }),
      expect.objectContaining({ ok: false, code: "computer_not_settable" }),
    ]);
    expect(desktop.axAct).toHaveBeenCalledWith(77, expect.objectContaining({ action: "set_value", path: "0.1", typing: [{ text: "3", delayMs: 0 }] }));
    expect(result.takeover).toBe(false);
  });
});

describe("代理指针：先滑过去再动手;后台动作也看得见", () => {
  it("后台 AX 按下：真鼠标不动，代理指针先滑到控件中心;act 结束停一会儿再收", async () => {
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...NOTES_TREE[1], press: true }]) });
    const { computer, timeline } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    desktop.axAct.mockImplementation(async () => { timeline.push("press"); return { ok: true }; });
    await computer.act({ app: "Notes" }, frame_id, [{ do: "click", ref: "e1" }]);
    expect(timeline).toEqual(["move 135,70", "press", "linger"]);
    expect(desktop.perform).not.toHaveBeenCalled();
  });

  it("落点上看不见目标窗口(在别的空间，或被前面的窗口挡着)时，后台动作不出指针 —— 否则会指着别的东西", async () => {
    const TREE = [NOTES_TREE[0], { ...NOTES_TREE[1], press: true }];
    const offSpace = fakeDesktop({ windows: vi.fn(async () => [{ ...NOTES, onscreen: false }]), accessibilityTree: vi.fn(async () => TREE) });
    //: 清单按前后顺序：Claude 的窗口在最前，盖住了「Save」那一块。
    const covered = fakeDesktop({
      windows: vi.fn(async () => [{ ...NOTES, id: 3, pid: 3, owner: "Claude", x: 0, y: 0, width: 300, height: 300 }, NOTES]),
      accessibilityTree: vi.fn(async () => TREE),
    });
    for (const desktop of [offSpace, covered]) {
      const { computer, pointer } = session({ desktop });
      const { frame_id } = await computer.observe({ app: "Notes" });
      const result = await computer.act({ app: "Notes" }, frame_id, [{ do: "click", ref: "e1" }]);
      expect(result.steps[0]).toMatchObject({ ok: true, via: "ax" });
      expect(pointer.moveTo).not.toHaveBeenCalled();
    }
  });

  it("插字和整格替换：指针到了、胶囊写「正在输入」、一个字一个字送、打完换回", async () => {
    const FIELD = { ...NOTES_TREE[1], role: "AXTextField", title: "Search", frame: { x: 110, y: 90, width: 120, height: 20 }, insertable: true, settable: true };
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0], FIELD]) });
    const { computer, timeline } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    desktop.axAct.mockImplementation(async (_pid: number, request: { action: string; typing: { text: string }[] }) => {
      timeline.push(`${request.action} ${request.typing.map((stroke) => stroke.text).join("|")}`);
      return { ok: true, value: "" };
    });
    await computer.act({ app: "Notes" }, frame_id, [{ do: "type", ref: "e1", text: "牛奶" }, { do: "set_value", ref: "e1", value: "ab" }]);
    expect(timeline).toEqual([
      "move 170,100", "typing", "insert_text 牛|奶", "typed",
      "move 170,100", "typing", "set_value a|b", "typed",
      "linger",
    ]);
  });

  it("接管打字：粘贴是一下，别的方式一个字一个字", async () => {
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0]]) });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    await computer.act({ app: "Notes" }, frame_id, [{ do: "type", text: "hi" }, { do: "type", text: "你好" }]);
    const typed = desktop.perform.mock.calls.map(([request]) => (request as { typing: { text: string }[] }).typing.map((stroke) => stroke.text));
    expect(typed).toEqual([["h", "i"], ["你好"]]);
  });

  it("Mosael 自己的窗口：指针滑到屏幕点(窗口原点 + CSS 坐标)再点;拖动时指针和真拖同时走", async () => {
    const { computer, ownWindow, pointer } = session();
    const { frame_id } = await computer.observe("mosael");
    await computer.act("mosael", frame_id, [
      { do: "click", x: 10, y: 20 },
      { do: "type", text: "好" },
      { do: "drag", from: { x: 1, y: 2 }, to: { x: 5, y: 6 }, duration_ms: 400 },
    ]);
    expect(pointer.moveTo.mock.calls).toEqual([
      [{ x: 1020, y: 240 }],
      [{ x: 1002, y: 204 }],
      [{ x: 1010, y: 212 }, { cue: false, durationMs: 400 }],
    ]);
    expect(ownWindow.act.mock.calls[1][0]).toEqual({ kind: "type", typing: [{ text: "好", delayMs: 0 }] });
    expect(pointer.typing.mock.calls).toEqual([[true], [false]]);
  });
});

describe("type:输入方式按接收者挑", () => {
  const FIELD = { ...NOTES_TREE[1], role: "AXTextField", title: "Search", frame: { x: 110, y: 90, width: 120, height: 20 } };

  it("按 ref、控件能插字 → AX 插字(后台);插了没反应就退到点一下再敲", async () => {
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...FIELD, insertable: true }]) });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    const quiet = await computer.act({ app: "Notes" }, frame_id, [{ do: "type", ref: "e1", text: "牛奶" }]);
    expect(quiet).toMatchObject({ takeover: false, steps: [{ via: "ax" }] });
    expect(desktop.axAct).toHaveBeenCalledWith(77, expect.objectContaining({ action: "insert_text", typing: [expect.objectContaining({ text: "牛" }), { text: "奶", delayMs: 0 }] }));

    desktop.axAct.mockImplementation(async () => { throw Object.assign(new Error("value unchanged"), { code: "ax_no_effect" }); });
    const loud = await computer.act({ app: "Notes" }, quiet.frame.frame_id, [{ do: "type", ref: "e1", text: "牛奶" }]);
    expect(loud).toMatchObject({ takeover: true, steps: [{ via: "takeover", input: "unicode", ax_fallback: "value unchanged" }] });
    expect(desktop.perform).toHaveBeenCalledWith(expect.objectContaining({ action: "type", clickTarget: true, textMode: "unicode", point: { x: 170, y: 100 } }));
  });

  it("没有控件树的界面(投屏、画布)只认真实按键:敲得出来用 keys,敲不出来用 paste", async () => {
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0]]) });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    await computer.act({ app: "Notes" }, frame_id, [{ do: "type", x: 40, y: 20, text: "hello 1" }, { do: "type", text: "你好" }]);
    expect(desktop.perform.mock.calls.map(([request]) => (request as { textMode: string }).textMode)).toEqual(["keys", "paste"]);
  });

  it("焦点在原生文字框里 → unicode;模型点名的方式照办", async () => {
    const desktop = fakeDesktop({ accessibilityTree: vi.fn(async () => [NOTES_TREE[0], { ...FIELD, focused: true }]) });
    const { computer } = session({ desktop });
    const { frame_id } = await computer.observe({ app: "Notes" });
    await computer.act({ app: "Notes" }, frame_id, [{ do: "type", text: "你好" }, { do: "type", text: "abc", via: "paste" }]);
    expect(desktop.perform.mock.calls.map(([request]) => (request as { textMode: string }).textMode)).toEqual(["unicode", "paste"]);
  });

  it("via: \"ax\" 做不到就照实报，不偷偷接管", async () => {
    const { computer, desktop } = session();
    const { frame_id } = await computer.observe({ app: "Notes" });
    const result = await computer.act({ app: "Notes" }, frame_id, [{ do: "type", ref: "e1", text: "a", via: "ax" }]);
    expect(result.steps[0]).toMatchObject({ ok: false, code: "computer_ax_unavailable" });
    expect(desktop.perform).not.toHaveBeenCalled();
    expect(result.takeover).toBe(false);
  });
});

describe("act:帧与落点", () => {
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

  it("Mosael:帧像素乘 cssPerPixel 交给驱动;ref 经驱动重读 DOM;set_value / menu 只对别的应用", async () => {
    const { computer, ownWindow } = session();
    const { frame_id } = await computer.observe("mosael");
    const result = await computer.act("mosael", frame_id, [
      { do: "click", x: 10, y: 20 },
      { do: "click", ref: "e1" },
      { do: "drag", from: { x: 1, y: 2 }, to: { ref: "e1" } },
      { do: "menu", path: ["File"] },
    ]);
    expect(ownWindow.act.mock.calls[0][0]).toMatchObject({ kind: "click", x: 20, y: 40 });
    expect(ownWindow.resolveElement).toHaveBeenCalledWith("snap:0");
    expect(ownWindow.act.mock.calls[1][0]).toMatchObject({ kind: "click", x: 240, y: 120 });
    expect(ownWindow.act.mock.calls[2][0]).toMatchObject({ kind: "drag", fromX: 2, fromY: 4, toX: 240, toY: 120 });
    expect(result).toMatchObject({ takeover: false, steps: [{ via: "window" }, { via: "window" }, { via: "window" }, { ok: false, code: "computer_step_unsupported" }] });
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
    expect(desktop.captureWindowImage).toHaveBeenCalledWith(9, REPLAY_BUDGET);
    expect(result.takeover).toBe(false);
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
    expect(result).toMatchObject({ completed: true, takeover: false, steps: [{ do: "open", ok: true }], frame: { frame_id: expect.any(String) } });
  });

  it("不能和别的步骤混在一次里;Mosael 不需要开", async () => {
    const { computer } = session();
    await expect(computer.act({ app: "Notes" }, "", [{ do: "open" }, { do: "click", x: 1, y: 1 }]))
      .rejects.toMatchObject({ code: "computer_steps_invalid" });
    await expect(computer.act("mosael", "", [{ do: "open" }])).rejects.toMatchObject({ code: "computer_open_mosael" });
  });
});
