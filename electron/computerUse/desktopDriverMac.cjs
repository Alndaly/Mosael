/**
 * macOS 的 DesktopDriver(ADR 0081):别的应用的窗口怎么看、怎么动。
 *
 * 只提供底层能力 —— 枚举窗口(CGWindowList)、单窗口截图(`screencapture`)、AX 可访问性树(AXUIElement)、
 * OCR、AX 原生动作(按下、写值、插字、选菜单:后台,不抢前台)、在一个屏幕点上执行一次输入(接管:激活目标发 CGEvent)、
 * 接管前后的前台与指针、启动应用。「一帧」怎么合成、一步该走哪种投递、落点怎么按帧解析坐标,在上一层
 * `computerSession.cjs`(ADR 0123 P1 / P3);受保护应用在这一层的每个入口直接拒绝。
 * Swift 工具按源码哈希缓存;缺 Screen Recording / Accessibility 时把真实错误交回去，不静默降级。
 */
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");

const { fitted } = require("./frameBudget.cjs");

const SOURCE = path.join(__dirname, "macosWindowTools.swift");
const MAX_OUTPUT = 8 * 1024 * 1024;
const CAPTURE_TTL_MS = 60_000;
const MAX_BINDINGS = 8;
const PROTECTED_OWNERS = new Set([
  "1Password",
  "1Password 7",
  "Bitwarden",
  "Dashlane",
  "Keeper",
  "KeePassXC",
  "Keychain Access",
  "Passwords",
  "SecurityAgent",
  "System Settings",
  "System Preferences",
  "系统设置",
  "系统偏好设置",
  "Terminal",
  "终端",
  "iTerm2",
  "Warp",
  "loginwindow",
  "Keychain Access",
  "钥匙串访问",
  "Passwords",
  "密码",
]);

function run(command, args, timeout = 20000, input = null) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { stdio: [input === null ? "ignore" : "pipe", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => child.kill("SIGKILL"), timeout);
    child.stdout.on("data", (chunk) => {
      stdout += chunk;
      if (stdout.length > MAX_OUTPUT) child.kill("SIGKILL");
    });
    child.stderr.on("data", (chunk) => { stderr += chunk; });
    child.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code !== 0) reject(new Error(`${command} ${args.join(" ")} failed (${code}): ${stderr.trim()}`));
      else resolve({ stdout, stderr });
    });
    if (input !== null && child.stdin) child.stdin.end(input);
  });
}

async function ensureBinary(cacheDir) {
  const source = fs.readFileSync(SOURCE, "utf8");
  const hash = crypto.createHash("sha256").update(source).digest("hex").slice(0, 16);
  const target = path.join(cacheDir, `macos-window-tools-${hash}`);
  if (fs.existsSync(target)) return target;
  fs.mkdirSync(cacheDir, { recursive: true });
  const temporary = `${target}.tmp`;
  await run("xcrun", ["swiftc", "-O", SOURCE, "-o", temporary], 120000);
  fs.renameSync(temporary, target);
  fs.chmodSync(target, 0o755);
  return target;
}

/** 一行 OCR 结果，数字缺了就是 0(框不可信时宁可是 0 宽，也不编一个位置)。 */
function ocrLine(line) {
  const number = (value) => (Number.isFinite(Number(value)) ? Math.round(Number(value)) : 0);
  return {
    text: String(line?.text ?? ""),
    confidence: Number.isFinite(Number(line?.confidence)) ? Number(line.confidence) : 0,
    x: number(line?.x),
    y: number(line?.y),
    width: number(line?.width),
    height: number(line?.height),
  };
}

/** Swift 工具的回包;它报的错带 `code`(`ax_stale_element` 这类),上层据此决定退不退到接管。 */
function parse(stdout) {
  const parsed = JSON.parse(stdout);
  if (parsed && typeof parsed === "object" && parsed.error) {
    const error = new Error(parsed.error.message || "macOS window tool failed");
    if (parsed.error.code) error.code = parsed.error.code;
    throw error;
  }
  return parsed;
}

/**
 * 一个应用「真的」窗口：普通层、有大小、不透明;在当前空间(`onscreen`),或者在别的空间 / 最小化但有标题 ——
 * 屏外又没标题的多是应用藏着的辅助窗口。标题要屏幕录制权限才读得到，没权限时屏外窗口一概不算(反正也拍不了)。
 */
