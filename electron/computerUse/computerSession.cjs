/**
 * Computer Use 的模型面(ADR 0123 P1 / P3):三个动词 `apps` / `observe` / `act`,压在两个驱动之上。
 *
 *   apps     有可见窗口的应用(含 Mosael 自己),纯读;
 *   observe  拍「一帧」:截图 + 控件树 + OCR 文字框，三者**同一套坐标**(这一帧的像素),同一个 `frame_id`;
 *   act      在一帧上按顺序做若干步，失败即停，做完再拍一帧。
 *
 * 驱动只管底层(`OwnWindowDriver` 管 Mosael 自己的窗口,`DesktopDriverMac` 管别的应用);
 * 「一帧」怎么合成、一步该怎么投递、落点怎么从帧像素 / 元素引用 / 一行 OCR 文字换算成驱动要的坐标，只在这里。
 *
 * 别的应用上，一步怎么投递由这里挑(P3):
 *
 *   ax        AX 原生动作 —— 按 ref 单击(AXPress)、按 ref 输入(在光标处插字)、set_value、menu。后台做，不抢前台;
 *   takeover  其余步骤：激活目标、发键鼠事件。一次 act 里第一处接管之前记下前台应用和指针，这一次 act 结束一律还回去。
 *
 * AX 动作被应用拒了(`ax_failed`)或接了没反应(`ax_no_effect`)就退到接管，结果里写明;元素没了、控件被禁用这类不退 ——
 * 换一种方式按下去只会按错。
 *
 * 别的空间里的窗口(全屏应用把它挤过去了)也能拍、能做:截图与 OCR 照常,菜单走 AX;但系统不给它的控件树,
 * 按位置的步骤要接管 —— 切到它的空间、做完切回来。
 *
 * 帧只活在本进程内存里(最多 `MAX_FRAMES` 张，过期 `FRAME_TTL_MS`)。控件引用 `e12` 跨帧稳定(见 refRegistry):
 * 同一个控件在后面的帧里还是同一个 ref,执行时按身份在当前的控件树里找回它。
 */
const crypto = require("node:crypto");

const { isAppWindow, isProtectedOwner } = require("./desktopDriverMac.cjs");
const { FRAME_BUDGET, REPLAY_BUDGET } = require("./frameBudget.cjs");
const { RefRegistry, identities } = require("./refRegistry.cjs");
const { typingPlan, atOnce } = require("./typingCadence.cjs");

const FRAME_TTL_MS = 120_000;
const MAX_FRAMES = 8;
const MAX_STEPS = 12;
const MAX_WAIT_MS = 15_000;
const TEXT_POLL_MS = 250;
const OPEN_WAIT_MS = 5_000;
const SETTLE_MS = 1_500;
const SETTLE_POLL_MS = 150;
/** 拖动默认多长(契约里没给 `duration_ms` 时)。 */
const DRAG_MS = 300;

const MOSAEL_TARGET = "mosael";

/** AX 动作这样失败时退到接管(应用拒了、接了没反应);别的失败(元素没了、被禁用)照实报。 */
const AX_FALLBACK_CODES = new Set(["ax_failed", "ax_no_effect"]);
/** 原生文字控件:Unicode 字符串事件进得去。别的接收者(投屏、画布、远程桌面)只认真实按键。 */
const TEXT_ROLES = new Set(["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"]);
/** 键盘上敲得出来的字(美式布局的可见字符、空格、换行、制表)—— 和 Swift `keyStroke` 是同一个范围。 */
const TYPEABLE = /^[\x20-\x7e\n\t]*$/;

