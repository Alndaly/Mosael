/**
 * Computer Use 的模型面(ADR 0123 P1):三个动词 `apps` / `observe` / `act`,压在两个驱动之上。
 *
 *   apps     有可见窗口的应用(含 Mosael 自己),纯读;
 *   observe  拍「一帧」:截图 + 控件树 + OCR 文字框，三者**同一套坐标**(这一帧的像素),同一个 `frame_id`;
 *   act      在一帧上按顺序做若干步，失败即停，做完再拍一帧。
 *
 * 驱动只管底层(`OwnWindowDriver` 管 Mosael 自己的窗口,`DesktopDriverMac` 管别的应用);
 * 「一帧」怎么合成、一步的落点怎么从帧像素 / 元素引用 / 一行 OCR 文字换算成驱动要的坐标，只在这里。
 *
 * 帧只活在本进程内存里(最多 `MAX_FRAMES` 张，过期 `FRAME_TTL_MS`):它是「刚才看到的那样」,
 * 不是可以长期引用的东西。每一步动作之前都会复核帧还作数(窗口没挪、元素没变)。
 */
const crypto = require("node:crypto");

const { isProtectedOwner } = require("./desktopDriverMac.cjs");

/** 帧的长边上限。模型接口会把更大的图缩小，而缩小之后它给的坐标就不是我们的像素了。 */
const MAX_FRAME_EDGE = 1568;
const FRAME_TTL_MS = 120_000;
const MAX_FRAMES = 8;
const MAX_STEPS = 12;
const MAX_WAIT_MS = 15_000;
const TEXT_POLL_MS = 250;
const OPEN_WAIT_MS = 5_000;
/** 回放小图的长边:够看清点在了哪儿，又不至于把会话目录撑大。 */
const REPLAY_EDGE = 1280;

const MOSAEL_TARGET = "mosael";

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

class ComputerSession {
  /**
   * @param {object} deps
   * @param {import("./ownWindowDriver.cjs").OwnWindowDriver} deps.ownWindow
   * @param {import("./desktopDriverMac.cjs").DesktopDriverMac | null} deps.desktop  只在 macOS 上有
   * @param {{readText(): string, writeText(text: string): void}} deps.clipboard
   * @param {(fn: () => any) => any} deps.guarded  每一步动作都包在它里面(急停挡着就抛错)
   * @param {(point: {x: number, y: number}) => void} [deps.showPointer]  别的应用上的动作落点(屏幕点)
   * @param {object} [deps.cursor]  Mosael 窗口里的指针提示
   * @param {number} [deps.ownPid]  本应用的 pid:它的窗口不算「别的应用」
   */
  constructor({ ownWindow, desktop, clipboard, guarded, showPointer = () => {}, cursor = null, ownPid = process.pid }) {
    this.ownWindow = ownWindow;
    this.desktop = desktop;
    this.clipboard = clipboard;
    this.guarded = guarded;
    this.showPointer = showPointer;
    this.cursor = cursor;
    this.ownPid = ownPid;
    this.frames = new Map();
  }

  requireDesktop() {
    if (!this.desktop) throw new ComputerUseError("computer_platform_unsupported", "Operating other apps currently supports macOS only.");
    return this.desktop;
  }

  // ------------------------------------------------------------------ apps

