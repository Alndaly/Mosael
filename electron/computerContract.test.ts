/**
 * Computer Use 三条通道的参数契约(ADR 0123 P1)。宿主桥是后端进主进程的唯一入口:
 * 形状不对、多一个键、越界一律拒(TypeError → 桥回 400),一步都不落到驱动。
 */
import { describe, expect, it } from "vitest";

// CommonJS is intentional: main.cjs and preload.cjs load this exact runtime contract.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const contract = require("./ipc-contract.cjs") as {
  IPC: { invoke: Record<string, string> };
  parseComputerApps: (value: unknown) => undefined;
  parseComputerObserve: (value: unknown) => { target: unknown; include: string[] };
  parseComputerAct: (value: unknown) => { target: unknown; frame_id: string; steps: Array<Record<string, unknown>>; replay: boolean };
};

const FRAME = "12345678-1234-1234-1234-123456789abc";
const act = (steps: unknown[], extra: Record<string, unknown> = {}) =>
  contract.parseComputerAct({ target: "mosael", frame_id: FRAME, steps, ...extra });

describe("通道表", () => {
  it("只剩 apps / observe / act 三个动词，外加回合结束与急停", () => {
    const computer = Object.entries(contract.IPC.invoke).filter(([key]) => key.startsWith("computer"));
    expect(Object.fromEntries(computer)).toEqual({
      computerApps: "computer:apps",
      computerObserve: "computer:observe",
      computerAct: "computer:act",
      computerEnd: "computer:end",
      computerStop: "computer:stop",
      computerResume: "computer:resume",
    });
  });
});

describe("apps / observe", () => {
  it("apps 不收载荷", () => {
    expect(contract.parseComputerApps({})).toBeUndefined();
    expect(() => contract.parseComputerApps({ all: true })).toThrow(/takes no payload/);
  });

  it("target 只有三种写法;include 默认三样都要", () => {
    expect(contract.parseComputerObserve({ target: "mosael" })).toEqual({ target: "mosael", include: ["screenshot", "tree", "ocr"] });
    expect(contract.parseComputerObserve({ target: { app: " Notes " }, include: ["ocr", "ocr"] })).toEqual({ target: { app: "Notes" }, include: ["ocr"] });
    expect(contract.parseComputerObserve({ target: { window_id: 9 } }).target).toEqual({ window_id: 9 });
    expect(() => contract.parseComputerObserve({ target: "finder" })).toThrow(/target/);
    expect(() => contract.parseComputerObserve({ target: { window_id: 0 } })).toThrow(/target/);
    expect(() => contract.parseComputerObserve({ target: { app: "Notes", pid: 1 } })).toThrow(/unexpected field pid/);
    expect(() => contract.parseComputerObserve({ target: "mosael", include: ["video"] })).toThrow(/include/);
    expect(() => contract.parseComputerObserve({ target: "mosael", include: [] })).toThrow(/include/);
  });
});