class ComputerUseError extends Error {
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function centerOf(box) {
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

function contains(box, point) {
  return box && point.x >= box.x && point.y >= box.y && point.x < box.x + box.width && point.y < box.y + box.height;
}

function sameText(a, b) {
  return String(a || "").replace(/\s+/g, " ").trim().toLowerCase() === String(b || "").replace(/\s+/g, " ").trim().toLowerCase();
}

/**
 * 一行 OCR 文字 → 它的框。先找完全相同的一行，再找包含它的一行;必须**恰好一个**,
 * 否则把候选列出来让模型改用坐标或引用 —— 猜一个点下去比报错更糟。
 */
function ocrLineFor(frame, text) {
  if (!frame.ocrTaken) {
    throw new ComputerUseError("computer_text_needs_ocr", `This frame has no OCR text; observe with "ocr" in include, or use x/y or a ref.`);
  }
  const lines = frame.ocr;
  const exact = lines.filter((line) => sameText(line.text, text));
  const candidates = exact.length ? exact : lines.filter((line) => line.text.toLowerCase().includes(String(text).toLowerCase()));
  if (candidates.length === 1) return candidates[0];
  if (!candidates.length) {
    throw new ComputerUseError("computer_text_not_found", `No OCR line in this frame reads "${text}".`);
  }
  const listed = candidates.slice(0, 6).map((line) => `"${line.text}" at (${line.x},${line.y})`).join("; ");
  throw new ComputerUseError("computer_text_ambiguous", `"${text}" matches ${candidates.length} OCR lines: ${listed}. Use x/y or a ref.`);
}

/**
 * 控件树里属于某个窗口的那一支:按框(屏幕点)对上那个 AXWindow,交回「元素在不在这一支」的判断。
 * 对不上(窗口在别的空间、最小化)就是 null。同一个应用叠在同一处的别的窗口不会混进来。
 */
function windowBranch(elements, box) {
  const near = (a, b) => Math.abs(a - b) <= 2;
  const owner = elements.find((element) => element.role === "AXWindow" && element.frame
    && near(element.frame.x, box.x) && near(element.frame.y, box.y)
    && near(element.frame.width, box.width) && near(element.frame.height, box.height));
  if (!owner) return null;
  return (element) => element.path === owner.path || element.path.startsWith(`${owner.path}.`);
}

/** 交给 Swift 核对「还是不是那个元素」的那几项。 */
function axTarget(element) {
  return { path: element.path, expected: { role: element.role || "", title: element.title || "", identifier: element.identifier || "" } };
}

/** 没有代理指针时(测试、无界面)的替身:什么都不画。 */
const NO_POINTER = { moveTo: async () => {}, typing: async () => {}, linger: () => {} };

class ComputerSession {
  /**
   * @param {object} deps
   * @param {import("./ownWindowDriver.cjs").OwnWindowDriver} deps.ownWindow
   * @param {import("./desktopDriverMac.cjs").DesktopDriverMac | null} deps.desktop  只在 macOS 上有
   * @param {{readText(): string, writeText(text: string): void}} deps.clipboard
   * @param {(fn: () => any) => any} deps.guarded  每一步动作都包在它里面(急停挡着就抛错)
   * @param {ReturnType<typeof import("./agentPointer.cjs").createAgentPointer>} [deps.pointer]  代理指针(屏幕上看得见的那只手)
   * @param {number} [deps.ownPid]  本应用的 pid:它的窗口不算「别的应用」
   */
  constructor({ ownWindow, desktop, clipboard, guarded, pointer = NO_POINTER, ownPid = process.pid }) {
    this.ownWindow = ownWindow;
    this.desktop = desktop;
    this.clipboard = clipboard;
    this.guarded = guarded;
    this.pointer = pointer;
    this.ownPid = ownPid;
    this.frames = new Map();
    this.refs = new RefRegistry();
  }

  requireDesktop() {
    if (!this.desktop) throw new ComputerUseError("computer_platform_unsupported", "Operating other apps currently supports macOS only.");
    return this.desktop;
  }

  // ------------------------------------------------------------------ apps

  /**
   * 有窗口的应用(所有空间)。Mosael 自己排第一，用 `target: "mosael"` 指它。
   * 窗口的 `visible: false` = 在别的空间或最小化:照样能拍，只是没有控件树。
   */
  async apps() {
    const apps = [{ app: "Mosael", target: MOSAEL_TARGET, protected: false, windows: [] }];
    if (!this.desktop) return { apps };
    const byPid = new Map();
    for (const window of await this.desktop.windows()) {
      if (!isAppWindow(window) || window.pid === this.ownPid) continue;
      const entry = byPid.get(window.pid) ?? { app: window.owner, pid: window.pid, protected: false, windows: [] };
      entry.windows.push({
        window_id: window.id,
        title: window.title ?? "",
        width: Math.round(window.width),
        height: Math.round(window.height),
        visible: Boolean(window.onscreen),
      });
      byPid.set(window.pid, entry);
    }
    for (const entry of byPid.values()) {
      entry.protected = isProtectedOwner(entry.app);
      apps.push(entry);
    }
    return { apps };
  }

  // ------------------------------------------------------------------ target

  /**
   * `"mosael"` | `{app}` | `{window_id}` → 一个可拍的表面。按应用名找时取它最前面的那个窗口:
   * 当前空间里的优先(CGWindowList 本来就是从前到后排的),没有再取别的空间里的。
   */
  async resolveTarget(target) {
    if (target === MOSAEL_TARGET) return { kind: "mosael" };
    const desktop = this.requireDesktop();
    const listed = (await desktop.windows()).filter(isAppWindow);
    const windows = [...listed.filter((one) => one.onscreen), ...listed.filter((one) => !one.onscreen)];
    if (target && Number.isInteger(target.window_id)) {
      const window = windows.find((one) => one.id === target.window_id);
      if (!window) throw new ComputerUseError("computer_target_not_visible", `Window ${target.window_id} is gone.`);
      return { kind: "desktop", window };
    }
    if (target && typeof target.app === "string") {
      const window = windows.find((one) => sameText(one.owner, target.app));
      if (!window) {
        throw new ComputerUseError("computer_app_not_visible", `"${target.app}" has no window. Open it first (act step "open") or check computer_apps.`);
      }
      return { kind: "desktop", window };
    }
    throw new ComputerUseError("computer_target_invalid", 'target must be "mosael", {"app": name} or {"window_id": id}.');
  }

  // ------------------------------------------------------------------ observe

  /**
   * 拍一帧。`include` 选「回给模型什么」(截图 / 控件树 / OCR);截图总要拍 —— 坐标系和 OCR 都来自它。
   * 控件树缺辅助功能权限时不弹窗、不失败，在 `notes` 里说明，模型照样能按 OCR / 像素做。
   */
  async observe(target, include = ["screenshot", "tree", "ocr"]) {
    const surface = await this.resolveTarget(target);
    const frame = surface.kind === "mosael" ? await this.mosaelFrame(include) : await this.desktopFrame(surface.window, include);
    this.remember(frame);
    return this.describe(frame, include);
  }

  async mosaelFrame(include) {
    const shot = await this.ownWindow.observe({ budget: FRAME_BUDGET });
    const factor = shot.cssPerPixel ?? 1;
    const elements = shot.elements ?? [];
    const keys = identities(elements, (element) => element.name);
    const refs = this.refs.assign(MOSAEL_TARGET, keys);
    const tree = elements.map((element, index) => ({
      ref: refs[index],
      role: element.role,
      name: element.name,
      disabled: Boolean(element.disabled),
      x: Math.round(element.x / factor),
      y: Math.round(element.y / factor),
      width: Math.round(element.width / factor),
      height: Math.round(element.height / factor),
      token: element.token,
    }));
    const frame = {
      id: crypto.randomUUID(),
      at: Date.now(),
      surface: { kind: "mosael", app: "Mosael", title: "Mosael" },
      image: shot.image,
      width: shot.width,
      height: shot.height,
      cssPerPixel: factor,
      tree,
      ocr: [],
      notes: [],
    };
    if (include.includes("ocr") && this.desktop) {
      try {
        frame.ocr = (await this.desktop.ocrImage(frame.image)).lines;
        frame.ocrTaken = true;
      } catch (error) {
        frame.notes.push(`OCR failed: ${String(error?.message || error).slice(0, 160)}`);
      }
    }
    return frame;
  }

  async desktopFrame(window, include) {
    const desktop = this.requireDesktop();
    const shot = await desktop.captureWindow(window.id, { budget: FRAME_BUDGET, ocr: include.includes("ocr") });
    const capture = await desktop.captureFor(shot.captureId);
    const frame = {
      id: crypto.randomUUID(),
      at: Date.now(),
      surface: { kind: "desktop", app: shot.owner, pid: shot.pid, window_id: window.id, title: shot.title },
      captureId: shot.captureId,
      image: shot.image,
      width: shot.width,
      height: shot.height,
      tree: [],
      ocr: [],
      notes: [],
    };
    if (shot.ocr?.error) frame.notes.push(`OCR failed: ${shot.ocr.error}`);
    else if (shot.ocr) {
      frame.ocr = shot.ocr.lines;
      frame.ocrTaken = true;
    }
    if (include.includes("tree")) {
      const granted = await desktop.permissions().then((status) => Boolean(status.accessibility), () => false);
      if (!granted) {
        frame.notes.push("Accessibility permission is not granted, so there is no control tree; use OCR text or pixels, or ask the user to enable it.");
      } else {
        const scoped = this.treeInFrame(await desktop.accessibilityTree(shot.pid), capture, shot.pid);
        frame.tree = scoped.rows;
        if (!scoped.found && !window.onscreen) {
          frame.notes.push("This window is in another Space (or minimized), where macOS gives no control tree: use menu steps, OCR text or pixels. Steps by text or pixels bring it forward for a moment and switch back afterwards.");
        }
      }
    }
    return frame;
  }

  /**
   * AX 元素(屏幕点)→ 帧像素。只留**这个窗口自己**的子树(按框对上截图窗口的那个 AXWindow;同一个应用的别的窗口
   * 叠在同一处也不会混进来),再只留落在窗口里、有大小、有点内容的节点。身份按**整棵树**算(和执行时重读树找回它
   * 用的是同一份算法),ref 只发给留下来的这些。`found: false` = 树里没有这个窗口(在别的空间、最小化)。
   */
  treeInFrame(elements, capture, pid) {
    const inWindow = windowBranch(elements, capture);
    if (!inWindow) return { rows: [], found: false };
    const keys = identities(elements);
    const kept = [];
    elements.forEach((element, index) => {
      if (!inWindow(element)) return;
      const box = element.frame;
      if (!box || !(box.width > 0) || !(box.height > 0)) return;
      const x = Math.round((box.x - capture.x) * capture.scale);
      const y = Math.round((box.y - capture.y) * capture.scale);
      const width = Math.round(box.width * capture.scale);
      const height = Math.round(box.height * capture.scale);
      if (x + width <= 0 || y + height <= 0 || x >= capture.imageWidth || y >= capture.imageHeight) return;
      if (!element.title && !element.value && !/button|field|link|menu|tab|check|radio|popup|combo|text/i.test(element.role || "")) return;
      kept.push({ element, identity: keys[index], x, y, width, height });
    });
    const refs = this.refs.assign(`pid:${pid}`, kept.map((row) => row.identity));
    const rows = kept.map(({ element, identity, x, y, width, height }, index) => ({
      ref: refs[index],
      //: 有子角色就报子角色(`SearchField`、`CloseButton` 比 `TextField`、`Button` 说得清);身份仍按主角色算。
      role: String(element.subrole || element.role || "").replace(/^AX/, ""),
      name: element.title || "",
      ...(element.value ? { value: element.value } : {}),
      ...(element.settable ? { settable: true } : {}),
      x, y, width, height,
      element,
      identity,
    }));
    return { rows, found: true };
  }

  remember(frame) {
    this.frames.set(frame.id, frame);
    while (this.frames.size > MAX_FRAMES) this.frames.delete(this.frames.keys().next().value);
  }

  frameFor(frameId) {
    const frame = this.frames.get(String(frameId || ""));
    if (!frame || Date.now() - frame.at > FRAME_TTL_MS) {
      throw new ComputerUseError("computer_stale_frame", "That frame expired or is unknown; observe again.");
    }
    return frame;
  }

  /** 交给后端的那一份:不含内部字段(令牌、AX 原始节点、身份、capture_id)。 */
  describe(frame, include) {
    const strip = ({ token: _token, element: _element, identity: _identity, ...row }) => row;
    return {
      frame_id: frame.id,
      target: frame.surface,
      width: frame.width,
      height: frame.height,
      ...(include.includes("screenshot") ? { image: frame.image } : {}),
      ...(include.includes("tree") ? { tree: frame.tree.map(strip) } : {}),
      ...(include.includes("ocr") ? { ocr: frame.ocr } : {}),
      notes: frame.notes,
    };
  }

  // ------------------------------------------------------------------ act

  /**
   * 在一帧上做 `steps`(最多 `MAX_STEPS` 步),失败即停;做完之后无论成败都再拍一帧交回去。
   * `open` 只能单独一步、不要帧:要打开的应用这时可能还没有窗口，打开之后拍到的才是第一帧。
   * 这一次 act 里有步骤接管过前台，结束时(做完、失败、急停)一律还回去;`takeover` 写明抢没抢。
   * `replay` 时另拍动作前后两张小图，给确认卡的回放用。
   */
  async act(target, frameId, steps, { replay = false } = {}) {
    if (!Array.isArray(steps) || !steps.length || steps.length > MAX_STEPS) {
      throw new ComputerUseError("computer_steps_invalid", `steps must be 1 to ${MAX_STEPS} actions.`);
    }
    if (steps.some((step) => step.do === "open")) {
      if (steps.length !== 1) throw new ComputerUseError("computer_steps_invalid", "open must be the only step in its call.");
      return this.openAndObserve(target, steps[0].path_or_url);
    }
    const surface = await this.resolveTarget(target);
    const frame = this.frameFor(frameId);
    if (!this.sameSurface(frame, surface)) {
      throw new ComputerUseError("computer_frame_mismatch", "That frame belongs to a different window; observe this target first.");
    }
    const before = replay ? await this.replayShot(surface) : null;
    const results = [];
    const run = { takeover: null };
    let failed = null;
    let restored = null;
    try {
      for (const [index, step] of steps.entries()) {
        try {
          const outcome = await this.guarded(() => this.runStep(surface, frame, step, run));
          results.push({ index, do: step.do, ok: true, ...outcome });
        } catch (error) {
          failed = { index, do: step.do, ok: false, error: String(error?.message || error), code: error?.code || "" };
          results.push(failed);
          break;
        }
      }
    } finally {
      this.pointer.linger();
      if (run.takeover) {
        restored = await this.release(run.takeover);
        if (surface.kind === "desktop") await this.settle(surface.window.id);
      }
    }
    const after = replay ? await this.replayShot(surface) : null;
    return {
      steps: results,
      completed: !failed,
      takeover: Boolean(run.takeover),
      ...(restored?.error ? { restore_error: restored.error } : {}),
      frame: await this.observeAfter(target),
      ...(replay ? { replay: { at: new Date().toISOString(), before, after } } : {}),
    };
  }

  /** 动作之后的那一帧。拍不到(窗口关了)不算动作失败，把原因交回去。 */
  async observeAfter(target) {
    try {
      return await this.observe(target);
    } catch (error) {
      return { error: String(error?.message || error), code: error?.code || "" };
    }
  }

  /** 在后台启动目标应用(不抢前台),等它出现一个窗口(最多 `OPEN_WAIT_MS`;可能开在别的空间),再拍第一帧。 */
  async openAndObserve(target, pathOrUrl = "") {
    if (target === MOSAEL_TARGET) {
      throw new ComputerUseError("computer_open_mosael", "Mosael is already open; open applies to other apps.");
    }
    const desktop = this.requireDesktop();
    const app = typeof target?.app === "string" ? target.app : (await this.resolveTarget(target)).window.owner;
    let step;
    try {
      await this.guarded(() => desktop.launch(app, pathOrUrl || ""));
      step = { index: 0, do: "open", ok: true, app };
    } catch (error) {
      step = { index: 0, do: "open", ok: false, error: String(error?.message || error), code: error?.code || "" };
      return { steps: [step], completed: false, takeover: false, frame: null };
    }
    const started = Date.now();
    while (Date.now() - started < OPEN_WAIT_MS) {
      const opened = (await desktop.windows()).find((one) => isAppWindow(one) && sameText(one.owner, app));
      if (opened) {
        //: 刚启动的应用窗口还在动画里，拍出来的帧下一步就会被判「窗口挪过」。
        await this.settle(opened.id);
        break;
      }
      await sleep(TEXT_POLL_MS);
    }
    return { steps: [step], completed: true, takeover: false, frame: await this.observeAfter({ app }) };
  }

  sameSurface(frame, surface) {
    if (surface.kind === "mosael") return frame.surface.kind === "mosael";
    return frame.surface.kind === "desktop" && frame.surface.window_id === surface.window.id;
  }

  /** 回放用的一张小图:`{image, width, height}`,拍不到就是 `{error}`(不让回放拖垮动作本身)。 */
  async replayShot(surface) {
    try {
      const shot = surface.kind === "mosael"
        ? await this.ownWindow.observe({ budget: REPLAY_BUDGET })
        : await this.requireDesktop().captureWindowImage(surface.window.id, REPLAY_BUDGET);
      return { image: shot.image, width: shot.width, height: shot.height };
    } catch (error) {
      return { error: String(error?.message || error) };
    }
  }

  async runStep(surface, frame, step, run) {
    switch (step.do) {
      case "wait":
        return step.text ? this.waitForText(surface, frame, step.text, step.timeout_ms) : this.pause(step.ms);
      case "verify":
        return this.verifyText(surface, frame, step.text, Boolean(step.absent));
      case "clipboard_read":
        return { text: this.clipboard.readText() };
      case "clipboard_write":
        this.clipboard.writeText(String(step.text ?? ""));
        return {};
      default:
        return surface.kind === "mosael" ? this.actInMosael(frame, step) : this.actOnDesktop(surface, frame, step, run);
    }
  }

  async pause(ms) {
    const waited = Math.max(0, Math.min(MAX_WAIT_MS, Number(ms) || 0));
    await sleep(waited);
    return { waited_ms: waited };
  }

  // ---- Mosael 自己的窗口(webContents 的可信输入：本来就不抢前台)

  /** 帧像素 / 引用 / OCR 行 → 窗口 CSS 像素。 */
  async mosaelPoint(frame, at) {
    if (at.ref) {
      const row = frame.tree.find((one) => one.ref === at.ref);
      if (!row) throw new ComputerUseError("computer_ref_unknown", `${at.ref} is not in this frame.`);
      const element = await this.ownWindow.resolveElement(row.token);
      return { x: element.x, y: element.y };
    }
    const pixel = at.text ? centerOf(ocrLineFor(frame, at.text)) : { x: at.x, y: at.y };
    if (!(pixel.x >= 0 && pixel.y >= 0 && pixel.x < frame.width && pixel.y < frame.height)) {
      throw new ComputerUseError("computer_coordinate_invalid", `(${pixel.x}, ${pixel.y}) is outside the ${frame.width}×${frame.height} frame.`);
    }
    return { x: Math.round(pixel.x * frame.cssPerPixel), y: Math.round(pixel.y * frame.cssPerPixel) };
  }

  /**
   * Mosael 自己的窗口：坐标是页面 CSS 像素。每个有落点的动作先让代理指针滑到那儿(屏幕点 = 窗口内容原点 + CSS 坐标),
   * 到了再动手;打字一个字一个字地送(`typingPlan`)。
   */
  async actInMosael(frame, step) {
    const at = (where) => this.mosaelPoint(frame, where);
    const reach = async (point) => this.pointer.moveTo(await this.ownWindow.screenPoint(point));
    const via = "window";
    switch (step.do) {
      case "click": {
        const point = await at(step);
        await reach(point);
        await this.ownWindow.act({ kind: "click", ...point, button: step.button, clickCount: step.count, modifiers: step.modifiers });
        return { via, point };
      }
      case "hover": {
        const point = await at(step);
        await reach(point);
        await this.ownWindow.act({ kind: "hover", ...point, modifiers: step.modifiers });
        return { via, point };
      }
      case "type": {
        if (step.x !== undefined || step.ref || step.at_text) {
          const point = await at({ x: step.x, y: step.y, ref: step.ref, text: step.at_text });
          await reach(point);
          await this.ownWindow.act({ kind: "click", ...point });
        }
        await this.typing(() => this.ownWindow.act({ kind: "type", typing: typingPlan(step.text) }));
        return { via };
      }
      case "press":
        await this.ownWindow.act({ kind: "key", key: step.key, modifiers: step.modifiers, holdMs: step.hold_ms });
        return { via };
      case "scroll": {
        const point = step.x !== undefined || step.ref || step.at_text
          ? await at({ x: step.x, y: step.y, ref: step.ref, text: step.at_text })
          : { x: Math.round(frame.width * frame.cssPerPixel / 2), y: Math.round(frame.height * frame.cssPerPixel / 2) };
        await reach(point);
        await this.ownWindow.act({ kind: "scroll", ...point, dx: step.dx, dy: step.dy });
        return { via, point };
      }
      case "drag": {
        const from = await at(step.from);
        const to = await at(step.to);
        const durationMs = step.duration_ms ?? DRAG_MS;
        await reach(from);
        //: 指针和真拖同时走、同样长 —— 不等它滑完再拖。
        void this.pointer.moveTo(await this.ownWindow.screenPoint(to), { cue: false, durationMs });
        await this.ownWindow.act({ kind: "drag", fromX: from.x, fromY: from.y, toX: to.x, toY: to.y, durationMs });
        return { via, from, to };
      }
      case "set_value":
      case "menu":
        throw new ComputerUseError("computer_step_unsupported", `${step.do} works on other apps; in Mosael use click and type.`);
      default:
        throw new ComputerUseError("computer_step_unknown", `Unknown step: ${step.do}`);
    }
  }

  /** 打字期间指针旁的胶囊写「正在输入」。 */
  async typing(send) {
    await this.pointer.typing(true);
    try {
      return await send();
    } finally {
      await this.pointer.typing(false);
    }
  }

  // ---- 别的应用

  /**
   * 帧里的一个 ref → 这个控件**现在**的样子:重读控件树，按身份找回它(挪了、滚了照样找得到)。
   * 找不到就是它消失了或改了名 —— 拒，不猜。
   */
  async locate(frame, ref) {
    const row = frame.tree.find((one) => one.ref === ref);
    if (!row) throw new ComputerUseError("computer_ref_unknown", `${ref} is not in this frame.`);
    const elements = await this.requireDesktop().accessibilityTree(frame.surface.pid);
    const index = identities(elements).indexOf(row.identity);
    if (index < 0) {
      const name = [row.name, row.role].filter(Boolean).join(" ");
      throw new ComputerUseError("computer_stale_element", `${ref}${name ? ` (${name})` : ""} is gone or was renamed; observe again.`);
    }
    return elements[index];
  }

  /** 一个控件的中心(屏幕点)—— 接管时往哪儿点。 */
  centerOfElement(ref, element) {
    const box = element.frame;
    if (!box || !(box.width > 0) || !(box.height > 0)) {
      throw new ComputerUseError("computer_target_has_no_frame", `${ref} has no on-screen box to click.`);
    }
    return centerOf(box);
  }

  /** 帧像素 / 引用 / OCR 行 → 屏幕点。像素与 OCR 落点要求窗口没挪(按旧图换算的点会落在别处);引用不要求。 */
  async desktopPoint(frame, at) {
    if (at.ref) return this.centerOfElement(at.ref, await this.locate(frame, at.ref));
    const desktop = this.requireDesktop();
    const capture = await desktop.captureFor(frame.captureId);
    const pixel = at.text ? centerOf(ocrLineFor(frame, at.text)) : { x: at.x, y: at.y };
    return desktop.capturePoint(capture, pixel.x, pixel.y, `(${pixel.x}, ${pixel.y}) is outside the ${frame.width}×${frame.height} frame.`);
  }

  /** 试一次 AX 动作。应用拒了 / 没反应 → `{ok: false, reason}`,由调用方退到接管;别的失败照实抛。 */
  async tryAx(pid, request) {
    try {
      return { ok: true, result: await this.requireDesktop().axAct(pid, request) };
    } catch (error) {
      if (AX_FALLBACK_CODES.has(error?.code)) return { ok: false, reason: String(error.message || error.code) };
      throw error;
    }
  }

  /** 接管:这一次 act 里第一次要用键鼠事件时，记下当时的前台应用和指针(激活目标在 Swift `perform` 里做)。 */
  /**
   * 后台动作(真鼠标不动)前，代理指针滑到那个控件上 —— 人看得见它在动哪儿。
   * 只在那个点**屏幕上看得见目标窗口**时出来：窗口在别的空间、或那一处被别的窗口挡着，指针会指着别的东西，
   * 不如不出。窗口清单按前后顺序排(最前的在先),落点所在的第一个普通窗口就是看得见的那个。
   */
  async reachInBackground(surface, ref, element) {
    const point = this.centerOfElement(ref, element);
    const windows = await this.requireDesktop().windows();
    const seen = windows.find((one) => one.layer === 0 && one.onscreen && contains(one, point));
    if (seen?.id !== surface.window.id) return;
    await this.pointer.moveTo(point);
  }

  async takeover(run) {
    if (!run.takeover) run.takeover = await this.requireDesktop().frontState();
  }

  /**
   * 等一个窗口停稳(连续两次读到的位置一样,最多 `SETTLE_MS`)。还原时切回原来的空间有一段滑动动画，
   * 动画里的窗口拍不出图 —— 动作之后那一帧要等它停下来再拍。
   */
  async settle(windowId) {
    const started = Date.now();
    let last = "";
    while (Date.now() - started < SETTLE_MS) {
      const window = (await this.requireDesktop().windows()).find((one) => one.id === windowId);
      const now = window ? `${window.x},${window.y},${window.width},${window.height},${window.onscreen}` : "gone";
      if (now === last) return;
      last = now;
      await sleep(SETTLE_POLL_MS);
    }
  }

  /** 还回去。做不到不算这一次 act 失败，原因写进结果的 restore_error。 */
  async release(state) {
    try {
      const restored = await this.requireDesktop().restore(state);
      if (restored?.activated === false) return { error: "Could not bring the previous app back to the front." };
      return restored;
    } catch (error) {
      return { error: String(error?.message || error) };
    }
  }

  /**
   * `type` 用哪种方式把字送进去(模型给了 `via` 就照办)。按**接收者**挑:
   * 原生文字控件 → `unicode`;别的(投屏、画布、远程屏幕)只认真实按键 → 敲得出来就 `keys`,敲不出来就 `paste`。
   * 接收者 = 按 ref 找到的控件 / 落点下最深的那个控件 / 应用当前的焦点。
   */
  async inputMode(pid, step, { element = null, point = null } = {}) {
    if (step.via && step.via !== "auto") return step.via;
    let receiver = element;
    if (!receiver) {
      const elements = await this.requireDesktop().accessibilityTree(pid).catch(() => []);
      receiver = point
        ? elements.filter((one) => contains(one.frame, point)).at(-1)
        : elements.find((one) => one.focused);
    }
    if (receiver && TEXT_ROLES.has(receiver.role)) return "unicode";
    return TYPEABLE.test(step.text) ? "keys" : "paste";
  }

  async actOnDesktop(surface, frame, step, run) {
    const desktop = this.requireDesktop();
    const pid = surface.window.pid;
    const center = () => this.desktopPoint(frame, { x: Math.floor(frame.width / 2), y: Math.floor(frame.height / 2) });
    const hasTarget = (where) => where && (where.x !== undefined || where.ref || where.text);
    //: 接管：指针先滑到落点(拖动时和真拖同时走),到了再真的动手。
    const pointer = async (request, extra = {}) => {
      await this.takeover(run);
      if (request.action === "drag") {
        await this.pointer.moveTo(request.point);
        void this.pointer.moveTo(request.toPoint, { cue: false, durationMs: request.durationMs });
      } else {
        await this.pointer.moveTo(request.point, { cue: request.action !== "hover" });
      }
      const send = () => desktop.perform({ pid, button: "left", clickCount: 1, modifiers: [], typing: [], dx: 0, dy: 0, ...request });
      await (request.action === "type" ? this.typing(send) : send());
      return { via: "takeover", point: request.point, ...extra };
    };
    switch (step.do) {
      case "click": {
        const plain = (step.button ?? "left") === "left" && (step.count ?? 1) === 1 && !(step.modifiers ?? []).length;
        if (step.ref && plain) {
          const element = await this.locate(frame, step.ref);
          if (element.press) await this.reachInBackground(surface, step.ref, element);
          const pressed = element.press ? await this.tryAx(pid, { action: "press", ...axTarget(element) }) : null;
          if (pressed?.ok) return { via: "ax" };
          return pointer({ action: "click", point: this.centerOfElement(step.ref, element) }, pressed ? { ax_fallback: pressed.reason } : {});
        }
        return pointer({ action: "click", point: await this.desktopPoint(frame, step), button: step.button ?? "left", clickCount: step.count ?? 1, modifiers: step.modifiers ?? [] });
      }
      case "hover":
        return pointer({ action: "hover", point: await this.desktopPoint(frame, step), modifiers: step.modifiers ?? [] });
      case "type":
        return this.typeOnDesktop(surface, frame, step, pointer, center);
      case "set_value": {
        const element = await this.locate(frame, step.ref);
        if (!element.settable) {
          throw new ComputerUseError("computer_not_settable", `${step.ref} doesn't take a value; click it and type instead.`);
        }
        await this.reachInBackground(surface, step.ref, element);
        //: 整格替换也是一个字一个字写进去的(每一下写入到这里为止的前缀),最后读回核对。
        const result = await this.typing(() => desktop.axAct(pid, { action: "set_value", ...axTarget(element), typing: typingPlan(step.value) }));
        return { via: "ax", value: result.value };
      }
      case "menu":
        return this.menuOnDesktop(pid, step, run);
      case "press":
        return pointer({ action: "key", point: await center(), key: step.key, modifiers: step.modifiers ?? [], holdMs: step.hold_ms ?? 0, clickTarget: false });
      case "scroll": {
        const where = { x: step.x, y: step.y, ref: step.ref, text: step.at_text };
        return pointer({ action: "scroll", point: hasTarget(where) ? await this.desktopPoint(frame, where) : await center(), dx: step.dx ?? 0, dy: step.dy ?? 0 });
      }
      case "drag":
        return pointer({
          action: "drag",
          point: await this.desktopPoint(frame, step.from),
          toPoint: await this.desktopPoint(frame, step.to),
          durationMs: step.duration_ms ?? DRAG_MS,
        });
      default:
        throw new ComputerUseError("computer_step_unknown", `Unknown step: ${step.do}`);
    }
  }

  /**
   * 选菜单：先在后台按;菜单项灰着(`ax_disabled`)而应用不在前台时，多半只是因为它没有主窗口 ——
   * 菜单命令作用于应用的主窗口。这时接管：把应用切到前台再按同一项(做完照常还回去);切过去还灰着就照实报。
   */
  async menuOnDesktop(pid, step, run) {
    const desktop = this.requireDesktop();
    try {
      return { via: "ax", menu: (await desktop.axAct(pid, { action: "menu", path: step.path })).menu };
    } catch (error) {
      if (error?.code !== "ax_disabled") throw error;
      //: 已经在前台还灰着 —— 真的不可用，照实报。
      if ((await desktop.frontState()).pid === pid) throw error;
      await this.takeover(run);
      const result = await desktop.axAct(pid, { action: "menu", path: step.path, activate: true });
      return { via: "takeover", menu: result.menu, ax_fallback: "the menu item is disabled while the app is in the background" };
    }
  }

  /** 输入：按 ref 且控件能插字 → AX(后台);否则点一下落点(若给了)再按挑好的方式送字(接管)。 */
  async typeOnDesktop(surface, frame, step, pointer, center) {
    const pid = surface.window.pid;
    const via = step.via ?? "auto";
    let element = null;
    let fallback = null;
    if (step.ref) {
      element = await this.locate(frame, step.ref);
      if ((via === "auto" || via === "ax") && element.insertable) {
        await this.reachInBackground(surface, step.ref, element);
        const inserted = await this.typing(() => this.tryAx(pid, { action: "insert_text", ...axTarget(element), typing: typingPlan(step.text) }));
        if (inserted.ok) return { via: "ax" };
        fallback = inserted.reason;
      }
    }
    if (via === "ax") {
      throw new ComputerUseError("computer_ax_unavailable", fallback
        ? `Typing through accessibility didn't work here (${fallback}); use via "auto".`
        : `via "ax" needs a ref to a text field that accepts typing; use via "auto".`);
    }
    const where = { x: step.x, y: step.y, ref: step.ref, text: step.at_text };
    const clickTarget = Boolean(step.x !== undefined || step.ref || step.at_text);
    const point = element ? this.centerOfElement(step.ref, element) : clickTarget ? await this.desktopPoint(frame, where) : await center();
    const textMode = await this.inputMode(pid, step, { element, point: clickTarget ? point : null });
    //: 粘贴本来就是一下;别的方式一个字一个字地送。
    const typing = textMode === "paste" ? atOnce(step.text) : typingPlan(step.text);
    return pointer({ action: "type", point, typing, clickTarget, textMode }, { input: textMode, ...(fallback ? { ax_fallback: fallback } : {}) });
  }

  // ---- 等与验(读，不动手)

  /** 这段文字现在在不在(只看这个窗口):Mosael 读 DOM;别的应用先读这个窗口的控件树，没有就重拍一张做 OCR。 */
  async textVisible(surface, text) {
    if (surface.kind === "mosael") return (await this.ownWindow.verifyText(text, false)).ok;
    const desktop = this.requireDesktop();
    const tree = await desktop.accessibilityTree(surface.window.pid).catch(() => []);
    const inWindow = windowBranch(tree, surface.window) ?? (() => false);
    const inTree = tree.some((element) => inWindow(element)
      && [element.title, element.value].some((part) => typeof part === "string" && part.includes(text)));
    if (inTree) return true;
    const shot = await desktop.captureWindow(surface.window.id, { budget: FRAME_BUDGET, ocr: true });
    return (shot.ocr?.lines ?? []).some((line) => line.text.includes(text));
  }

  async verifyText(surface, _frame, text, absent) {
    const found = await this.textVisible(surface, String(text || ""));
    const ok = absent ? !found : found;
    if (!ok) {
      throw new ComputerUseError("computer_verify_failed", absent ? `"${text}" is still visible.` : `"${text}" is not visible.`);
    }
    return { found };
  }

  async waitForText(surface, _frame, text, timeoutMs) {
    const limit = Math.max(TEXT_POLL_MS, Math.min(MAX_WAIT_MS, Number(timeoutMs) || 5000));
    const started = Date.now();
    for (;;) {
      if (await this.textVisible(surface, String(text || ""))) return { waited_ms: Date.now() - started };
      if (Date.now() - started >= limit) {
        throw new ComputerUseError("computer_wait_timeout", `"${text}" did not appear within ${limit} ms.`);
      }
      await sleep(TEXT_POLL_MS);
    }
  }
}

module.exports = { ComputerSession, ComputerUseError, MOSAEL_TARGET, MAX_STEPS, ocrLineFor };