  /** 有可见窗口的应用。Mosael 自己排第一，用 `target: "mosael"` 指它。 */
  async apps() {
    const apps = [{ app: "Mosael", target: MOSAEL_TARGET, protected: false, windows: [] }];
    if (!this.desktop) return { apps };
    const byPid = new Map();
    for (const window of await this.desktop.windows()) {
      if (!window.onscreen || !(window.width > 0) || !(window.height > 0) || window.layer !== 0) continue;
      if (window.pid === this.ownPid) continue;
      const entry = byPid.get(window.pid) ?? { app: window.owner, pid: window.pid, protected: false, windows: [] };
      entry.windows.push({ window_id: window.id, title: window.title ?? "", width: Math.round(window.width), height: Math.round(window.height) });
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
   * `"mosael"` | `{app}` | `{window_id}` → 一个可拍的表面。按应用名找时取它最前面的那个窗口
   * (CGWindowList 本来就是从前到后排的)。
   */
  async resolveTarget(target) {
    if (target === MOSAEL_TARGET) return { kind: "mosael" };
    const desktop = this.requireDesktop();
    const windows = (await desktop.windows()).filter((one) => one.onscreen && one.layer === 0 && one.width > 0 && one.height > 0);
    if (target && Number.isInteger(target.window_id)) {
      const window = windows.find((one) => one.id === target.window_id);
      if (!window) throw new ComputerUseError("computer_target_not_visible", `Window ${target.window_id} is not visible.`);
      return { kind: "desktop", window };
    }
    if (target && typeof target.app === "string") {
      const window = windows.find((one) => sameText(one.owner, target.app));
      if (!window) {
        throw new ComputerUseError("computer_app_not_visible", `"${target.app}" has no visible window. Open it first (act step "open") or check computer_apps.`);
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
    const frame = surface.kind === "mosael" ? await this.mosaelFrame() : await this.desktopFrame(surface.window, include);
    if (include.includes("ocr") && this.desktop) {
      try {
        frame.ocr = (await this.desktop.ocrImage(frame.image)).lines;
        frame.ocrTaken = true;
      } catch (error) {
        frame.notes.push(`OCR failed: ${String(error?.message || error).slice(0, 160)}`);
      }
    }
    this.remember(frame);
    return this.describe(frame, include);
  }

  async mosaelFrame() {
    const shot = await this.ownWindow.observe({ maxEdge: MAX_FRAME_EDGE });
    const factor = shot.cssPerPixel ?? 1;
    const tree = (shot.elements ?? []).map((element, index) => ({
      ref: `e${index + 1}`,
      role: element.role,
      name: element.name,
      disabled: Boolean(element.disabled),
      x: Math.round(element.x / factor),
      y: Math.round(element.y / factor),
      width: Math.round(element.width / factor),
      height: Math.round(element.height / factor),
      token: element.token,
    }));
    return {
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
  }

  async desktopFrame(window, include) {
    const desktop = this.requireDesktop();
    const shot = await desktop.captureWindow(window.id, { maxDimension: MAX_FRAME_EDGE });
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
    if (include.includes("tree")) {
      const granted = await desktop.permissions().then((status) => Boolean(status.accessibility), () => false);
      if (!granted) {
        frame.notes.push("Accessibility permission is not granted, so there is no control tree; use OCR text or pixels, or ask the user to enable it.");
      } else {
        frame.tree = this.treeInFrame(await desktop.accessibilityTree(shot.pid), capture);
      }
    }
    return frame;
  }

  /** AX 元素(屏幕点)→ 帧像素;只留落在这个窗口里、有大小、有点内容的节点。 */
  treeInFrame(elements, capture) {
    const rows = [];
    for (const element of elements) {
      const box = element.frame;
      if (!box || !(box.width > 0) || !(box.height > 0)) continue;
      const x = Math.round((box.x - capture.x) * capture.scale);
      const y = Math.round((box.y - capture.y) * capture.scale);
      const width = Math.round(box.width * capture.scale);
      const height = Math.round(box.height * capture.scale);
      if (x + width <= 0 || y + height <= 0 || x >= capture.imageWidth || y >= capture.imageHeight) continue;
      if (!element.title && !element.value && !/button|field|link|menu|tab|check|radio|popup|combo/i.test(element.role || "")) continue;
      rows.push({
        ref: `e${rows.length + 1}`,
        role: String(element.role || "").replace(/^AX/, ""),
        name: element.title || "",
        ...(element.value ? { value: element.value } : {}),
        x, y, width, height,
        element,
      });
    }
    return rows;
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

  /** 交给后端的那一份:不含内部字段(令牌、AX 原始节点、capture_id)。 */
  describe(frame, include) {
    const strip = ({ token: _token, element: _element, ...row }) => row;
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
    let failed = null;
    for (const [index, step] of steps.entries()) {
      try {
        const outcome = await this.guarded(() => this.runStep(surface, frame, step));
        results.push({ index, do: step.do, ok: true, ...outcome });
      } catch (error) {
        failed = { index, do: step.do, ok: false, error: String(error?.message || error), code: error?.code || "" };
        results.push(failed);
        break;
      }
    }
    const after = replay ? await this.replayShot(surface) : null;
    return {
      steps: results,
      completed: !failed,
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

  /** 启动或切到目标应用，等它出现一个窗口(最多 `OPEN_WAIT_MS`),再拍第一帧。 */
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
      return { steps: [step], completed: false, frame: null };
    }
    const started = Date.now();
    while (Date.now() - started < OPEN_WAIT_MS) {
      const visible = (await desktop.windows()).some((one) => one.onscreen && one.layer === 0 && sameText(one.owner, app));
      if (visible) break;
      await sleep(TEXT_POLL_MS);
    }
    return { steps: [step], completed: true, frame: await this.observeAfter({ app }) };
  }

  sameSurface(frame, surface) {
    if (surface.kind === "mosael") return frame.surface.kind === "mosael";
    return frame.surface.kind === "desktop" && frame.surface.window_id === surface.window.id;
  }

  /** 回放用的一张小图:`{image, width, height}`,拍不到就是 `{error}`(不让回放拖垮动作本身)。 */
  async replayShot(surface) {
    try {
      const shot = surface.kind === "mosael"
        ? await this.ownWindow.observe({ maxEdge: REPLAY_EDGE })
        : await this.requireDesktop().captureWindowImage(surface.window.id, REPLAY_EDGE);
      return { image: shot.image, width: shot.width, height: shot.height };
    } catch (error) {
      return { error: String(error?.message || error) };
    }
  }

  async runStep(surface, frame, step) {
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
        return surface.kind === "mosael" ? this.actInMosael(frame, step) : this.actOnDesktop(surface, frame, step);
    }
  }

  async pause(ms) {
    const waited = Math.max(0, Math.min(MAX_WAIT_MS, Number(ms) || 0));
    await sleep(waited);
    return { waited_ms: waited };
  }

  // ---- Mosael 自己的窗口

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

  async actInMosael(frame, step) {
    const cursor = this.cursor;
    const at = (where) => this.mosaelPoint(frame, where);
    switch (step.do) {
      case "click": {
        const point = await at(step);
        await this.ownWindow.act({ kind: "click", ...point, button: step.button, clickCount: step.count, modifiers: step.modifiers, cursor });
        return { point };
      }
      case "hover": {
        const point = await at(step);
        await this.ownWindow.act({ kind: "hover", ...point, modifiers: step.modifiers, cursor });
        return { point };
      }
      case "type": {
        if (step.x !== undefined || step.ref || step.at_text) {
          const point = await at({ x: step.x, y: step.y, ref: step.ref, text: step.at_text });
          await this.ownWindow.act({ kind: "click", ...point, cursor });
        }
        await this.ownWindow.act({ kind: "type", text: step.text, cursor });
        return {};
      }
      case "press":
        await this.ownWindow.act({ kind: "key", key: step.key, modifiers: step.modifiers, holdMs: step.hold_ms, cursor });
        return {};
      case "scroll": {
        const point = step.x !== undefined || step.ref || step.at_text
          ? await at({ x: step.x, y: step.y, ref: step.ref, text: step.at_text })
          : { x: Math.round(frame.width * frame.cssPerPixel / 2), y: Math.round(frame.height * frame.cssPerPixel / 2) };
        await this.ownWindow.act({ kind: "scroll", ...point, dx: step.dx, dy: step.dy, cursor });
        return { point };
      }
      case "drag": {
        const from = await at(step.from);
        const to = await at(step.to);
        await this.ownWindow.act({ kind: "drag", fromX: from.x, fromY: from.y, toX: to.x, toY: to.y, durationMs: step.duration_ms, cursor });
        return { from, to };
      }
      default:
        throw new ComputerUseError("computer_step_unknown", `Unknown step: ${step.do}`);
    }
  }

  // ---- 别的应用

  /** 帧像素 / 引用 / OCR 行 → 屏幕点;每一步都复核这一帧(窗口没挪、元素没变)。 */
  async desktopPoint(frame, at) {
    const desktop = this.requireDesktop();
    const capture = await desktop.captureFor(frame.captureId);
    if (at.ref) {
      const row = frame.tree.find((one) => one.ref === at.ref);
      if (!row) throw new ComputerUseError("computer_ref_unknown", `${at.ref} is not in this frame.`);
      return desktop.currentElement(frame.surface.pid, row.element);
    }
    const pixel = at.text ? centerOf(ocrLineFor(frame, at.text)) : { x: at.x, y: at.y };
    return desktop.capturePoint(capture, pixel.x, pixel.y, `(${pixel.x}, ${pixel.y}) is outside the ${frame.width}×${frame.height} frame.`);
  }

  async actOnDesktop(surface, frame, step) {
    const desktop = this.requireDesktop();
    const pid = surface.window.pid;
    const center = () => this.desktopPoint(frame, { x: Math.floor(frame.width / 2), y: Math.floor(frame.height / 2) });
    const hasTarget = (where) => where && (where.x !== undefined || where.ref || where.text);
    const perform = async (request) => {
      const result = await desktop.perform({ pid, button: "left", clickCount: 1, modifiers: [], text: "", dx: 0, dy: 0, ...request });
      this.showPointer(result.point ?? request.point);
      return { point: request.point };
    };
    switch (step.do) {
      case "click":
        return perform({ action: "click", point: await this.desktopPoint(frame, step), button: step.button ?? "left", clickCount: step.count ?? 1, modifiers: step.modifiers ?? [] });
      case "hover":
        return perform({ action: "hover", point: await this.desktopPoint(frame, step), modifiers: step.modifiers ?? [] });
      case "type": {
        const where = { x: step.x, y: step.y, ref: step.ref, text: step.at_text };
        const clickTarget = Boolean(hasTarget(where));
        return perform({ action: "type", point: clickTarget ? await this.desktopPoint(frame, where) : await center(), text: step.text, clickTarget });
      }
      case "press":
        return perform({ action: "key", point: await center(), key: step.key, modifiers: step.modifiers ?? [], holdMs: step.hold_ms ?? 0, clickTarget: false });
      case "scroll": {
        const where = { x: step.x, y: step.y, ref: step.ref, text: step.at_text };
        return perform({ action: "scroll", point: hasTarget(where) ? await this.desktopPoint(frame, where) : await center(), dx: step.dx ?? 0, dy: step.dy ?? 0 });
      }
      case "drag":
        return perform({
          action: "drag",
          point: await this.desktopPoint(frame, step.from),
          toPoint: await this.desktopPoint(frame, step.to),
          durationMs: step.duration_ms ?? 300,
        });
      default:
        throw new ComputerUseError("computer_step_unknown", `Unknown step: ${step.do}`);
    }
  }

  // ---- 等与验(读，不动手)

  /** 这段文字现在在不在:Mosael 读 DOM;别的应用先读控件树，没有就重拍一张做 OCR。 */
  async textVisible(surface, text) {
    if (surface.kind === "mosael") return (await this.ownWindow.verifyText(text, false)).ok;
    const desktop = this.requireDesktop();
    const tree = await desktop.accessibilityTree(surface.window.pid).catch(() => []);
    const inTree = tree.some((element) => [element.title, element.value].some((part) => typeof part === "string" && part.includes(text)));
    if (inTree) return true;
    const shot = await desktop.captureWindow(surface.window.id, { maxDimension: MAX_FRAME_EDGE });
    const { lines } = await desktop.ocrImage(shot.image);
    return lines.some((line) => line.text.includes(text));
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

module.exports = { ComputerSession, ComputerUseError, MOSAEL_TARGET, MAX_FRAME_EDGE, MAX_STEPS, ocrLineFor };