describe("act", () => {
  it("落点三选一:x/y、ref、一行 OCR 文字(type / scroll 里叫 at_text)", () => {
    expect(act([{ do: "click", x: 1, y: 2 }]).steps[0]).toEqual({ do: "click", x: 1, y: 2, button: "left", count: 1, modifiers: [] });
    expect(act([{ do: "click", ref: "e12", button: "right", count: 2 }]).steps[0]).toMatchObject({ ref: "e12", button: "right", count: 2 });
    expect(act([{ do: "hover", text: "保存" }]).steps[0]).toEqual({ do: "hover", text: "保存", modifiers: [] });
    expect(act([{ do: "type", text: "hi" }]).steps[0]).toEqual({ do: "type", text: "hi", via: "auto" });
    expect(act([{ do: "type", at_text: "搜索", text: "hi" }]).steps[0]).toEqual({ do: "type", at_text: "搜索", text: "hi", via: "auto" });
    expect(() => act([{ do: "click" }])).toThrow(/exactly one of x\/y, ref or text/);
    expect(() => act([{ do: "click", x: 1, y: 2, ref: "e1" }])).toThrow(/exactly one/);
    expect(() => act([{ do: "click", ref: "snap:0" }])).toThrow(/ref must look like e12/);
    expect(() => act([{ do: "click", x: -1, y: 0 }])).toThrow(/x must be/);
    expect(() => act([{ do: "click", x: 1, y: 1, button: "back" }])).toThrow(/button/);
    expect(() => act([{ do: "click", x: 1, y: 1, count: 4 }])).toThrow(/count/);
    expect(() => act([{ do: "type", text: "x".repeat(2001) }])).toThrow(/2000/);
  });

  it("P3 的新步骤:set_value 只按 ref、menu 是一串标题;type 的 via 只认那五种;ref 给到 6 位", () => {
    expect(act([{ do: "set_value", ref: "e123456", value: "3" }]).steps[0]).toEqual({ do: "set_value", ref: "e123456", value: "3" });
    expect(act([{ do: "menu", path: ["文件", "导出…"] }]).steps[0]).toEqual({ do: "menu", path: ["文件", "导出…"] });
    expect(act([{ do: "type", text: "a", via: "paste" }]).steps[0]).toMatchObject({ via: "paste" });
    expect(() => act([{ do: "set_value", x: 1, y: 1, value: "3" }])).toThrow();
    expect(() => act([{ do: "menu", path: [] }])).toThrow(/1 to 6/);
    expect(() => act([{ do: "type", text: "a", via: "telepathy" }])).toThrow(/via must be one of/);
    expect(() => act([{ do: "click", ref: "e1234567" }])).toThrow(/ref must look like/);
  });

  it("按键、滚动、拖拽、等待、验证的边界", () => {
    expect(act([{ do: "press", key: "s", modifiers: ["cmd", "cmd"] }]).steps[0]).toEqual({ do: "press", key: "s", modifiers: ["cmd"], hold_ms: 0 });
    expect(() => act([{ do: "press", key: "s", modifiers: ["hyper"] }])).toThrow(/modifiers/);
    expect(act([{ do: "scroll", dy: -3 }]).steps[0]).toEqual({ do: "scroll", dx: 0, dy: -3 });
    expect(() => act([{ do: "scroll" }])).toThrow(/non-zero/);
    expect(() => act([{ do: "scroll", dy: 31 }])).toThrow(/dy/);
    expect(act([{ do: "drag", from: { x: 1, y: 2 }, to: { ref: "e3" } }]).steps[0]).toEqual({ do: "drag", from: { x: 1, y: 2 }, to: { ref: "e3" }, duration_ms: 300 });
    expect(() => act([{ do: "drag", from: { x: 1, y: 2 }, to: { x: 1, y: 2, extra: 1 } }])).toThrow(/unexpected field extra/);
    expect(act([{ do: "wait", ms: 500 }]).steps[0]).toEqual({ do: "wait", ms: 500 });
    expect(act([{ do: "wait", text: "完成" }]).steps[0]).toEqual({ do: "wait", text: "完成", timeout_ms: 5000 });
    expect(() => act([{ do: "wait", ms: 1, text: "x" }])).toThrow(/either ms or text/);
    expect(() => act([{ do: "wait", ms: 16000 }])).toThrow(/ms/);
    expect(act([{ do: "verify", text: "已保存", absent: true }]).steps[0]).toEqual({ do: "verify", text: "已保存", absent: true });
    expect(act([{ do: "clipboard_read" }]).steps[0]).toEqual({ do: "clipboard_read" });
    expect(act([{ do: "clipboard_write", text: "x" }]).steps[0]).toEqual({ do: "clipboard_write", text: "x" });
  });

  it("步数 1–12;不认识的动作、多余的键一律拒;要帧的动作必须带 observe 给的 frame_id", () => {
    expect(() => act([])).toThrow(/1 to 12/);
    expect(() => act(Array.from({ length: 13 }, () => ({ do: "wait", ms: 1 })))).toThrow(/1 to 12/);
    expect(() => act([{ do: "evaluate", script: "1" }])).toThrow(/step.do/);
    expect(() => act([{ do: "click", x: 1, y: 1, window: "main" }])).toThrow(/unexpected field window/);
    expect(() => contract.parseComputerAct({ target: "mosael", frame_id: "nope", steps: [{ do: "wait", ms: 1 }] })).toThrow(/frame_id/);
    expect(() => act([{ do: "wait", ms: 1 }], { replay: "yes" })).toThrow(/replay/);
    expect(act([{ do: "wait", ms: 1 }], { replay: true }).replay).toBe(true);
  });

  it("open 单独一步、不要帧(要打开的应用这时可能还没有窗口)", () => {
    expect(contract.parseComputerAct({ target: { app: "Notes" }, steps: [{ do: "open" }] }))
      .toEqual({ target: { app: "Notes" }, frame_id: "", steps: [{ do: "open", path_or_url: "" }], replay: false });
    expect(() => act([{ do: "open" }, { do: "click", x: 1, y: 1 }])).toThrow(/open must be the only step/);
  });
});