function isAppWindow(window) {
  return window.layer === 0 && window.width >= 40 && window.height >= 40 && (window.alpha ?? 1) > 0
    && (window.onscreen || Boolean(window.title));
}

/** 这个驱动能怎么投递一步、能怎么输入文字(ADR 0123 P3)。上层按能力挑,不按应用名特判。 */
const CAPABILITIES = Object.freeze({
  delivery: Object.freeze(["ax", "takeover"]),
  text: Object.freeze(["ax", "keys", "unicode", "paste"]),
});

const PERMISSION_KINDS = new Set(["accessibility", "screen"]);

function permissionRequired(kind) {
  const label = kind === "accessibility" ? "Accessibility" : "Screen Recording";
  const error = new Error(
    `macOS ${label} permission is required. Enable Mosael in System Settings → Privacy & Security → ${label}, then retry.`,
  );
  error.code = "desktop_permission_required";
  error.permission = kind;
  return error;
}

function bindingError(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

function isProtectedOwner(owner) {
  return PROTECTED_OWNERS.has(String(owner || ""));
}

function allowedOwner(owner) {
  if (isProtectedOwner(owner)) {
    throw bindingError("desktop_protected_app", `Desktop actions are blocked in ${owner}.`);
  }
}

function keepLatest(map, key, value) {
  map.delete(key);
  map.set(key, value);
  while (map.size > MAX_BINDINGS) map.delete(map.keys().next().value);
}

class DesktopDriverMac {
  /** `binaryPath` 仅供测试注入;生产从 Swift 源码编译并缓存。 */
  constructor({
    cacheDir = path.join(os.tmpdir(), "mosael-window-tools"),
    binaryPath = null,
    runner = run,
    permissionGuide = null,
  } = {}) {
    this.cacheDir = cacheDir;
    this.binaryPath = binaryPath;
    this.runner = runner;
    this.permissionGuide = permissionGuide;
    this.captures = new Map();
  }

  async binary() {
    return this.binaryPath ?? ensureBinary(this.cacheDir);
  }

  async imageSize(file) {
    const { stdout } = await this.runner("sips", ["-g", "pixelWidth", "-g", "pixelHeight", file]);
    const size = Object.fromEntries(stdout.trim().split("\n").filter((line) => line.includes(":")).map((line) => {
      const [key, value] = line.split(":");
      return [key.trim(), Number(value.trim())];
    }));
    return { width: size.pixelWidth, height: size.pixelHeight };
  }

  /**
   * 落盘截一张、放不进 `budget`(见 frameBudget)就缩、读回尺寸与字节。临时文件一定删掉。
   * `keepFull`:缩之前那张原尺寸的也交回去(`full`)—— OCR 在它上面做,小字才认得出。
   */
  async screencapture(args, budget = null, { keepFull = false } = {}) {
    const output = path.join(os.tmpdir(), `mosael-capture-${crypto.randomUUID()}.png`);
    try {
      //: `-x` 不放快门声(每一帧都要拍，声音会响个不停);`-o` 不带窗口阴影 —— 带阴影的图比窗口大一圈，
      //: 「图像素 / 屏幕点」按窗口宽算就偏了，点下去差出一个阴影的宽度。
      await this.runner("screencapture", ["-x", "-o", ...args, output]);
      const original = await this.imageSize(output);
      const full = keepFull ? { image: fs.readFileSync(output).toString("base64"), ...original } : null;
      const target = budget ? fitted(original.width, original.height, budget) : { factor: 1 };
      if (target.factor > 1) await this.runner("sips", ["-z", String(target.height), String(target.width), output]);
      const size = target.factor > 1 ? await this.imageSize(output) : original;
      return { image: fs.readFileSync(output).toString("base64"), ...size, ...(full ? { full } : {}) };
    } finally {
      fs.rmSync(output, { force: true });
    }
  }

  /** 回放用的一张小图(不登记成可点的帧)。 */
  async captureWindowImage(windowNumber, budget = null) {
    const window = (await this.windows()).find((one) => one.id === windowNumber && isAppWindow(one));
    if (!window) throw bindingError("desktop_target_not_visible", "That desktop window is gone.");
    //: 受保护应用连画面都不给读 —— 这道闸此前只挂在动作上,截图与 AX 可以绕过它。
    allowedOwner(window.owner);
    return this.screencapture(["-l", String(windowNumber)], budget);
  }

  /** OCR 一张图：每行 `{text, confidence, x, y, width, height}`,框是这张图的像素(左上为原点)。 */
  async ocrImage(image) {
    const binary = await this.binary();
    const { stdout } = await this.runner(binary, ["ocr"], 30000, JSON.stringify({ image }));
    const result = parse(stdout);
    return { text: String(result.text || ""), lines: Array.isArray(result.lines) ? result.lines.map(ocrLine) : [] };
  }

  /** 只查询，不触发系统授权弹窗。 */
  async permissions() {
    const binary = await this.binary();
    const { stdout } = await this.runner(binary, ["permissions"]);
    return parse(stdout);
  }

  /** 仅供用户明确点击「向系统申请」后调用;观察不会偷偷申请。 */
  async requestPermission(kind) {
    if (!PERMISSION_KINDS.has(kind)) throw new TypeError(`Unsupported desktop permission: ${String(kind)}`);
    const binary = await this.binary();
    const { stdout } = await this.runner(binary, ["request-permission", kind]);
    return Boolean(parse(stdout).granted);
  }

  async requirePermission(kind) {
    let status = await this.permissions();
    if (status[kind]) return;
    if (this.permissionGuide) await this.permissionGuide(kind);
    status = await this.permissions();
    if (!status[kind]) throw permissionRequired(kind);
  }

  /** 枚举当前在屏窗口(CGWindowList,不需要 Screen Recording)。 */
  async windows() {
    const binary = await this.binary();
    const { stdout } = await this.runner(binary, ["windows"]);
    return parse(stdout);
  }

  /**
   * 拍一个窗口，登记成可点的截图(`capture_id`)。图按 `budget` 缩过，登记的 `scale` 就是缩过之后的
   * 「图像素 / 屏幕点」—— 模型看到的像素和点击换算用的像素是同一套。
   * `ocr`:顺手在**原尺寸**那张上做 OCR,框换算到缩过之后的像素(交回 `ocr`)。
   */
  async captureWindow(windowNumber, { budget = null, ocr = false } = {}) {
    // 先解析窗口并过受保护应用闸，再申请屏幕权限/截屏。受保护应用不该因为一次观察先弹出授权、拍完再拒绝。
    //: 别的空间里的窗口也拍得到(全屏应用把它挤过去了),不要求在当前空间。
    const window = (await this.windows()).find((one) => one.id === windowNumber && isAppWindow(one));
    if (!window) {
      throw bindingError("desktop_target_not_visible", `Desktop window ${windowNumber} is gone; nothing was captured.`);
    }
    allowedOwner(window.owner);
    await this.requirePermission("screen");
    // `screencapture`(CGWindowListCreateImage)是当前可靠的窗口截图路径:
    // SCScreenshotManager.captureImage 在本机命令行里会 CGS_REQUIRE_INIT 断言。
    const { full, ...shot } = await this.screencapture(["-l", String(windowNumber)], budget, { keepFull: ocr });
    const captureId = crypto.randomUUID();
    keepLatest(this.captures, captureId, {
      windowNumber,
      pid: window.pid,
      owner: window.owner,
      x: window.x,
      y: window.y,
      width: window.width,
      height: window.height,
      imageWidth: shot.width,
      imageHeight: shot.height,
      scale: shot.width / window.width,
      at: Date.now(),
    });
    //: OCR 失败不拖垮这一帧:截图和控件树照样交回去,原因写在 `ocr.error` 里。
    const read = ocr ? await this.ocrInFrame(full, shot).catch((error) => ({ error: String(error?.message || error).slice(0, 160) })) : null;
    return { ...shot, captureId, owner: window.owner, pid: window.pid, title: window.title ?? "", ...(read ? { ocr: read } : {}) };
  }

  /** 在原尺寸那张上做 OCR,每行的框按比例换算到帧像素。 */
  async ocrInFrame(full, frame) {
    const { text, lines } = await this.ocrImage(full.image);
    const ratio = frame.width / full.width;
    const scaled = (value) => Math.round(value * ratio);
    return {
      text,
      lines: lines.map((line) => ({ ...line, x: scaled(line.x), y: scaled(line.y), width: scaled(line.width), height: scaled(line.height) })),
    };
  }

  /** 读一个应用的 AX 树。元素的 `frame` 是屏幕点(全局坐标);换算成帧像素是上一层的事。 */
  async accessibilityTree(pid) {
    //: AX 树里就是标题、正文和输入值 —— 受保护应用必须先在这里被挡住。
    allowedOwner(await this.ownerOf(pid));
    await this.requirePermission("accessibility");
    const binary = await this.binary();
    const result = parse((await this.runner(binary, ["ax", String(pid)])).stdout);
    return Array.isArray(result.elements) ? result.elements : [];
  }

  /**
   * 一张登记过的截图此刻还作数吗:没过期、窗口还在原处、大小没变、还是同一个应用。
   * 每一步动作之前都问一次 —— 窗口挪了，按旧图换算的点就落在别处。
   */
  async captureFor(captureId) {
    const capture = this.captures.get(String(captureId || ""));
    if (!capture || Date.now() - capture.at > CAPTURE_TTL_MS) {
      throw bindingError("desktop_stale_capture", "That frame expired; observe again.");
    }
    const window = (await this.windows()).find((one) => one.id === capture.windowNumber);
    if (!window) {
      throw bindingError("desktop_target_not_visible", "The captured window is gone.");
    }
    if (window.owner !== capture.owner || Math.abs(window.x - capture.x) > 0.5
        || Math.abs(window.y - capture.y) > 0.5 || Math.abs(window.width - capture.width) > 0.5
        || Math.abs(window.height - capture.height) > 0.5) {
      throw bindingError("desktop_stale_capture", "The window moved or resized since that frame; observe again.");
    }
    allowedOwner(capture.owner);
    return capture;
  }

  /** 截图像素 → 屏幕点。越界就拒，不夹到边上。 */
  capturePoint(capture, x, y, message = "That point is outside the frame.") {
    if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0
        || x >= capture.imageWidth || y >= capture.imageHeight) {
      throw bindingError("desktop_coordinate_invalid", message);
    }
    return { x: capture.x + x / capture.scale, y: capture.y + y / capture.scale };
  }

  capabilities() {
    return CAPABILITIES;
  }

  /** 这个 pid 是哪个应用(按它的窗口认);一个窗口都没有就拒。 */
  async ownerOf(pid) {
    const owner = (await this.windows()).find((one) => one.pid === pid && one.layer === 0)?.owner;
    if (!owner) throw bindingError("desktop_target_not_visible", "The target app has no window right now.");
    return owner;
  }

  /** 动手之前:目标还在、不受保护、有辅助功能权限。按 pid 复查，不信任调用方。 */
  async requireActionable(pid) {
    allowedOwner(await this.ownerOf(pid));
    await this.requirePermission("accessibility");
  }

  /**
   * 接管:在一个屏幕点上执行一次输入(Swift `perform`,先激活目标)。`request` 的形状:
   * `{action, pid, point, button, clickCount, modifiers, typing, textMode, clickTarget, key, holdMs, toPoint, durationMs, dx, dy}`。
   * `typing` 是打字的节奏(`typingCadence.cjs`):`[{text, delayMs}]`,Swift 一下一下送。
   */
  async perform(request) {
    await this.requireActionable(request.pid);
    const binary = await this.binary();
    return parse((await this.runner(binary, ["perform"], 20000, JSON.stringify(request))).stdout);
  }

  /**
   * AX 原生动作(Swift `ax-act`,后台):`{action: "press" | "set_value" | "insert_text", path, expected, typing?}`
   * 或 `{action: "menu", path: [标题…]}`。元素按路径找回后,Swift 再核对角色、标题、AXIdentifier。
   */
  async axAct(pid, request) {
    await this.requireActionable(pid);
    const binary = await this.binary();
    return parse((await this.runner(binary, ["ax-act"], 20000, JSON.stringify({ pid, ...request }))).stdout);
  }

  /** 接管之前的样子:`{pid, x, y}` —— 哪个应用在前台、指针在哪。 */
  async frontState() {
    const binary = await this.binary();
    return parse((await this.runner(binary, ["front"])).stdout);
  }

  /** 接管之后还回去:指针放回、原来的前台应用重新激活。 */
  async restore(state) {
    const binary = await this.binary();
    return parse((await this.runner(binary, ["restore"], 20000, JSON.stringify(state))).stdout);
  }

  /** 在后台启动一个应用(`open -g -a`,不抢前台),可带一个文件或网址交给它打开。 */
  async launch(app, target = "") {
    allowedOwner(app);
    await this.runner("open", target ? ["-g", "-a", app, target] : ["-g", "-a", app], 20000);
    return { app, target };
  }
}

module.exports = { DesktopDriverMac, PROTECTED_OWNERS, isProtectedOwner, isAppWindow, CAPABILITIES };
