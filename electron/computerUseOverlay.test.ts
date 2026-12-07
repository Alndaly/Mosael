/**
 * Computer Use「被控制中」的系统级可见性(ADR 0075 安全 3)。
 *
 * 不建真的窗口：这里用替身 BrowserWindow / screen,钉住 ——
 * - 每个显示器一圈红边：透明、**不接鼠标**(点了会穿透)、不抢焦点，盖满整块屏幕(不被系统挤出菜单栏、
 *   裁掉下沿 —— 维护者 2026-12-07 截图里底边就是这么没的);
 * - 主屏顶部一颗状态胶囊：能点(它带「停止」),放在菜单栏下沿，点「停止」走 onStop,别的导航一律拦掉;
 * - 显示 / 收掉各做一次(重复调用不叠窗口);文字进 HTML 前转义。
 */
import { describe, expect, it, vi } from "vitest";

// CommonJS is intentional: main.cjs loads this exact module.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const overlayModule = require("./computerUseOverlay.cjs") as {
  createComputerUseOverlay: (options: Record<string, unknown>) => { show: () => void; hide: () => void; count: () => number };
  computerUseBorderHtml: () => string;
  computerUseStatusHtml: (options: { label?: string; hint?: string; stop?: string }) => string;
  STOP_URL: string;
};
const { createComputerUseOverlay, computerUseBorderHtml, computerUseStatusHtml, STOP_URL } = overlayModule;

type Bounds = { x: number; y: number; width: number; height: number };

function fakeElectron(displays: number) {
  const created: FakeBrowserWindow[] = [];
  class FakeBrowserWindow {
    options: Record<string, unknown>;
    setIgnoreMouseEvents = vi.fn();
    setAlwaysOnTop = vi.fn();
    setBounds = vi.fn();
    loadURL = vi.fn(async () => undefined);
    once = vi.fn();
    showInactive = vi.fn();
    destroy = vi.fn();
    isDestroyed = () => false;
    listeners = new Map<string, (...args: unknown[]) => void>();
    webContents = {
      on: (event: string, listener: (...args: unknown[]) => void) => this.listeners.set(event, listener),
      once: (event: string, listener: (...args: unknown[]) => void) => this.listeners.set(event, listener),
      executeJavaScript: vi.fn(async () => [300, 32]),
    };
    constructor(options: Record<string, unknown>) {
      this.options = options;
      created.push(this);
    }
  }
  const all = Array.from({ length: displays }, (_, index) => ({
    bounds: { x: index * 1728, y: 0, width: 1728, height: 1117 },
    workArea: { x: index * 1728, y: 33, width: 1728, height: 1084 },
  }));
  const screen = { getAllDisplays: () => all, getPrimaryDisplay: () => all[0] };
  return { BrowserWindow: FakeBrowserWindow, screen, created };
}

function html(window: { loadURL: ReturnType<typeof vi.fn> }) {
  return decodeURIComponent(String(window.loadURL.mock.calls[0]?.[0]));
}

describe("被控制中的红边与状态胶囊", () => {
  it("每个显示器一圈盖满整屏、穿透点击的红边，主屏再加一颗能点的胶囊", () => {
    const { BrowserWindow, screen, created } = fakeElectron(2);
    const overlay = createComputerUseOverlay({
      BrowserWindow,
      screen,
      label: () => "Mosael 正在操作这台电脑",
      hint: () => "⌘⇧Esc 急停",
      stopLabel: () => "停止",
    });

    overlay.show();
    expect(created).toHaveLength(3);
    const [first, second, status] = created;
    for (const border of [first, second]) {
      expect(border.options).toMatchObject({ frame: false, transparent: true, focusable: false, enableLargerThanScreen: true });
      expect(border.setIgnoreMouseEvents).toHaveBeenCalledWith(true);
      expect(border.setAlwaysOnTop).toHaveBeenCalledWith(true, "screen-saver");
      expect(html(border)).not.toContain("Mosael 正在操作");
    }
    // 置顶之后再按整块屏幕定一次位置：下沿不能被系统裁掉。
    expect(first.setBounds).toHaveBeenCalledWith({ x: 0, y: 0, width: 1728, height: 1117 });
    expect(second.setBounds).toHaveBeenCalledWith({ x: 1728, y: 0, width: 1728, height: 1117 });

    expect(status.setIgnoreMouseEvents).not.toHaveBeenCalled();
    const placed = status.setBounds.mock.calls[0]?.[0] as Bounds;
    expect(placed.y).toBe(33 + 8); // 菜单栏下沿往下一档
    expect(html(status)).toContain("Mosael 正在操作这台电脑");
    expect(html(status)).toContain("⌘⇧Esc 急停");
    expect(html(status)).toContain(STOP_URL);

    overlay.show(); // 重复显示不叠窗口
    expect(created).toHaveLength(3);

    overlay.hide();
    expect(created.every((window) => window.destroy.mock.calls.length === 1)).toBe(true);
    expect(overlay.count()).toBe(0);
  });

  it("胶囊上的「停止」走 onStop;别的导航都拦下", () => {
    const { BrowserWindow, screen, created } = fakeElectron(1);
    const onStop = vi.fn();
    createComputerUseOverlay({ BrowserWindow, screen, label: "x", stopLabel: "停止", onStop }).show();
    const navigate = created[1].listeners.get("will-navigate")!;

    const stop = { preventDefault: vi.fn() };
    navigate(stop, STOP_URL);
    expect(stop.preventDefault).toHaveBeenCalled();
    expect(onStop).toHaveBeenCalledTimes(1);

    const other = { preventDefault: vi.fn() };
    navigate(other, "https://example.com");
    expect(other.preventDefault).toHaveBeenCalled();
    expect(onStop).toHaveBeenCalledTimes(1);
  });

  it("胶囊窗口收紧到胶囊本身，不留透明边角挡住下面的点击", async () => {
    const { BrowserWindow, screen, created } = fakeElectron(1);
    createComputerUseOverlay({ BrowserWindow, screen, label: "x" }).show();
    const status = created[1];
    status.listeners.get("did-finish-load")!();
    await vi.waitFor(() => expect(status.setBounds).toHaveBeenCalledTimes(2));
    expect(status.setBounds.mock.calls[1]?.[0]).toEqual({ x: Math.round((1728 - 300) / 2), y: 41, width: 300, height: 32 });
  });

  it("红边只描边;胶囊文字进 HTML 前转义", () => {
    expect(computerUseBorderHtml()).toContain("border:3px solid");
    expect(computerUseStatusHtml({ label: "<script>alert(1)</script>" })).toContain("&lt;script&gt;alert(1)&lt;/script&gt;");
  });
});
