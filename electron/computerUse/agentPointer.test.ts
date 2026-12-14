/**
 * 代理指针：智能体动手时屏幕上看得见的那只手。
 *
 * 纯模块，不建真窗口：钉住「先滑过去再到、滑多久、标着名字、一块屏一个窗口、act 后停一会儿再收」。
 */
import { createRequire } from "node:module";
import { describe, expect, it, vi } from "vitest";

const require = createRequire(import.meta.url);
const { createAgentPointer, glideMs, LINGER_MS } = require("./agentPointer.cjs") as {
  createAgentPointer: (options: Record<string, unknown>) => {
    moveTo: (point: { x: number; y: number }, options?: { cue?: boolean; durationMs?: number }) => Promise<void>;
    typing: (active: boolean) => Promise<void>;
    linger: () => void;
    hide: () => void;
    dispose: () => void;
    position: () => { x: number; y: number } | null;
  };
  glideMs: (from: { x: number; y: number } | null, to: { x: number; y: number }) => number;
  LINGER_MS: number;
};

type FakeWindow = {
  options: Record<string, unknown>;
  setIgnoreMouseEvents: ReturnType<typeof vi.fn>;
  setAlwaysOnTop: ReturnType<typeof vi.fn>;
  setVisibleOnAllWorkspaces: ReturnType<typeof vi.fn>;
  setBounds: ReturnType<typeof vi.fn>;
  showInactive: ReturnType<typeof vi.fn>;
  hide: ReturnType<typeof vi.fn>;
  destroy: ReturnType<typeof vi.fn>;
  loadURL: ReturnType<typeof vi.fn>;
  isDestroyed: () => boolean;
  scripts: string[];
};

const LEFT = { x: 0, y: 0, width: 1728, height: 1117 };
const RIGHT = { x: 1728, y: 0, width: 1920, height: 1080 };

function setup() {
  const created: FakeWindow[] = [];
  class BrowserWindow {
    options: Record<string, unknown>;
    setIgnoreMouseEvents = vi.fn();
    setAlwaysOnTop = vi.fn();
    setVisibleOnAllWorkspaces = vi.fn();
    setBounds = vi.fn();
    showInactive = vi.fn();
    hide = vi.fn();
    destroyed = false;
    destroy = vi.fn(() => {
      this.destroyed = true;
    });
    loadURL = vi.fn(async () => undefined);
    scripts: string[] = [];
    webContents = {
      executeJavaScript: vi.fn(async (script: string) => {
        this.scripts.push(script);
      }),
    };
    constructor(options: Record<string, unknown>) {
      this.options = options;
      created.push(this as unknown as FakeWindow);
    }
    isDestroyed() {
      return this.destroyed;
    }
  }
  const screen = { getDisplayNearestPoint: (point: { x: number }) => ({ bounds: point.x >= RIGHT.x ? RIGHT : LEFT }) };
  const waited: number[] = [];
  const timers: Array<() => void> = [];
  const pointer = createAgentPointer({
    BrowserWindow,
    screen,
    typingLabel: () => "正在输入",
    wait: async (ms: number) => {
      waited.push(ms);
    },
    setTimer: (fn: () => void) => {
      timers.push(fn);
      return timers.length;
    },
    clearTimer: (id: number) => {
      timers[id - 1] = () => {};
    },
  });
  return { pointer, created, waited, fireTimers: () => timers.splice(0).forEach((fn) => fn()) };
}

