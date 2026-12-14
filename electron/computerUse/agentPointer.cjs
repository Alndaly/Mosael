/**
 * 代理指针：智能体动手时，屏幕上看得见的那只「手」(ADR 0123 P3 之后)。
 *
 * - **它不是系统光标。** 真鼠标只在接管时动;后台的辅助功能动作(按下、插字、整格替换)真鼠标一动不动，
 *   这枚指针照样滑到那个控件上 —— 人看得见「它在动哪儿」,也分得清哪只是自己的手。
 * - **先滑过去，再动手。** 从上一个落点沿直线滑到下一个(时长随距离，先快后慢);滑到了调用方才点下去。
 *   第一次出现就在落点淡入，不从屏幕角落飞过来。
 * - **标着名字。** 指针旁一颗「Mosael」胶囊;打字时胶囊里写「正在输入」。
 * - **只有一层窗口。** 一块透明窗口盖住指针所在的那块屏幕：不接鼠标、不抢焦点、置顶、所有空间可见;
 *   指针换到别的屏，窗口跟着挪过去。模型看到的帧是**按窗口**拍的(`screencapture -l`、`capturePage`),
 *   拍不进这块窗口;用户自己录屏时它在 —— 录下来就是「它在操作」的样子。
 * - **一次 act 期间一直在。** act 结束后停 `LINGER_MS` 再淡出;急停或「被控制中」熄灭时立刻收。
 *
 * 它只画，不判断：什么时候动、动到哪儿，由 computerSession 说了算。
 */

const { PASSIVE_WINDOW } = require("../computerUseOverlay.cjs");

/** act 结束后指针停多久再淡出。 */
const LINGER_MS = 1600;
/** 滑动时长的上下限(毫秒)。 */
const GLIDE_MIN_MS = 140;
const GLIDE_MAX_MS = 520;

/** 从 `from` 滑到 `to` 要多久:没有上一个落点(第一次出现)就不滑;否则随距离变长，有上下限。 */
function glideMs(from, to) {
  if (!from) return 0;
  const distance = Math.hypot(to.x - from.x, to.y - from.y);
  return Math.round(Math.min(GLIDE_MAX_MS, Math.max(GLIDE_MIN_MS, GLIDE_MIN_MS + distance * 0.3)));
}

const POINTER_HTML = `<!doctype html><html><body style="margin:0;background:transparent;overflow:hidden">
<style>
  #hand{position:absolute;left:0;top:0;opacity:0;will-change:transform;transition:opacity .18s ease-out}
  #hand.shown{opacity:1}
  #arrow{position:absolute;left:-2px;top:-2px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.35))}
  #name{position:absolute;left:16px;top:20px;padding:2px 8px;border-radius:999px;white-space:nowrap;
    background:rgb(239,68,68);color:#fff;font:600 11px/16px -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;
    box-shadow:0 1px 3px rgba(0,0,0,.3)}
  #ripple{position:absolute;left:-16px;top:-16px;width:32px;height:32px;border-radius:999px;
    border:2px solid rgba(239,68,68,.95);opacity:0;box-sizing:border-box}
  @keyframes cue{from{transform:scale(.3);opacity:.95}to{transform:scale(1.5);opacity:0}}
</style>
<div id="hand">
  <div id="ripple"></div>
  <svg id="arrow" width="24" height="26" viewBox="0 0 24 26">
    <path d="M3 1.5 L3 20.5 L8.2 15.9 L11.4 23 L14.4 21.7 L11.2 14.8 L18 14.8 Z"
          fill="rgb(239,68,68)" stroke="#ffffff" stroke-width="1.6" stroke-linejoin="round"/>
  </svg>
  <div id="name"></div>
</div>
<script>
  var hand = document.getElementById('hand');
  window.agent = {
    place: function (x, y) {
      hand.style.transition = 'opacity .18s ease-out';
      hand.style.transform = 'translate(' + x + 'px,' + y + 'px)';
      hand.classList.add('shown');
    },
    glide: function (x, y, ms) {
      hand.style.transition = 'opacity .18s ease-out, transform ' + ms + 'ms cubic-bezier(.2,.7,.2,1)';
      hand.style.transform = 'translate(' + x + 'px,' + y + 'px)';
      hand.classList.add('shown');
    },
    cue: function () {
      var ripple = document.getElementById('ripple');
      ripple.style.animation = 'none';
      void ripple.offsetWidth;
      ripple.style.animation = 'cue .7s ease-out 1';
    },
    label: function (text) { document.getElementById('name').textContent = text; },
    fade: function () { hand.classList.remove('shown'); },
  };
</script>
</body></html>`;

