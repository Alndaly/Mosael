/**
 * Mosael 自己窗口里的输入原语(ADR 0075):`OwnWindowDriver.act` 底下那几个函数。
 * 参数形状的契约在 computerContract.test.ts,落点换算在 computerUse/computerSession.test.ts。
 *
 * 不碰真鼠标、不碰系统级输入:用替身窗口,钉四件事 ——
 *   · 坐标原样交给 `webContents.sendInputEvent`(可信输入,只在这个窗口里生效);
 *   · 只有点在窗口范围内才发;越界回来的是**一句带窗口尺寸的人话**;
 *   · 输入走 `webContents.insertText`(和用户打字同一条路),先聚焦;
 *   · 没有窗口 / 窗口最小化时,什么都不点、什么都不输。
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

import { describe, expect, it, vi } from "vitest";

const MAIN = fs.readFileSync(path.resolve(__dirname, "main.cjs"), "utf8");
const DRIVER = fs.readFileSync(path.resolve(__dirname, "computerUse/ownWindowDriver.cjs"), "utf8");

function sourceOf(name: string): string {
  const pattern = new RegExp(`\\n(?:async )?function ${name}\\([\\s\\S]*?\\n\\}\\n`);
  const found = DRIVER.match(pattern) ?? MAIN.match(pattern);
  if (!found) throw new Error(`${name} 没在 ownWindowDriver.cjs 里找到`);
  return found[0];
}

type FakeWindow = {
  getContentBounds?: () => { x: number; y: number; width: number; height: number };
  webContents: {
    sendInputEvent: ReturnType<typeof vi.fn>;
    insertText: ReturnType<typeof vi.fn>;
    focus: ReturnType<typeof vi.fn>;
    getSize: () => [number, number];
  };
  focus: ReturnType<typeof vi.fn>;
  isDestroyed: () => boolean;
  isMinimized: () => boolean;
};

function fakeWindow(options: { destroyed?: boolean; minimized?: boolean; size?: [number, number] } = {}): FakeWindow {
  return {
    getContentBounds: () => ({ x: 1000, y: 200, width: options.size?.[0] ?? 1440, height: options.size?.[1] ?? 900 }),
    webContents: {
      sendInputEvent: vi.fn(),
      insertText: vi.fn(),
      focus: vi.fn(),
      getSize: () => options.size ?? [1440, 900],
    },
    focus: vi.fn(),
    isDestroyed: () => options.destroyed ?? false,
    isMinimized: () => options.minimized ?? false,
  };
}

function loadActions() {
  const context = {
    Object,
    String,
    Error,
    Math,
    //: main.cjs 模块级的那一枚「最近一次动作的位置」,函数会读它;沙箱里给一个同名变量。
    lastComputerUsePoint: null,
    computerUseWindow: undefined as unknown as (mainWindow?: FakeWindow) => FakeWindow | null,
  };
  vm.runInNewContext(
    `${sourceOf("spinWait")}\n${sourceOf("computerUseWindow")}\n${sourceOf("electronModifiers")}\n${sourceOf("pointerMosaelWindow")}\n${sourceOf("dragMosaelWindow")}\n${sourceOf("clickMosaelWindow")}\n${sourceOf("scrollMosaelWindow")}\n${sourceOf("typeIntoMosaelWindow")}\n${sourceOf("showComputerUseCursor")}\n` +
      "this.computerUseWindow = computerUseWindow;\n" +
      "this.dragMosaelWindow = dragMosaelWindow;\n" +
      "this.clickMosaelWindow = clickMosaelWindow;\n" +
      "this.typeIntoMosaelWindow = typeIntoMosaelWindow;\n" +
      "this.scrollMosaelWindow = scrollMosaelWindow;\n" +
      "this.showComputerUseCursor = showComputerUseCursor;",
    context,
  );
  return context as unknown as {
    clickMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    dragMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    typeIntoMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    scrollMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    pointerMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
  };
}

describe("拖的是 Mosael 自己的窗口", () => {
  it("从起点按下、沿路径移动、在终点抬起", () => {
    const main = fakeWindow({ size: [1000, 800] });
    const cursor = { showAt: vi.fn() };
    const { dragMosaelWindow } = loadActions();

    const result = dragMosaelWindow({
      fromX: 100, fromY: 120, toX: 400, toY: 300, button: "left", durationMs: 200,
    }, main, cursor);

    const sent = main.webContents.sendInputEvent.mock.calls.map(([event]) => event);
    expect(sent[0]).toEqual({ type: "mouseMove", x: 100, y: 120 });
    expect(sent[1]).toEqual({ type: "mouseDown", x: 100, y: 120, button: "left", clickCount: 1 });
    expect(sent.at(-1)).toEqual({ type: "mouseUp", x: 400, y: 300, button: "left", clickCount: 1 });
    expect(sent.filter((event) => event.type === "mouseMove").length).toBeGreaterThan(2);
    expect(sent.some((event) => event.type === "mouseMove" && event.x > 100 && event.x < 400)).toBe(true);
    expect(result).toEqual({ fromX: 100, fromY: 120, toX: 400, toY: 300, button: "left", durationMs: 200 });
    expect(cursor.showAt).toHaveBeenCalledWith(1400, 500, "drag");
  });

  it("终点在窗口外:一下都不发", () => {
    const main = fakeWindow({ size: [1000, 800] });
    const { dragMosaelWindow } = loadActions();

    expect(() => dragMosaelWindow({
      fromX: 10, fromY: 20, toX: 1000, toY: 20, button: "left", durationMs: 200,
    }, main)).toThrow(/outside the Mosael window/);
    expect(main.webContents.sendInputEvent).not.toHaveBeenCalled();
  });
});

describe("点的是 Mosael 自己的窗口", () => {
  it("坐标原样交给 sendInputEvent:移动 → 按下 → 抬起,按钮与连点跟着走", () => {
    const main = fakeWindow();
    const { clickMosaelWindow } = loadActions();

    const result = clickMosaelWindow({ x: 120, y: 80, button: "right", clickCount: 2 }, main);

    const sent = main.webContents.sendInputEvent.mock.calls.map(([event]) => event);
    expect(sent).toEqual([
      { type: "mouseMove", x: 120, y: 80, modifiers: [] },
      { type: "mouseDown", x: 120, y: 80, button: "right", clickCount: 2, modifiers: [] },
      { type: "mouseUp", x: 120, y: 80, button: "right", clickCount: 2, modifiers: [] },
    ]);
    expect(result).toEqual({ x: 120, y: 80, button: "right", clickCount: 2, modifiers: [] });
    //: 点之前先聚焦窗口与页面 —— sendInputEvent 作用的对象是窗口里那个页面。
    expect(main.focus).toHaveBeenCalledTimes(1);
    expect(main.webContents.focus).toHaveBeenCalledTimes(1);
  });

  it("点在窗口外面:一下都不发,回来的是一句带尺寸的人话", () => {
    const main = fakeWindow({ size: [1440, 900] });
    const { clickMosaelWindow } = loadActions();

    expect(() => clickMosaelWindow({ x: 1440, y: 10 }, main)).toThrow(/outside the Mosael window.*1440×900/);
    expect(main.webContents.sendInputEvent).not.toHaveBeenCalled();
  });

  it("窗口最小化 / 不在:什么都不点", () => {
    const minimized = fakeWindow({ minimized: true });
    const { clickMosaelWindow } = loadActions();
    expect(() => clickMosaelWindow({ x: 1, y: 1 }, minimized)).toThrow(/minimized/);
    expect(minimized.webContents.sendInputEvent).not.toHaveBeenCalled();

    //: 没有主窗口引用(没建 / 已销毁):什么都不点。
    expect(() => clickMosaelWindow({ x: 1, y: 1 }, undefined as unknown as FakeWindow)).toThrow(/no Mosael window/);
  });
});

describe("输入到 Mosael 自己的窗口", () => {
  it("先聚焦,再用 insertText 交给页面(和用户打字同一条路)", () => {
    const main = fakeWindow();
    const { typeIntoMosaelWindow } = loadActions();

    const result = typeIntoMosaelWindow({ text: "你好" }, main);

    expect(main.focus).toHaveBeenCalledTimes(1);
    expect(main.webContents.focus).toHaveBeenCalledTimes(1);
    expect(main.webContents.insertText).toHaveBeenCalledWith("你好");
    expect(result).toEqual({ typed: 2 });
  });

  it("动作发生时在窗口里那个点上亮一枚指针提示(屏幕坐标 = 窗口内容原点 + CSS 坐标)", () => {
    const main = fakeWindow({ size: [1000, 800] });
    const { clickMosaelWindow, scrollMosaelWindow, typeIntoMosaelWindow } = loadActions() as unknown as {
      clickMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    dragMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
      scrollMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    pointerMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
      typeIntoMosaelWindow: (request: Record<string, unknown>, mainWindow: FakeWindow, cursor?: { showAt: (x: number, y: number, kind?: string) => void }) => Record<string, unknown>;
    };
    const cursor = { showAt: vi.fn() };

    clickMosaelWindow({ x: 120, y: 80 }, main, cursor);
    expect(cursor.showAt).toHaveBeenCalledWith(1120, 280, "click");

    scrollMosaelWindow({ dy: -2, x: 30, y: 40 }, main, cursor);
    expect(cursor.showAt).toHaveBeenLastCalledWith(1030, 240, "scroll-up");

    // 输入没有坐标:接着上一次动作的位置亮一下。
    typeIntoMosaelWindow({ text: "hi" }, main, cursor);
    // 上一次动作是那一滚(1030, 240):输入接着它亮。
    expect(cursor.showAt).toHaveBeenLastCalledWith(1030, 240, "type");
  });

  it("滚动:滚轮事件落在窗口正中(不给位置时),dy 会换算成 Chromium 的 deltaY", () => {
    const main = fakeWindow({ size: [1000, 800] });
    const { scrollMosaelWindow } = loadActions();

    const result = scrollMosaelWindow({ dy: 3, x: null, y: null }, main);

    //: 一格 ≈ 100 像素(3 行),而且**分成若干格来滚** —— 一次到底在页面上就是"跳"过去。
    const wheels = main.webContents.sendInputEvent.mock.calls
      .map(([event]) => event)
      .filter((event) => event.type === "mouseWheel");
    expect(wheels.length).toBeGreaterThan(1);
    expect(wheels.every((event) => event.x === 500 && event.y === 400)).toBe(true);
    expect(wheels.reduce((sum, event) => sum + event.deltaY, 0)).toBe(-300);
    expect(result).toEqual({ dy: 3, dx: 0, x: 500, y: 400 });

    // 指到坐标上就照给的来;往上的 dy 是正的 deltaY。
    main.webContents.sendInputEvent.mockClear();
    scrollMosaelWindow({ dy: -2, x: 10, y: 20 }, main);
    const upward = main.webContents.sendInputEvent.mock.calls
      .map(([event]) => event)
      .filter((event) => event.type === "mouseWheel");
    expect(upward.every((event) => event.x === 10 && event.y === 20)).toBe(true);
    expect(upward.reduce((sum, event) => sum + event.deltaY, 0)).toBe(200);
  });

  it("滚动越界 / 最小化:一下都不发", () => {
    const main = fakeWindow({ size: [1000, 800] });
    const { scrollMosaelWindow } = loadActions();
    expect(() => scrollMosaelWindow({ dy: 1, x: 1000, y: 10 }, main)).toThrow(
      /outside the Mosael window/,
    );
    expect(main.webContents.sendInputEvent).not.toHaveBeenCalled();

    const minimized = fakeWindow({ minimized: true });
    expect(() => scrollMosaelWindow({ dy: 1, x: null, y: null }, minimized)).toThrow(
      /minimized/,
    );
    expect(minimized.webContents.sendInputEvent).not.toHaveBeenCalled();
  });

  it("窗口最小化 / 不在:什么都不输", () => {
    const minimized = fakeWindow({ minimized: true });
    const { typeIntoMosaelWindow } = loadActions();
    expect(() => typeIntoMosaelWindow({ text: "x" }, minimized)).toThrow(
      /minimized/,
    );
    expect(minimized.webContents.insertText).not.toHaveBeenCalled();
    expect(() => typeIntoMosaelWindow({ text: "x" }, undefined as unknown as FakeWindow)).toThrow(/no Mosael window/);
  });
});


describe("指针原语", () => {
  it("hover / down / up 只发送对应事件", () => {
    const main = fakeWindow({ size: [1000, 800] });
    const { pointerMosaelWindow } = loadActions();
    const hover = pointerMosaelWindow({ action: "hover", x: 10, y: 20 }, main);
    expect(hover).toMatchObject({ action: "hover", x: 10, y: 20 });
    expect(main.webContents.sendInputEvent).toHaveBeenLastCalledWith({ type: "mouseMove", x: 10, y: 20, modifiers: [] });

    main.webContents.sendInputEvent.mockClear();
    pointerMosaelWindow({ action: "down", x: 10, y: 20, button: "middle" }, main);
    expect(main.webContents.sendInputEvent.mock.calls.map(([e]) => e.type)).toEqual(["mouseMove", "mouseDown"]);
    expect(main.webContents.sendInputEvent).toHaveBeenLastCalledWith({
      type: "mouseDown", x: 10, y: 20, button: "middle", clickCount: 1, modifiers: [],
    });
  });
});
