/**
 * macOS 的 DesktopDriver(ADR 0081):别的应用的窗口怎么看、怎么动。
 *
 * 只提供底层能力 —— 枚举窗口(CGWindowList)、单窗口截图(`screencapture`)、AX 可访问性树(AXUIElement)、
 * OCR、在一个屏幕点上执行一次输入、启动应用。「一帧」怎么合成、一串步骤怎么按帧解析坐标,
 * 在上一层 `computerSession.cjs`(ADR 0123 P1);受保护应用在这一层的每个入口直接拒绝。
 * Swift 工具按源码哈希缓存;缺 Screen Recording / Accessibility 时把真实错误交回去，不静默降级。
 */
const crypto = require("node:crypto");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");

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

function parse(stdout) {
  const parsed = JSON.parse(stdout);
  if (parsed && typeof parsed === "object" && parsed.error) {
    throw new Error(parsed.error.message || "macOS window tool failed");
  }
  return parsed;
}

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

function elementFingerprint(element) {
  const frame = element?.frame ?? {};
  return JSON.stringify([
    element?.role ?? "",
    element?.title ?? "",
    Number(frame.x ?? 0),
    Number(frame.y ?? 0),
    Number(frame.width ?? 0),
    Number(frame.height ?? 0),
  ]);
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

  /** 落盘截一张、按需缩到长边 `maxDimension`、读回尺寸与字节。临时文件一定删掉。 */
  async screencapture(args, maxDimension = null) {
    const output = path.join(os.tmpdir(), `mosael-capture-${crypto.randomUUID()}.png`);
    try {
      await this.runner("screencapture", [...args, output]);
      if (maxDimension) await this.runner("sips", ["-Z", String(maxDimension), output]);
      const { stdout: dimensions } = await this.runner("sips", ["-g", "pixelWidth", "-g", "pixelHeight", output]);
      const size = Object.fromEntries(dimensions.trim().split("\n").filter((line) => line.includes(":")).map((line) => {
        const [key, value] = line.split(":");
        return [key.trim(), Number(value.trim())];
      }));
      return { image: fs.readFileSync(output).toString("base64"), width: size.pixelWidth, height: size.pixelHeight };
    } finally {
      fs.rmSync(output, { force: true });
    }
  }

  /** 回放用的一张小图(不登记成可点的帧)。 */
  async captureWindowImage(windowNumber, maxDimension = null) {
    const window = (await this.windows()).find((one) => one.id === windowNumber && one.onscreen);
    if (!window) throw bindingError("desktop_target_not_visible", "That desktop window is no longer visible.");
    //: 受保护应用连画面都不给读 —— 这道闸此前只挂在动作上,截图与 AX 可以绕过它。
    allowedOwner(window.owner);
    return this.screencapture(["-l", String(windowNumber)], maxDimension);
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
   * 拍一个窗口，登记成可点的截图(`capture_id`)。图按长边 `maxDimension` 缩过，登记的 `scale` 就是缩过之后的
   * 「图像素 / 屏幕点」—— 模型看到的像素和点击换算用的像素是同一套。
   */
  async captureWindow(windowNumber, { maxDimension = null } = {}) {
    // 先解析窗口并过受保护应用闸，再申请屏幕权限/截屏。受保护应用不该因为一次观察先弹出授权、拍完再拒绝。
    const window = (await this.windows()).find((one) => one.id === windowNumber);
    if (!window || !window.onscreen || !(window.width > 0) || !(window.height > 0)) {
      throw bindingError("desktop_target_not_visible", `Desktop window ${windowNumber} is not visible; nothing was captured.`);
    }
    allowedOwner(window.owner);
    await this.requirePermission("screen");
    // `screencapture`(CGWindowListCreateImage)是当前可靠的窗口截图路径:
    // SCScreenshotManager.captureImage 在本机命令行里会 CGS_REQUIRE_INIT 断言。
    const shot = await this.screencapture(["-l", String(windowNumber)], maxDimension);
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
    return { ...shot, captureId, owner: window.owner, pid: window.pid, title: window.title ?? "" };
  }

  /** 读一个应用的 AX 树。元素的 `frame` 是屏幕点(全局坐标);换算成帧像素是上一层的事。 */
  async accessibilityTree(pid) {
    const visible = (await this.windows()).find((one) => one.pid === pid && one.onscreen);
    if (!visible) throw bindingError("desktop_target_not_visible", "The target app has no visible window right now.");
    //: AX 树里就是标题、正文和输入值 —— 受保护应用必须先在这里被挡住。
    allowedOwner(visible.owner);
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
    if (!window || !window.onscreen) {
      throw bindingError("desktop_target_not_visible", "The captured window is no longer visible.");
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

  /**
   * 帧里的一个 AX 元素此刻还是不是它:重读这棵树，按路径找回来、比对指纹。变了就拒 ——
   * 按一个已经换了内容的位置点下去，比报错更糟。
   */
  async currentElement(pid, before) {
    const elements = await this.accessibilityTree(pid);
    const after = elements.find((element) => element.path === before.path);
    if (!after || elementFingerprint(before) !== elementFingerprint(after)) {
      throw bindingError("desktop_stale_element", "That element changed or disappeared since the frame; observe again.");
    }
    const frame = after.frame;
    if (!frame || !(frame.width > 0) || !(frame.height > 0)) {
      throw bindingError("desktop_target_has_no_frame", "That element has no clickable frame.");
    }
    return { x: frame.x + frame.width / 2, y: frame.y + frame.height / 2 };
  }

  /**
   * 在一个屏幕点上执行一次输入(Swift `perform`)。`request` 的形状:
   * `{action, pid, point, button, clickCount, modifiers, text, clickTarget, key, holdMs, toPoint, durationMs, dx, dy}`。
   * 受保护应用的闸在调用前由 `captureFor` / `accessibilityTree` 过;这里再按 pid 复查一次，不信任调用方。
   */
  async perform(request) {
    const owner = (await this.windows()).find((one) => one.pid === request.pid && one.onscreen)?.owner;
    if (!owner) throw bindingError("desktop_target_not_visible", "The target app has no visible window right now.");
    allowedOwner(owner);
    await this.requirePermission("accessibility");
    const binary = await this.binary();
    return parse((await this.runner(binary, ["perform"], 20000, JSON.stringify(request))).stdout);
  }

  /** 启动或切到一个应用(`open -a`),可带一个文件或网址交给它打开。 */
  async launch(app, target = "") {
    allowedOwner(app);
    await this.runner("open", target ? ["-a", app, target] : ["-a", app], 20000);
    return { app, target };
  }
}

module.exports = { DesktopDriverMac, PROTECTED_OWNERS, isProtectedOwner, elementFingerprint };