/**
 * @param {object} options
 * @param {new (options: object) => any} options.BrowserWindow Electron 的 BrowserWindow(测试里给替身)
 * @param {{getDisplayNearestPoint: (point: {x: number, y: number}) => {bounds: object}}} options.screen
 * @param {() => string} [options.name]  胶囊里的名字
 * @param {() => string} [options.typingLabel]  打字时胶囊里的字
 * @param {(ms: number) => Promise<void>} [options.wait]  等滑完(测试注入)
 * @param {Function} [options.setTimer]/[options.clearTimer]  淡出的定时器(测试注入)
 */
function createAgentPointer(options = {}) {
  const { BrowserWindow, screen } = options;
  const read = (value, fallback) => (typeof value === "function" ? value() : fallback);
  const wait = options.wait ?? ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  const setTimer = options.setTimer ?? setTimeout;
  const clearTimer = options.clearTimer ?? clearTimeout;
  let win = null;
  let ready = null;
  let display = null;
  /** 指针现在在哪(屏幕点);null = 没在显示。 */
  let at = null;
  let fadeTimer = null;

  const alive = () => win && !win.isDestroyed();
  const run = async (script) => {
    const target = win;
    if (!alive()) return;
    await ready;
    //: 等页面的这段时间里窗口可能已经收掉了。
    if (target !== win || target.isDestroyed()) return;
    await target.webContents.executeJavaScript(script).catch(() => undefined);
  };
  const name = () => read(options.name, "Mosael");

  /** 窗口盖住 `point` 所在的那块屏幕;换了屏就挪过去(返回 true = 换过屏)。 */
  function cover(point) {
    const bounds = screen.getDisplayNearestPoint(point).bounds;
    const key = `${bounds.x},${bounds.y},${bounds.width},${bounds.height}`;
    if (!alive()) {
      win = new BrowserWindow({ ...PASSIVE_WINDOW, ...bounds });
      win.setIgnoreMouseEvents(true);
      win.setAlwaysOnTop(true, "screen-saver");
      win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true, skipTransformProcessType: true });
      win.setBounds(bounds);
      ready = win.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(POINTER_HTML)}`).catch(() => undefined);
      display = key;
      return true;
    }
    if (display === key) return false;
    win.setBounds(bounds);
    display = key;
    return true;
  }

  /**
   * 滑到屏幕点 `point`,到了亮一圈。`durationMs` 给了就按它滑(拖动时和真拖同样长，且不等滑完)。
   * 返回时指针已经到了 —— 调用方这时再动手。
   */
  async function moveTo(point, { cue = true, durationMs = null } = {}) {
    if (!BrowserWindow || !screen || !point) return;
    if (fadeTimer !== null) {
      clearTimer(fadeTimer);
      fadeTimer = null;
    }
    const jumped = cover(point);
    const bounds = screen.getDisplayNearestPoint(point).bounds;
    const local = { x: Math.round(point.x - bounds.x), y: Math.round(point.y - bounds.y) };
    const ms = durationMs ?? (jumped ? 0 : glideMs(at, point));
    at = { x: point.x, y: point.y };
    win.showInactive();
    if (ms > 0) {
      await run(`window.agent.label(${JSON.stringify(name())});window.agent.glide(${local.x},${local.y},${ms})`);
      if (durationMs === null) await wait(ms);
    } else {
      await run(`window.agent.label(${JSON.stringify(name())});window.agent.place(${local.x},${local.y})`);
    }
    if (cue) await run("window.agent.cue()");
  }

  /** 打字时胶囊写「Mosael · 正在输入」,打完换回名字。指针不在时什么都不做。 */
  async function typing(active) {
    if (!at) return;
    const text = active ? `${name()} · ${read(options.typingLabel, "Typing")}` : name();
    await run(`window.agent.label(${JSON.stringify(text)})`);
  }

  /** 一次 act 做完：停一会儿再淡出(下一次 act 接着来，就接着从这儿滑)。 */
  function linger() {
    if (!at || fadeTimer !== null) return;
    fadeTimer = setTimer(() => {
      fadeTimer = null;
      hide();
    }, LINGER_MS);
    if (typeof fadeTimer?.unref === "function") fadeTimer.unref();
  }

  /** 立刻收(急停、「被控制中」熄灭)。下一次出现在落点淡入，不从这儿滑过去。 */
  function hide() {
    if (fadeTimer !== null) {
      clearTimer(fadeTimer);
      fadeTimer = null;
    }
    at = null;
    if (!alive()) return;
    void run("window.agent.fade()");
    win.hide();
  }

  function dispose() {
    hide();
    if (alive()) win.destroy();
    win = null;
  }

  return { moveTo, typing, linger, hide, dispose, position: () => at };
}

module.exports = { createAgentPointer, glideMs, LINGER_MS, POINTER_HTML };