describe("代理指针", () => {
  it("滑动时长随距离变长，有上下限;第一次出现不滑", () => {
    expect(glideMs(null, { x: 500, y: 500 })).toBe(0);
    expect(glideMs({ x: 0, y: 0 }, { x: 0, y: 1 })).toBe(140);
    expect(glideMs({ x: 0, y: 0 }, { x: 600, y: 800 })).toBe(440);
    expect(glideMs({ x: 0, y: 0 }, { x: 3000, y: 0 })).toBe(520);
  });

  it("一块透明窗口盖住那块屏:不接鼠标、不抢焦点、置顶、所有空间可见", async () => {
    const { pointer, created } = setup();
    await pointer.moveTo({ x: 100, y: 200 });
    expect(created).toHaveLength(1);
    const [win] = created;
    expect(win.options).toMatchObject({ frame: false, transparent: true, focusable: false, skipTaskbar: true, ...LEFT });
    expect(win.setIgnoreMouseEvents).toHaveBeenCalledWith(true);
    expect(win.setAlwaysOnTop).toHaveBeenCalledWith(true, "screen-saver");
    expect(win.setVisibleOnAllWorkspaces).toHaveBeenCalledWith(true, expect.objectContaining({ visibleOnFullScreen: true }));
    expect(win.showInactive).toHaveBeenCalled();
  });

  it("第一次在落点淡入;之后从上一个落点滑过去，滑完才返回，到了亮一圈;胶囊写名字", async () => {
    const { pointer, created, waited } = setup();
    await pointer.moveTo({ x: 100, y: 200 });
    expect(created[0].scripts.join("\n")).toContain("window.agent.place(100,200)");
    expect(created[0].scripts.join("\n")).toContain('window.agent.label("Mosael")');
    expect(waited).toEqual([]);

    await pointer.moveTo({ x: 400, y: 600 });
    expect(created[0].scripts.join("\n")).toContain("window.agent.glide(400,600,290)");
    expect(waited).toEqual([290]);
    expect(created[0].scripts.at(-1)).toBe("window.agent.cue()");
    expect(pointer.position()).toEqual({ x: 400, y: 600 });
  });

  it("拖动：按给定时长滑、不等滑完、不亮圈", async () => {
    const { pointer, created, waited } = setup();
    await pointer.moveTo({ x: 100, y: 100 });
    await pointer.moveTo({ x: 300, y: 100 }, { cue: false, durationMs: 300 });
    expect(created[0].scripts.at(-1)).toContain("window.agent.glide(300,100,300)");
    expect(waited).toEqual([]);
  });

  it("换到另一块屏：窗口挪过去，在那儿淡入(坐标换成那块屏自己的)", async () => {
    const { pointer, created } = setup();
    await pointer.moveTo({ x: 100, y: 100 });
    await pointer.moveTo({ x: 1828, y: 50 });
    expect(created).toHaveLength(1);
    expect(created[0].setBounds).toHaveBeenLastCalledWith(RIGHT);
    expect(created[0].scripts.join("\n")).toContain("window.agent.place(100,50)");
  });

  it("打字时胶囊写「Mosael · 正在输入」,打完换回名字;指针不在时不动", async () => {
    const { pointer, created } = setup();
    await pointer.typing(true);
    expect(created).toHaveLength(0);
    await pointer.moveTo({ x: 10, y: 10 });
    await pointer.typing(true);
    expect(created[0].scripts.at(-1)).toBe('window.agent.label("Mosael · 正在输入")');
    await pointer.typing(false);
    expect(created[0].scripts.at(-1)).toBe('window.agent.label("Mosael")');
  });

  it("act 结束停一会儿再收;下一次动作在那之前来就接着滑，不收", async () => {
    const { pointer, created, fireTimers } = setup();
    await pointer.moveTo({ x: 10, y: 10 });
    pointer.linger();
    await pointer.moveTo({ x: 50, y: 10 });
    fireTimers();
    expect(created[0].hide).not.toHaveBeenCalled();

    pointer.linger();
    fireTimers();
    expect(created[0].hide).toHaveBeenCalledTimes(1);
    expect(pointer.position()).toBeNull();
    expect(LINGER_MS).toBeGreaterThan(0);
  });

  it("hide 立刻收、下次在落点淡入;dispose 销毁窗口", async () => {
    const { pointer, created } = setup();
    await pointer.moveTo({ x: 10, y: 10 });
    pointer.hide();
    await pointer.moveTo({ x: 500, y: 10 });
    expect(created[0].scripts.at(-2)).toContain("window.agent.place(500,10)");
    pointer.dispose();
    expect(created[0].destroy).toHaveBeenCalled();
  });
});
