// Computer Use「被控制中」的系统级可见性(ADR 0075 安全 3):每个显示器一圈红边，主屏顶部一颗状态胶囊。
//
// 放在单独的文件里而不是 main.cjs:主进程那个文件已经很长，而这几块窗口的生命周期(创建 / 显示 /
// 收掉)是**一块能单独看的东西**;electron 依赖由调用方传进来，测试里可以替身。
//
// 它只画，不判断：什么时候亮、什么时候灭由 computerUseGuard.cjs 的状态说了算。
//
// **一件事只画一处**:红边说「现在被控制中」,胶囊说「谁在操作、怎么停」并带「停止」按钮。
// 运行中窗口里不再有第二条一样的提示(那条只在急停之后出现，带「恢复」,见 ComputerUseBanner)。
//
// 两种窗口分开，是因为它们对鼠标的要求相反：红边盖满整块屏幕，必须**穿透**点击;胶囊要能点「停止」。
// 胶囊窗口不加载任何 preload:按钮是一条 `mosael-computer-use://stop` 链接，主进程在 will-navigate 里
// 拦下它、取消导航、调 `onStop` —— 不开新的 IPC 通道，也不给这页任何能力。

const STOP_URL = "mosael-computer-use://stop";
/** 胶囊离菜单栏下沿的距离(和窗口内浮层的外边距同一档)。 */
const STATUS_GAP = 8;
const STATUS_WIDTH = 520;
const STATUS_HEIGHT = 32;
/** 量胶囊的实际尺寸(页面是我们自己生成的 data: URL,只回两个数)。 */
const PILL_SIZE_SCRIPT =
  "(() => { const r = document.querySelector('[data-status-pill]').getBoundingClientRect(); return [r.width, r.height]; })()";

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

const FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** 一圈红边：只描边，不填色，不接鼠标。 */
function computerUseBorderHtml() {
  return `<!doctype html><html><body style="margin:0;background:transparent;overflow:hidden">
  <div style="position:fixed;inset:0;border:3px solid #ef4444;outline:1px solid #fff;outline-offset:-4px;box-sizing:border-box"></div>
  </body></html>`;
}

/** 状态胶囊：红点 + 谁在操作 + 急停快捷键 + 「停止」。窗口会收紧到胶囊本身，所以不画阴影(会被窗口边裁掉)。 */
function computerUseStatusHtml({ label = "", hint = "", stop = "" } = {}) {
  return `<!doctype html><html><body style="margin:0;background:transparent;overflow:hidden;display:flex;justify-content:center;align-items:flex-start;font:12px/1.35 ${FONT}">
  <div data-status-pill style="display:flex;align-items:center;gap:8px;height:32px;padding:0 4px 0 12px;box-sizing:border-box;border:1px solid rgba(239,68,68,.55);border-radius:999px;background:rgba(17,20,24,.94);color:#f7f8fa;white-space:nowrap">
    <span style="width:7px;height:7px;flex:none;border-radius:999px;background:#ef4444"></span>
    <span style="font-weight:600;overflow:hidden;text-overflow:ellipsis">${escapeHtml(label)}</span>
    ${hint ? `<span style="color:rgba(247,248,250,.58)">${escapeHtml(hint)}</span>` : ""}
    ${stop ? `<a href="${STOP_URL}" style="display:flex;align-items:center;height:24px;padding:0 10px;border-radius:999px;background:rgba(239,68,68,.18);color:#fca5a5;font-weight:600;text-decoration:none;cursor:default">${escapeHtml(stop)}</a>` : ""}
  </div>
  </body></html>`;
}

const PASSIVE_WINDOW = {
  frame: false,
  transparent: true,
  hasShadow: false,
  resizable: false,
  movable: false,
  minimizable: false,
  maximizable: false,
  fullscreenable: false,
  skipTaskbar: true,
  focusable: false,
  show: false,
  // macOS 默认把窗口挤出菜单栏、按可见区域裁 —— 红边的下沿就是这么被推到屏幕外的。
  enableLargerThanScreen: true,
  webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false },
};

function createComputerUseOverlay(options = {}) {
  const BrowserWindow = options.BrowserWindow;
  const screen = options.screen;
  const read = (value) => (typeof value === "function" ? value() : value ?? "");
  const onStop = typeof options.onStop === "function" ? options.onStop : () => {};
  let windows = [];

  function open(bounds, html, { clickable }) {
    const overlay = new BrowserWindow({ ...PASSIVE_WINDOW, ...bounds });
    if (!clickable) overlay.setIgnoreMouseEvents(true);
    overlay.setAlwaysOnTop(true, "screen-saver");
    // 置顶之后再定一次位置：菜单栏那一层之上的窗口才不会被系统往下挪。
    overlay.setBounds(bounds);
    void overlay.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
    overlay.once("ready-to-show", () => overlay.showInactive());
    windows.push(overlay);
    return overlay;
  }

  function show() {
    if (!BrowserWindow || !screen || windows.length > 0) return;
    for (const display of screen.getAllDisplays()) {
      open({ ...display.bounds }, computerUseBorderHtml(), { clickable: false });
    }
    const primary = screen.getPrimaryDisplay();
    const area = primary.workArea;
    const width = Math.min(STATUS_WIDTH, area.width);
    const status = open(
      {
        x: Math.round(area.x + (area.width - width) / 2),
        y: area.y + STATUS_GAP,
        width,
        height: STATUS_HEIGHT,
      },
      computerUseStatusHtml({ label: read(options.label), hint: read(options.hint), stop: read(options.stopLabel) }),
      { clickable: true },
    );
    status.webContents.on("will-navigate", (event, url) => {
      event.preventDefault();
      if (url === STOP_URL) onStop();
    });
    // 窗口收紧到胶囊本身：留着透明的边角会挡住下面那条标题栏的点击。
    status.webContents.once("did-finish-load", () => {
      status.webContents
        .executeJavaScript(PILL_SIZE_SCRIPT)
        .then(([pillWidth, pillHeight]) => {
          if (status.isDestroyed() || !(pillWidth > 0 && pillHeight > 0)) return;
          const fitted = Math.min(Math.ceil(pillWidth), area.width);
          status.setBounds({
            x: Math.round(area.x + (area.width - fitted) / 2),
            y: area.y + STATUS_GAP,
            width: fitted,
            height: Math.ceil(pillHeight),
          });
        })
        .catch(() => undefined);
    });
  }

  function hide() {
    for (const overlay of windows) {
      try {
        overlay.destroy();
      } catch {
        /* 已经没了 */
      }
    }
    windows = [];
  }

  return { show, hide, count: () => windows.length };
}

module.exports = { createComputerUseOverlay, computerUseBorderHtml, computerUseStatusHtml, STOP_URL, PASSIVE_WINDOW };
