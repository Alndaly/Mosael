/**
 * Platform-neutral browser capability module.
 *
 * It knows navigation, DOM inspection, trusted input, files, cookies, diagnostics and capture.
 * Platform URLs, selectors, wording and publishing state machines belong to Adapter modules.
 */
import type { NativeImage, WebContents, WebFrameMain } from "electron";
import { writeFile } from "node:fs/promises";

import { ActionAbortedError, ElementMissingError, EvaluateTimeoutError } from "../errors";
import { plog } from "../log";
//: 四套坐标系只在一处相乘(P5/P6):见 browser/driver/coords。
import { pageToView, safeZoom } from "./coords.cjs";

const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

const KEY_MAP: Record<string, string> = {
  Enter: "Return",
  Escape: "Escape",
  Space: "Space",
  Tab: "Tab",
};

/**
 * Drives an embedded Electron <WebContents> the way Playwright drives a Page,
 * but using only in-process primitives:
 *  - DOM reads/writes via executeJavaScript (CSS selectors only — no Playwright
 *    engine syntax like :has-text/text=; text matching is done in JS helpers)
 *  - real keystrokes via sendInputEvent (for topic dropdowns / confirm keys)
 *  - file inputs via the CDP debugger (DOM.setFileInputFiles), since JS cannot
 *    populate <input type=file> for security reasons
 *
 * ## 点击方法的命名约定:`pointerClick*` 前缀
 *
 * 两类点击的能力和风险**完全不同**,所以特例必须在名字上看得见:
 *
 *  - `pointerClick*`(pointerClickCss / pointerClickByText / pointerClickByTextDeep)
 *    发**真实鼠标事件**(sendInputEvent → humanClickAt)。事件 `isTrusted === true`,风控友好,
 *    是关键动作(提交/投稿)的首选。代价:需要视图有真实布局(后台视图视口 0×0 时坐标无意义),
 *    而且要做命中测试——被浮层遮挡就点不到。这两种情况都会**显式抛错**,让调用方降级。
 *  - 其余 click*(clickCss / clickByText / clickInShadow / activateCustomElement)派发 **DOM 事件**
 *    (`el.click()` / `dispatchEvent`)。不受视口与遮挡影响,点得到,但 `isTrusted === false`。
 *
 * 前缀只加在 pointer 一族:它是受约束的特例,DOM 事件是默认。
 *
 * 这个约定是有代价换来的:`clickByTextDeep` 曾经只比 `clickByText` 多一个 `Deep`,读起来像
 * 「穿透 shadow 的同款」,实际上机制换了。微信视频号的提交用的正是它,于是和 B 站一样受视口
 * 影响——而这个潜伏 bug 之所以长期没被发现,很大程度就是名字掩盖了差异。
 */
/** 单次求值的兜底上限。调用方给了更短的预算就用更短的。 */
const EVALUATE_TIMEOUT_MS = 20_000;
//: 调用方显式声明的预算可以超过缺省(工作流里分页拉评论这类长读脚本),但仍有天花板 ——
//: 再大的「读取」其实是挂起。缺省不变,只有点名要更久的才更久。
const EVALUATE_MAX_MS = 180_000;

/** 一次导航的结局。rejected 带着 Chromium 的网络错误码(errno 是负数,code 是 ERR_… 名字)。 */
export type GotoOutcome =
  /** status:主框架最后一次导航时服务器回的状态码(跳转之后落地那一页);拿不到(about:blank 之类)就没有。 */
  | { outcome: "loaded" | "timeout"; status?: number; statusText?: string }
  | { outcome: "rejected"; errno?: number; code: string };

/** 找文件框的方式:`exact` 只认给的选择器(含 shadow DOM 里的),不退回页面上随便哪个文件框。 */
export interface FileInputLookup {
  exact?: boolean;
  /** 同名文件框有多个时取最后一个(公众号正文图片框常被藏在最后一个)。 */
  last?: boolean;
  /** 在这个 iframe(按选择器)的文档里找,而不是外层页面。只认同源框架,见 locateFrame。 */
  frame?: string;
}

/** CDP 的 DOM 树节点(只用到这几项)。 */
interface DomNode {
  nodeId: number;
  nodeName?: string;
  children?: DomNode[];
  contentDocument?: DomNode;
}

/** 脚本在哪儿跑:整个页面(WebContents),或页面里的一个框架(WebFrameMain)—— 两者送脚本的方式一样。 */
type ScriptTarget = Pick<WebContents, "executeJavaScript">;

/** 页面里一个框架(iframe)找到了没有、进不进得去(见 locateFrame)。 */
export type FrameLookup =
  | { state: "ok"; frame: Pick<WebFrameMain, "executeJavaScript"> }
  | { state: "missing" }
  | { state: "notFrame"; tag: string }
  | { state: "crossOrigin"; src: string };

/**
 * 「按文字点」时怎么从一堆匹配元素里挑出该点的那一个 —— **两个按文字点的入口共用这一串**。
 *
 * 同一段文字常常嵌好几层(`div.creator-tab > span.title`),而**点最里面那层不一定算数**:
 * 小红书的 tab 就是这样 —— 点 `span.title` 页面纹丝不动,点外层 `div.creator-tab` 才切过去
 * (2026-10-23 真机实测)。所以规则是:在「祖先也匹配同一段文字」这条链上取**最外层**,
 * 但外层比最内层大过 4 倍就不要(那已经是整块区域,点它的中心会落到别的东西上)。
 *
 * 另外一律排除**视口外**的:小红书还有一份离屏克隆(坐标 -9700)专门给动画用,只判宽高会挑中它。
 */
const PICK_BY_TEXT_JS = `
  const onScreen = (r) => r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  const visible = (e) => {
    const r = e.getBoundingClientRect();
    const style = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && style.visibility !== 'hidden' && style.display !== 'none' && onScreen(r);
  };
  const areaOf = (e) => { const r = e.getBoundingClientRect(); return r.width * r.height; };
  const clickTarget = (matches) => {
    const pool = new Set(matches);
    const chosen = new Set();
    for (const el of matches) {
      let root = el;
      let parent = el.parentElement;
      while (parent && pool.has(parent)) { root = parent; parent = parent.parentElement; }
      const inner = areaOf(el);
      chosen.add(inner > 0 && areaOf(root) <= inner * 4 ? root : el);
    }
    return [...chosen].sort((a, b) => areaOf(a) - areaOf(b))[0] ?? null;
  };
`;

export class PageDriver {
  private debuggerAttached = false;
  private abortSignal: AbortSignal | null = null;
  private latestFrame: NativeImage | null = null; // 离屏渲染的最近一帧(paint 事件),供预览/截图
  /** 脚本送到哪儿。null = 整个页面;inFrame 造出来的驱动换成那个框架。 */
  private scriptTarget: ScriptTarget | null = null;

  constructor(private readonly wc: WebContents) {
    // 离屏渲染(offscreen)的视图靠 paint 事件出帧;非离屏视图不触发,无害。
    try {
      this.wc.on("paint", (_event, _dirty, image) => {
        this.latestFrame = image;
      });
    } catch {
      /* 某些环境无 paint 事件,忽略 */
    }
  }

  setAbortSignal(signal: AbortSignal | null): void {
    this.abortSignal = signal;
  }

  private throwIfAborted(): void {
    if (this.abortSignal?.aborted) {
      throw new ActionAbortedError();
    }
  }

  /**
   * 等页面做完一件事(脚本、导航),**中止开关一扳就放手**。
   *
   * executeJavaScript / loadURL 自己不认中止:此前取消一条正在跑 60 秒脚本的运行,这里照等 60 秒 ——
   * 同一会话的动作串行(见 browserWorker),关闭会话那一步排在它后面,面板就一直挂着(实测 54 秒)。
   * 页面里的脚本停不下来,但我们不必陪它:放手之后视图随即被关掉,脚本也就跟着没了。
   */
  private untilAborted<T>(work: Promise<T>): Promise<T> {
    const signal = this.abortSignal;
    if (!signal) return work;
    if (signal.aborted) return Promise.reject(new ActionAbortedError());
    let onAbort: (() => void) | undefined;
    const aborted = new Promise<never>((_, reject) => {
      onAbort = () => reject(new ActionAbortedError());
      signal.addEventListener("abort", onAbort, { once: true });
    });
    return Promise.race([work, aborted]).finally(() => signal.removeEventListener("abort", onAbort!));
  }

  private async wait(ms: number): Promise<void> {
    this.throwIfAborted();
    await wait(ms);
    this.throwIfAborted();
  }

  /** 均匀随机整数 [min,max],用于拟人化的抖动与停顿。 */
  private rand(min: number, max: number): number {
    return min + Math.floor(Math.random() * (max - min + 1));
  }

  /** 等元素位置连续两拍不变(平滑滚动停下来了)。最多等 1.2s,等不稳也照常继续。 */
  private async waitForRectStable(selector: string): Promise<void> {
    const readTop = `(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      return el ? Math.round(el.getBoundingClientRect().top) : null;
    })()`;
    let previous: number | null = null;
    for (let i = 0; i < 8; i++) {
      const top = await this.evaluate<number | null>(readTop).catch(() => null);
      if (top !== null && top === previous) return;
      previous = top;
      await this.wait(150);
    }
  }

  /**
   * 坐标点击的前提:视图**有真实布局**。
   *
   * 后台跑任务的发布账号视图没有挂进窗口,视口就是 0×0——此时 `scrollIntoView` 会把元素"居中"
   * 到负坐标,`sendInputEvent` 打过去落在空处,**点了等于没点,而且不报错**。上传(CDP)、填表
   * (JS)都不用坐标所以照常成功,于是表现成「表单填得好好的,就是发不出去」。
   *
   * electron 实测:未挂载 / 挂载但 bounds 移出屏幕 / 挂在窗口可视区下方,视口一律 0×0;只有真正
   * 在可视区内的挂载视图才有布局。所以这里必须**显式失败**,让调用方走 `el.click()` 那条不依赖
   * 坐标的兜底——而不是静默地什么都没做。
   */
  private ensurePointerUsable(viewport: { vw: number; vh: number }, what: string): void {
    if (viewport.vw > 0 && viewport.vh > 0) return;
    throw new Error(
      `${what}: view has no layout (viewport ${viewport.vw}x${viewport.vh}); pointer coordinates are meaningless`,
    );
  }

  /** 拟人化点击:落点在元素中心附近随机偏移(仍落在元素内),鼠标分几步移过去而非瞬移,按下到抬起
   *  之间有微停顿。替代「每次精确命中像素中心 + 零位移瞬时点击」这一强自动化特征。 */
  private async humanClickAt(rect: {
    x: number;
    y: number;
    width: number;
    height: number;
  }): Promise<void> {
    // rect 来自页面的 getBoundingClientRect,单位是**CSS 像素**;sendInputEvent 收的是控件的
    // DIP 坐标。两者只有在 zoomFactor = 1 时相等。悬浮面板模式下页面被缩到 0.3(小面板里保住
    // 桌面版布局,见 accountViews 的 PANEL),不换算就会点到左上角去 —— 实测:不乘 zoom 完全脱靶,
    // 乘上就命中。
    const zoom = (() => {
      try {
        return safeZoom(this.wc.getZoomFactor());
      } catch {
        return 1; // webContents 已销毁,数值无意义,让后续调用自己去抛
      }
    })();
    const jitterX = Math.min(rect.width / 4, 6);
    const jitterY = Math.min(rect.height / 4, 6);
    //: 页面 CSS → 视图 CSS:乘法住在 browser/driver/coords(P5/P6),这里不再自己乘。
    const tx = Math.round(pageToView(rect.x + rect.width / 2 + (Math.random() * 2 - 1) * jitterX, zoom));
    const ty = Math.round(pageToView(rect.y + rect.height / 2 + (Math.random() * 2 - 1) * jitterY, zoom));
    const steps = this.rand(3, 6);
    const sx = tx - this.rand(20, 60);
    const sy = ty - this.rand(20, 60);
    for (let i = 1; i <= steps; i++) {
      this.wc.sendInputEvent({
        type: "mouseMove",
        x: Math.round(sx + ((tx - sx) * i) / steps),
        y: Math.round(sy + ((ty - sy) * i) / steps),
      });
      await this.wait(this.rand(8, 25));
    }
    this.wc.sendInputEvent({ type: "mouseDown", x: tx, y: ty, button: "left", clickCount: 1 });
    await this.wait(this.rand(40, 110));
    this.wc.sendInputEvent({ type: "mouseUp", x: tx, y: ty, button: "left", clickCount: 1 });
    await this.wait(120);
  }

  url(): string {
    return this.wc.getURL();
  }

  /**
   * 这个账号分区里有没有指定的会话 cookie —— **和当前显示哪一页无关**。
   *
   * 走 Electron 的 session API 而不是 `document.cookie`:后者读不到 HttpOnly,而且只能读当前
   * 页面所属的域。登录轮询恰恰是在「用户此刻停在哪就问哪」的前提下工作的,页面无关是必要条件。
   * `cookies.get({ url })` 由 Chromium 按域/路径/Secure 规则筛选,不必自己拼域名。
   */
  async hasCookie(url: string, names: readonly string[]): Promise<boolean> {
    try {
      const jar = await this.wc.session.cookies.get({ url });
      return jar.some((cookie) => names.includes(cookie.name) && cookie.value.trim() !== "");
    } catch (error) {
      // 读 cookie 失败不能当成「未登录」——那会把用户从已登录状态踢下线。交给其它判据。
      plog("hasCookie failed:", url, String(error).slice(0, 120));
      return false;
    }
  }

  /**
   * 这个分区里 cookie 的「域名 + 名字」清单(**不含值**)——只给排障用。
   *
   * 登录失败时要回答的第一个问题是「登录成功的那些 cookie 到底种下来没有」。值不能进日志
   * (那是别人的会话凭据),名字足够判断:少了 `sessionid` 是没种上,种上了还被拒是平台判了无效。
   */
  async cookieNames(): Promise<string[]> {
    try {
      const jar = await this.wc.session.cookies.get({});
      return jar
        .filter((cookie) => (cookie.value ?? "").trim() !== "")
        .map((cookie) => `${cookie.domain ?? ""}:${cookie.name}`);
    } catch {
      return [];
    }
  }

  /**
   * 这个分区里对某个站点生效的**整罐 cookie**,已经转成 Netscape 格式的行。
   *
   * `hasCookie` 回答"登录了吗",这个回答"把登录态借给别人用" —— yt-dlp 这类外部工具只认
   * cookies.txt。转换放在这里而不是后端,是因为只有这一侧看得见 Chromium 的 cookie 对象
   * (hostOnly / expirationDate 这些字段过一趟 JSON 就只剩猜)。
   *
   * **不带 url 参数**:取整个分区的 cookie。视频站的媒体流常常挂在另一个域(googlevideo.com、
   * bilivideo.com),只给页面域的那几条,下载照样 403。
   */
  async cookieLines(): Promise<string[]> {
    const jar = await this.wc.session.cookies.get({});
    return jar.map((cookie) => {
      // Netscape 格式:domain \t includeSubdomains \t path \t secure \t expiry \t name \t value
      const domain = cookie.domain ?? "";
      const includeSub = domain.startsWith(".") ? "TRUE" : "FALSE";
      const secure = cookie.secure ? "TRUE" : "FALSE";
      // 会话 cookie 没有 expirationDate;0 表示"随会话结束",yt-dlp 认这个。
      const expiry = Math.floor(cookie.expirationDate ?? 0);
      return [domain, includeSub, cookie.path || "/", secure, expiry, cookie.name, cookie.value].join("\t");
    });
  }

  /**
   * 导航。**不抛**,把发生了什么交回去:发布适配器照旧只管往下走(checkLogin 会判页面到没到),
   * 浏览器自动化的「导航」据此区分「打开了」和「没打开」(见 browserActions)。
   */
  async goto(url: string): Promise<GotoOutcome> {
    plog("goto:", url);
    // loadURL 的 promise 等 did-finish-load;B 站等重前端页面可能长期不触发(未登录重定向 +
    // 持续加载),没有超时就会把整条认领链吊死。超时后放行:页面通常已可交互,交给 checkLogin 判断。
    //: 服务器回了什么。loadURL 对 404 / 500 照样 resolve(实测,连空 body 的 500 也是),状态码只在 did-navigate 上。
    let answered: { status: number; statusText: string } | null = null;
    const onNavigate = (_event: unknown, _url: string, status: number, statusText: string) => {
      if (status > 0) answered = { status, statusText };
    };
    const withStatus = (outcome: "loaded" | "timeout"): GotoOutcome =>
      answered ? { outcome, status: answered.status, statusText: answered.statusText } : { outcome };
    this.wc.on("did-navigate", onNavigate);
    let timer: ReturnType<typeof setTimeout> | undefined;
    const timeout = new Promise<GotoOutcome>((resolve) => {
      timer = setTimeout(() => resolve(withStatus("timeout")), 45_000);
    });
    const result = await this.untilAborted(Promise.race([
      this.wc.loadURL(url).then(
        (): GotoOutcome => withStatus("loaded"),
        (error: unknown): GotoOutcome => {
          plog("goto rejected:", url, String(error).slice(0, 160));
          // Electron 的 loadURL 失败带着 Chromium 的网络错误:errno(-105)和 code(ERR_NAME_NOT_RESOLVED)。
          const { errno, code } = (error ?? {}) as { errno?: unknown; code?: unknown };
          return {
            outcome: "rejected",
            errno: typeof errno === "number" ? errno : undefined,
            code: typeof code === "string" ? code : String(error).slice(0, 120),
          };
        },
      ),
      timeout,
    ])).finally(() => {
      clearTimeout(timer);
      this.wc.removeListener("did-navigate", onNavigate);
    });
    plog(`goto ${result.outcome}:`, this.wc.getURL());
    return result;
  }

  async setHtml(html: string): Promise<void> {
    await this.wc
      .loadURL("data:text/html;charset=utf-8," + encodeURIComponent(html))
      .catch(() => undefined);
  }

  /**
   * 在页面里求值。`budgetMs` 是**调用方**还剩多少时间。
   *
   * executeJavaScript 在页面未 finish load 时会排队不返回(about:blank 和 B 站这类重前端页
   * 都会),所以必须有兜底超时,否则 checkLogin 这种一次性探测会把认领链吊死。
   *
   * **但兜底不能盖过调用方的预算**。曾经这里是写死的 20s:智能体请求"等 5 秒",第一次
   * evaluate 落在刚建好的 about:blank 上排不出来,20s 之后才抛,外层 waitForFunction 直到
   * 那时才有机会看一眼 deadline —— 一条 5 秒的等待实际用了 22 秒。deadline 只在两次轮询
   * **之间**检查,所以单次调用超时多久,整体就超多久。
   */
  async evaluate<T = unknown>(expression: string, budgetMs = EVALUATE_TIMEOUT_MS): Promise<T> {
    return this.evaluateIn(this.scriptTarget ?? this.wc, expression, budgetMs);
  }

  private async evaluateIn<T>(target: ScriptTarget, expression: string, budgetMs = EVALUATE_TIMEOUT_MS): Promise<T> {
    this.throwIfAborted();
    const cap = Math.max(200, Math.min(EVALUATE_MAX_MS, budgetMs));
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      return await this.untilAborted(Promise.race([
        target.executeJavaScript(expression, true) as Promise<T>,
        new Promise<never>((_, reject) => {
          timer = setTimeout(() => reject(new EvaluateTimeoutError(cap)), cap);
        }),
      ]));
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  /**
   * 页面里按 `frameSelector` 找一个框架(iframe),找到同源的就交回它在主进程里对应的 WebFrameMain。
   *
   * 选择器只在外层页面(含 open shadow root)里找。元素和主进程里的框架对上号的办法:往那个框架的 window
   * 上记一个这一次才有的记号,再挨个问主进程里的框架「你身上有没有这个记号」。按位置、按名字对都靠不住
   * (动态插入的框架顺序会变,name 可以重名或为空)。
   *
   * 跨域框架里的文档外层页面读不到(contentDocument 是 null)—— 照实交回「跨域」,由调用方说清做不到。
   */
  async locateFrame(frameSelector: string): Promise<FrameLookup> {
    const token = `f${Date.now().toString(36)}${Math.random().toString(36).slice(2, 10)}`;
    const probe = await this.evaluateIn<{ state: string; tag?: string; src?: string }>(
      this.wc,
      `(() => {
        ${this.deepQueryPrelude(frameSelector)}
        const el = find(document);
        if (!el) return { state: 'missing' };
        if (el.tagName !== 'IFRAME' && el.tagName !== 'FRAME') return { state: 'notFrame', tag: el.tagName };
        if (!el.contentDocument) return { state: 'crossOrigin', src: el.src || '' };
        el.contentWindow.__mosaelFrameToken = ${JSON.stringify(token)};
        return { state: 'ok' };
      })()`,
    );
    if (probe.state === "notFrame") return { state: "notFrame", tag: probe.tag ?? "" };
    if (probe.state === "crossOrigin") return { state: "crossOrigin", src: probe.src ?? "" };
    if (probe.state !== "ok") return { state: "missing" };
    const main = this.wc.mainFrame;
    for (const frame of main.framesInSubtree) {
      if (frame === main) continue;
      const mine = await frame
        .executeJavaScript(`window.__mosaelFrameToken === ${JSON.stringify(token)}`)
        .catch(() => false);
      if (mine) return { state: "ok", frame };
    }
    return { state: "missing" };
  }

  /**
   * 同一个驱动,脚本改送进 `frameSelector` 那个同源框架:按选择器点击、填表、读取、等待……都在框架的文档里做。
   *
   * 送的路是 WebFrameMain.executeJavaScript,不在页面里 eval —— 框架页的 CSP 没放行 unsafe-eval 时页面里的
   * eval 会被拦,主进程送进去的不受它管。每一次都重新找框架:框架里的页面换了(提交表单、刷新),
   * 主进程里的那个对象就作废了。找不到时抛 ElementMissingError,点击 / 输入的短等待会接着等它挂出来。
   */
  inFrame(frameSelector: string): PageDriver {
    const scoped = Object.create(this) as PageDriver;
    scoped.scriptTarget = {
      executeJavaScript: async (code: string, userGesture?: boolean) => {
        const found = await this.locateFrame(frameSelector);
        if (found.state === "ok") return found.frame.executeJavaScript(code, userGesture);
        if (found.state === "missing") throw new ElementMissingError(frameSelector, `frame not found: ${frameSelector}`);
        throw new Error(`frame unreachable (${found.state}): ${frameSelector}`);
      },
    };
    return scoped;
  }

  async waitForFunction(expression: string, timeout = 30_000, poll = 300): Promise<boolean> {
    const deadline = Date.now() + timeout;
    do {
      this.throwIfAborted();
      try {
        // 把**剩余预算**交给 evaluate:否则一次排不出来的求值会按它自己的上限走完,
        // 而 deadline 只在这一圈结束后才被看到 —— 5 秒的等待就变成了 20 秒。
        if (await this.evaluate<boolean>(`!!(${expression})`, deadline - Date.now())) {
          return true;
        }
      } catch {
        // Page may be mid-navigation; retry until the deadline.
      }
      if (Date.now() >= deadline) break;
      await this.wait(Math.min(poll, Math.max(0, deadline - Date.now())));
    } while (Date.now() < deadline);
    return false;
  }

  async waitForUrl(
    predicate: (url: string) => boolean,
    timeout = 30_000,
    poll = 300,
  ): Promise<boolean> {
    const deadline = Date.now() + timeout;
    do {
      this.throwIfAborted();
      if (predicate(this.wc.getURL())) {
        return true;
      }
      await this.wait(poll);
    } while (Date.now() < deadline);
    return false;
  }

  // ---- CSS-based queries -------------------------------------------------

  /**
   * 生成一段 JS 前缀,注入后可用 `find(root)` 取到匹配 `selector` 的元素——会**穿透 open shadow
   * root** 递归查找,并优先返回可见的那个。平台无关,适配器写平台专有脚本时也要用,故公开。
   */
  deepQueryPrelude(selector: string): string {
    const s = JSON.stringify(selector);
    return `const isVisible = (el) => {
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
    };
    const collectMatches = (root, out = []) => {
      out.push(...root.querySelectorAll(${s}));
      for (const child of root.querySelectorAll('*')) {
        if (child.shadowRoot) collectMatches(child.shadowRoot, out);
      }
      return out;
    };
    const find = (root) => {
      const matches = collectMatches(root);
      return matches.find(isVisible) || matches[0] || null;
    };`;
  }

  private visibleExpr(selector: string): string {
    return `(() => { ${this.deepQueryPrelude(selector)} const el = find(document); if (!el) return false;
      const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'; })()`;
  }

  async cssVisible(selector: string, timeout = 8_000): Promise<boolean> {
    return this.waitForFunction(this.visibleExpr(selector), timeout);
  }

  async cssAttached(selector: string, timeout = 8_000): Promise<boolean> {
    return this.waitForFunction(
      `(() => { ${this.deepQueryPrelude(selector)} return find(document); })()`,
      timeout,
    );
  }

  async fillCss(selector: string, value: string): Promise<void> {
    const v = JSON.stringify(value);
    const ok = await this.evaluate<boolean>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return false;
      const proto = el.tagName === 'TEXTAREA'
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
      el.focus();
      setter.call(el, ${v});
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    })()`);
    if (!ok) {
      throw new Error(`fillCss: element not found: ${selector}`);
    }
  }

  async cssValue(selector: string): Promise<string | null> {
    return this.evaluate<string | null>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return null;
      return typeof el.value === 'string' ? el.value : (el.textContent || '');
    })()`);
  }

  async fillField(selector: string, value: string): Promise<void> {
    const v = JSON.stringify(value);
    const ok = await this.evaluate<boolean>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return false;
      el.focus();
      if (el.isContentEditable) {
        try {
          document.execCommand('selectAll', false, null);
          document.execCommand('insertText', false, ${v});
        } catch (e) {
          el.textContent = ${v};
        }
        el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: ${v} }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
      }
      if (el.tagName !== 'INPUT' && el.tagName !== 'TEXTAREA') return false;
      const proto = el.tagName === 'TEXTAREA'
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) {
        setter.call(el, ${v});
      } else {
        el.value = ${v};
      }
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    })()`);
    if (!ok) {
      throw new ElementMissingError(selector, `fillField: element not found: ${selector}`);
    }
  }

  /**
   * **把富文本编辑器清干净** —— 清不掉就别接着打字。
   *
   * 为什么单独一条:抖音的正文编辑器会**恢复上一次的字**(平台自己存草稿),而 `focusAndClearField`
   * 那套(execCommand selectAll + delete)在它身上**静默失败**:字还在,接着打就是往中间插。
   * 真机 2026-10-23 的现场就是"新字和旧字搅在一起":`2. 详细描述…1. 避免空泛的描述2. …`,
   * 于是校验(包含原文)永远不成立,而人看到的是「正文编辑器没有接受填入的描述」。
   *
   * 顺序:真实按键(全选 + 退格)→ execCommand 全选删除 → 直接清 textContent;每一轮都回读,
   * 空了才算数。三轮还清不掉就返回 false —— 让调用方**说清是"清不掉"**,别把原因推给"没接受"。
   */
  async clearRichEditor(selector: string): Promise<boolean> {
    const read = () =>
      this.evaluate<string>(`(() => {
        ${this.deepQueryPrelude(selector)}
        const el = find(document);
        if (!el) return '';
        return (el.innerText || el.textContent || '').replace(/\u200b/g, '').trim();
      })()`).catch(() => '');
    const empty = () => read().then((text) => text.length === 0).catch(() => false);
    for (let round = 0; round < 3; round += 1) {
      //: 先点进去(拿到编辑器自己的光标),再用真实按键全选 + 退格 —— 编辑器认的是这两下。
      await this.pointerClickCss(selector).catch(() => undefined);
      await this.pressSelectAll();
      await this.pressBackspace();
      await this.wait(120);
      if (await empty()) return true;
      //: 真实按键没吃(或它有自定义 keymap):退回 DOM 的全选删除。
      await this.evaluate(`(() => {
        ${this.deepQueryPrelude(selector)}
        const el = find(document);
        if (!el) return false;
        el.focus();
        document.execCommand('selectAll', false, null);
        document.execCommand('delete', false, null);
        el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'deleteContentBackward' }));
        return true;
      })()`).catch(() => false);
      await this.wait(120);
      if (await empty()) return true;
      //: 最后一条:直接清空内容(有些编辑器不吃 execCommand,但认 textContent 被改)。
      await this.evaluate(`(() => {
        ${this.deepQueryPrelude(selector)}
        const el = find(document);
        if (!el) return false;
        el.textContent = '';
        el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'deleteContentBackward' }));
        return true;
      })()`).catch(() => false);
      await this.wait(120);
      if (await empty()) return true;
    }
    return false;
  }

  /** 真实按键「全选」(mac 用 ⌘A,其它平台 Ctrl+A)。 */
  private async pressSelectAll(): Promise<void> {
    const accel = process.platform === "darwin" ? "meta" : "control";
    for (const type of ["keyDown", "keyUp"] as const) {
      this.wc.sendInputEvent({ type, keyCode: "a", modifiers: [accel] });
    }
    await this.wait(60);
  }

  /** 真实按键「退格」。 */
  private async pressBackspace(): Promise<void> {
    for (const type of ["keyDown", "keyUp"] as const) {
      this.wc.sendInputEvent({ type, keyCode: "Backspace" });
    }
    await this.wait(60);
  }

  async focusAndClearField(selector: string): Promise<boolean> {
    return this.evaluate<boolean>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return false;
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
      el.focus();
      if (el.isContentEditable) {
        try {
          document.execCommand('selectAll', false, null);
          document.execCommand('delete', false, null);
        } catch (e) {
          el.textContent = '';
        }
        el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'deleteContentBackward' }));
        el.dispatchEvent(new Event('change', { bubbles: true }));
        return true;
      }
      if (el.tagName !== 'INPUT' && el.tagName !== 'TEXTAREA') return false;
      const proto = el.tagName === 'TEXTAREA'
        ? window.HTMLTextAreaElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
      if (setter) {
        setter.call(el, '');
      } else {
        el.value = '';
      }
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return true;
    })()`);
  }

  async clickCss(selector: string): Promise<void> {
    const ok = await this.evaluate<boolean>(
      `(() => { ${this.deepQueryPrelude(selector)} const el = find(document); if (!el) return false; el.click(); return true; })()`,
    );
    if (!ok) {
      throw new ElementMissingError(selector, `clickCss: element not found: ${selector}`);
    }
  }

  /**
   * 在元素上派发**完整的指针事件序列**(pointerover → pointerdown → mousedown → pointerup →
   * mouseup → click),全程不依赖坐标命中测试。
   *
   * 为什么需要它:`el.click()` 只发一个 `click` 事件。B 站的「立即投稿」是个
   * `<span class="submit-add">`,处理器挂在 pointerdown / mousedown 上时,只发 click 就**毫无反应**
   * ——线上实测:上传已完成、按钮可见未禁用、可信指针点击与 el.click() 都送达过,页面依然不动。
   * 而真实指针点击又依赖视口与命中测试,后台视图里容易落空。这一条把两边的短板都避开:事件齐全,
   * 且不需要"点得中"。代价是 isTrusted 为 false,所以它排在可信点击之后当降级。
   */
  async dispatchFullClickCss(selector: string): Promise<void> {
    const ok = await this.evaluate<boolean>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return false;
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
      const r = el.getBoundingClientRect();
      const base = {
        bubbles: true, cancelable: true, composed: true, view: window,
        clientX: r.x + r.width / 2, clientY: r.y + r.height / 2,
        button: 0, detail: 1,
      };
      const pointer = { ...base, pointerId: 1, pointerType: 'mouse', isPrimary: true };
      const fire = (Ctor, type, extra) => el.dispatchEvent(new Ctor(type, { ...extra }));
      fire(PointerEvent, 'pointerover', { ...pointer, buttons: 0 });
      fire(MouseEvent, 'mouseover', { ...base, buttons: 0 });
      fire(PointerEvent, 'pointerdown', { ...pointer, buttons: 1 });
      fire(MouseEvent, 'mousedown', { ...base, buttons: 1 });
      if (typeof el.focus === 'function') el.focus();
      fire(PointerEvent, 'pointerup', { ...pointer, buttons: 0 });
      fire(MouseEvent, 'mouseup', { ...base, buttons: 0 });
      fire(MouseEvent, 'click', { ...base, buttons: 0 });
      return true;
    })()`);
    if (!ok) {
      throw new Error(`dispatchFullClickCss: element not found: ${selector}`);
    }
  }

  /**
   * **像人那样滚过去**:一格一格发真实 `mouseWheel`,而不是一步 `scrollIntoView`。
   *
   * 发布自动化此前只有 `scrollIntoView`(程序瞬间跳),页面上看不到滚动过程:没有 `scroll` 事件序列、
   * 没有惯性、懒加载来不及触发 —— 机器味最重的一处,也是「按钮明明在那儿却点空」的来源之一
   * (跳过去的同一帧就读了 rect)。维护者 2026-10-23 问起滚动怎么做的。
   *
   * 判定:元素不在「视口内缩 80px」的安全带里就朝那个方向滚,每格 110–200px、间隔 20–50ms 抖动,
   * 最多 12 格;滚到了返回 true。**滚不到就交回调用方退回 `scrollIntoView`** —— 正确性优先。
   */
  private async humanScrollIntoView(selector: string): Promise<boolean> {
    const measure = () =>
      this.evaluate<{ top: number; bottom: number; vh: number; vw: number } | null>(
        `(() => {
          ${this.deepQueryPrelude(selector)}
          const el = find(document);
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return { top: r.top, bottom: r.bottom, vh: innerHeight, vw: innerWidth };
        })()`,
      ).catch(() => null);
    //: 判据是「**整块已经看得见**」,不是一个 80px 的舒适带 —— 后者会把贴在页面顶部的 tab 条
    //: 也"居中"一下,于是刚落地页面就自己滚了一下(维护者 2026-10-23:「为何刚加载页面就会有滚动操作」)。
    const margin = 8;
    for (let step = 0; step < 12; step += 1) {
      this.throwIfAborted();
      const at = await measure();
      if (!at || !at.vh) return false;
      if (at.top >= margin && at.bottom <= at.vh - margin) return true;
      const up = at.top < 0;
      const distance = up ? -at.top + 40 : at.bottom - at.vh + 40;
      const delta = Math.min(240, Math.max(60, distance)) * (up ? -1 : 1);
      this.wc.sendInputEvent({
        type: "mouseWheel",
        x: Math.round(at.vw / 2),
        y: Math.round(at.vh / 2),
        deltaY: delta,
        canScroll: true,
      });
      await this.wait(20 + Math.round(Math.random() * 30));
    }
    return false;
  }

  /**
   * 按页面 CSS 坐标点一下(可信输入)。给 canvas / WebGL / 跨域 iframe 用:
   * 这些没有可读 DOM 或无法从外层用选择器进入,但页面上的位置仍然存在。
   */
  async clickAt(x: number, y: number): Promise<void> {
    if (!Number.isFinite(x) || !Number.isFinite(y) || x < 0 || y < 0) {
      throw new Error("clickAt needs non-negative page coordinates");
    }
    const viewport = await this.evaluate<{ vw: number; vh: number }>(
      "({ vw: innerWidth, vh: innerHeight })",
    );
    this.ensurePointerUsable(viewport, "clickAt");
    if (x >= viewport.vw || y >= viewport.vh) {
      throw new Error(`clickAt: (${x}, ${y}) is outside the ${viewport.vw}×${viewport.vh} viewport`);
    }
    const zoom = (() => {
      try { return safeZoom(this.wc.getZoomFactor()); } catch { return 1; }
    })();
    const tx = Math.round(pageToView(x, zoom));
    const ty = Math.round(pageToView(y, zoom));
    for (let i = 1; i <= 4; i++) {
      this.wc.sendInputEvent({ type: "mouseMove", x: Math.round(tx - 30 + i * 8), y: Math.round(ty - 20 + i * 5) });
      await this.wait(10 + Math.round(Math.random() * 15));
    }
    this.wc.sendInputEvent({ type: "mouseDown", x: tx, y: ty, button: "left", clickCount: 1 });
    await this.wait(40 + Math.round(Math.random() * 50));
    this.wc.sendInputEvent({ type: "mouseUp", x: tx, y: ty, button: "left", clickCount: 1 });
    await this.wait(80);
  }

  async pointerClickCss(selector: string): Promise<void> {
    // scrollIntoView 之后必须**等滚动停下来**再读 rect:页面若是平滑滚动,同步读到的是滚动前的
    // 位置,而 humanClickAt 还要花 100–200ms 移动鼠标,真正点下去时按钮早已不在那儿 —— 命中测试
    // 在 t0 通过、在点击时刻却落空,且不报错。先滚,再等位置稳定,最后才取 rect 与命中测试。
    if (!(await this.humanScrollIntoView(selector))) {
      //: 滚不过去(元素在 iframe 里、或者页面不响应滚轮)才退回程序滚动 —— 那是**兜底**,不是常态。
      await this.evaluate(`(() => {
        ${this.deepQueryPrelude(selector)}
        const el = find(document);
        if (el) el.scrollIntoView({ block: 'center', inline: 'nearest' });
      })()`);
    }
    await this.waitForRectStable(selector);

    // 视口尺寸和 rect 一起取回:同一次 evaluate,不多花一个来回。
    const found = await this.evaluate<{
      x: number;
      y: number;
      width: number;
      height: number;
      vw: number;
      vh: number;
      hit: boolean;
      at: string;
      target: string;
      disabled: boolean;
    } | null>(
      `(() => {
        ${this.deepQueryPrelude(selector)}
        const el = find(document);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return null;
        const cx = Math.round(r.x + r.width / 2), cy = Math.round(r.y + r.height / 2);
        // 落点上**实际**是谁。选择器命中不等于点得到:浮层/遮罩/粘性页脚都会把点击截走,
        // 而 sendInputEvent 打的是坐标,截走了也没人报错。
        const at = document.elementFromPoint(cx, cy);
        const describe = (n) => n
          ? n.tagName + '.' + String(n.className || '').slice(0, 40) + '|' + (n.textContent || '').trim().slice(0, 24)
          : 'null';
        return {
          x: r.x, y: r.y, width: r.width, height: r.height, vw: innerWidth, vh: innerHeight,
          // 命中 = 落点上是目标**本身或它的后代**。
          //
          // 不能把「祖先包含目标」也算命中(原来还有一条 at.contains(el)):祖先包含目标恰恰说明
          // 点击落到了目标**之外**,而 <html>/<body> 包含一切,于是任何脱靶都会被判成命中。
          // 线上真踩过:B 站提交按钮的落点上 elementFromPoint 返回的是 <html>,护栏照样放行,
          // 于是可信点击空发一次、白等 8 秒才降级 —— 本该当场抛错、立刻换下一种点法。
          hit: Boolean(at && (at === el || el.contains(at))),
          at: describe(at), target: describe(el),
          disabled: Boolean(el.disabled) || el.getAttribute('aria-disabled') === 'true'
            || /disabled/.test(String(el.className || '')),
        };
      })()`,
    );
    if (!found) {
      throw new Error(`pointerClickCss: element not found: ${selector}`);
    }
    this.ensurePointerUsable(found, "pointerClickCss");
    plog("pointerClickCss:", selector, {
      target: found.target,
      at: found.at,
      hit: found.hit,
      disabled: found.disabled,
      rect: [Math.round(found.x), Math.round(found.y), Math.round(found.width), Math.round(found.height)],
      viewport: [found.vw, found.vh],
    });
    // 点不到就别假装点了:抛出去让调用方走 el.click() 一类不受遮挡影响的兜底,
    // 而不是打一发空枪再等五分钟超时。
    if (!found.hit) {
      // 两种情况要分开说:落点上压根没有元素(元素在视口之外 / 页面没绘制到那儿),
      // 和落点被别的元素盖住 —— 排查时的下一步完全不同。
      throw new Error(
        found.at === "null"
          ? `pointerClickCss: nothing at click point (target ${found.target} is outside the viewport?)`
          : `pointerClickCss: point is covered by ${found.at} (target ${found.target})`,
      );
    }
    if (found.disabled) {
      throw new Error(`pointerClickCss: target is disabled: ${found.target}`);
    }
    await this.humanClickAt(found);
  }

  /** Focus a (CSS) element and place the caret at the end — for contenteditable editors. */
  async focusEnd(selector: string): Promise<void> {
    const ok = await this.evaluate<boolean>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return false;
      el.focus();
      try {
        const range = document.createRange();
        range.selectNodeContents(el);
        range.collapse(false);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      } catch (e) {}
      return true;
    })()`);
    if (!ok) {
      throw new Error(`focusEnd: element not found: ${selector}`);
    }
  }

  /** Insert text at the caret of a focused editable element (CJK-safe via execCommand). */
  async insertText(selector: string, text: string): Promise<void> {
    await this.focusEnd(selector);
    const t = JSON.stringify(text);
    await this.evaluate(`(() => {
      const ok = document.execCommand('insertText', false, ${t});
      if (!ok) {
        const el = document.activeElement;
        if (el) { el.textContent += ${t}; el.dispatchEvent(new InputEvent('input', { bubbles: true })); }
      }
    })()`);
  }

  /**
   * 把**多行**文本写进富文本编辑器,**换行由编辑器自己成段**。
   *
   * 走 `execCommand`,不走真实按键:真实按键的 Enter 要求窗口焦点落在这一页上,没落上时它
   * **静默地什么都不做** —— 2026-10-23 真机就是这样:四行文案发出去变成一行(每行的"回车"都没生效),
   * 而当时的判定只查"包含原文",照样判通过。
   *
   * 先整段 `insertText`(带 `
`,编辑器认),不行再逐行 `insertText` + `insertLineBreak`。
   */
  async insertTextLines(selector: string, value: string): Promise<void> {
    await this.focusEnd(selector);
    const whole = JSON.stringify(value);
    await this.evaluate(`(() => {
      const el = document.activeElement;
      if (!el) return false;
      document.execCommand('selectAll', false, null);
      document.execCommand('delete', false, null);
      if (document.execCommand('insertText', false, ${whole})) return true;
      return false;
    })()`);
    if (await this.editorHasLines(selector, value.split(/\r?\n/).filter((one) => one.trim()).length)) return;
    const lines = JSON.stringify(value.split(/\r?\n/));
    await this.evaluate(`(() => {
      const el = document.activeElement;
      if (!el) return false;
      document.execCommand('selectAll', false, null);
      document.execCommand('delete', false, null);
      const lines = ${lines};
      lines.forEach((line, index) => {
        document.execCommand('insertText', false, line);
        if (index < lines.length - 1) document.execCommand('insertLineBreak', false, null);
      });
      return true;
    })()`);
  }

  /** 编辑器里现在有几行(空行不算)。 */
  private async editorHasLines(selector: string, expected: number): Promise<boolean> {
    const counted = await this.evaluate<number>(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      const text = (el?.innerText || '').replace(/\u200b/g, '');
      return text.split('\n').filter((line) => line.trim()).length;
    })()`).catch(() => 0);
    return counted >= expected;
  }

  // ---- text-based queries (Playwright :has-text / text= replacement) ------

  async hasText(text: string): Promise<boolean> {
    // 探测类查询:页面没就绪(evaluate 超时/导航中)按「没找到」处理,别让 checkLogin 直接炸。
    return this.evaluate<boolean>(
      `!!(document.body && document.body.innerText.includes(${JSON.stringify(text)}))`,
    ).catch(() => false);
  }

  async hasTextDeep(text: string): Promise<boolean> {
    const t = JSON.stringify(text);
    return this.evaluate<boolean>(`(() => {
      const seen = new Set();
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
      };
      const collect = (root) => {
        if (!root || seen.has(root)) return '';
        seen.add(root);
        let text = root instanceof Document ? (root.body?.innerText || '') : '';
        if (!(root instanceof Document)) {
          for (const el of root.querySelectorAll ? root.querySelectorAll('*') : []) {
            if (visible(el)) text += '\\n' + (el.innerText || el.textContent || '');
          }
        }
        for (const el of root.querySelectorAll ? root.querySelectorAll('*') : []) {
          if (el.shadowRoot) text += '\\n' + collect(el.shadowRoot);
        }
        return text;
      };
      return collect(document).includes(${t});
    })()`).catch(() => false);
  }

  async waitTextGoneDeep(text: string, timeout = 30_000, poll = 1_000): Promise<boolean> {
    const t = JSON.stringify(text);
    return this.waitForFunction(
      `(() => {
        const seen = new Set();
        const visible = (el) => {
          const r = el.getBoundingClientRect();
          return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
        };
        const collect = (root) => {
          if (!root || seen.has(root)) return '';
          seen.add(root);
          let text = root instanceof Document ? (root.body?.innerText || '') : '';
          if (!(root instanceof Document)) {
            for (const el of root.querySelectorAll ? root.querySelectorAll('*') : []) {
              if (visible(el)) text += '\\n' + (el.innerText || el.textContent || '');
            }
          }
          for (const el of root.querySelectorAll ? root.querySelectorAll('*') : []) {
            if (el.shadowRoot) text += '\\n' + collect(el.shadowRoot);
          }
          return text;
        };
        return !collect(document).includes(${t});
      })()`,
      timeout,
      poll,
    );
  }

  async clickByText(
    text: string,
    options: { exact?: boolean; selector?: string } = {},
  ): Promise<void> {
    const t = JSON.stringify(text);
    const selector = JSON.stringify(options.selector ?? "button, [role=button], a");
    const matcher = options.exact
      ? `e.textContent && e.textContent.trim() === ${t}`
      : `e.textContent && e.textContent.trim().includes(${t})`;
    const ok = await this.evaluate<boolean>(`(() => {
      ${PICK_BY_TEXT_JS}
      const els = [...document.querySelectorAll(${selector})];
      const el = clickTarget(els.filter((e) => ${matcher} && visible(e)));
      if (!el) return false;
      el.click();
      return true;
    })()`);
    if (!ok) {
      throw new ElementMissingError(text, `clickByText: no clickable element with text: ${text}`);
    }
  }

  async pointerClickByText(
    text: string,
    options: { exact?: boolean; selector?: string } = {},
  ): Promise<void> {
    //: 先把目标滚进视口(真实滚轮、一格一格),否则下面那次测量拿到的是滚动前的位置。
    const scrolled = options.selector
      ? await this.humanScrollIntoView(options.selector).catch(() => false)
      : false;
    const t = JSON.stringify(text);
    const selector = JSON.stringify(options.selector ?? "button, [role=button], a");
    const matcher = options.exact
      ? `e.textContent && e.textContent.trim() === ${t}`
      : `e.textContent && e.textContent.trim().includes(${t})`;
    const rect = await this.evaluate<{
      x: number;
      y: number;
      width: number;
      height: number;
      vw: number;
      vh: number;
    } | null>(`(() => {
      ${PICK_BY_TEXT_JS}
      const els = [...document.querySelectorAll(${selector})];
      const el = clickTarget(els.filter((e) => visible(e) && ${matcher}));
      if (!el) return null;
      //: 滚轮已经把它带进来了就别再跳(跳 = 页面又动一下);滚不到(iframe / 页面不吃滚轮)才兜底。
      if (${scrolled ? "false" : "true"}) el.scrollIntoView({ block: 'center', inline: 'nearest' });
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, width: r.width, height: r.height, vw: innerWidth, vh: innerHeight };
    })()`);
    if (!rect) {
      throw new Error(`pointerClickByText: no visible element with text: ${text}`);
    }
    this.ensurePointerUsable(rect, "pointerClickByText");
    await this.humanClickAt(rect);
  }

  /**
   * Click an element by its text, piercing open shadow roots (for custom
   * elements like xiaohongshu's <xhs-publish-btn>, whose label lives inside a
   * shadow tree where querySelector/textContent lookups can't see it). The
   * match is scrolled into view and clicked with a real mouse event at its
   * center, so it works regardless of how the component wires its handlers.
   */
  async pointerClickByTextDeep(text: string, options: { exact?: boolean } = {}): Promise<void> {
    const t = JSON.stringify(text);
    const exact = options.exact !== false;
    const rect = await this.evaluate<{
      x: number;
      y: number;
      w: number;
      h: number;
      vw: number;
      vh: number;
    } | null>(`(() => {
      const target = ${t};
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
      };
      const collect = (root, out) => {
        for (const el of root.querySelectorAll('*')) {
          out.push(el);
          if (el.shadowRoot) collect(el.shadowRoot, out);
        }
        return out;
      };
      const matchText = (el) => {
        const text = (el.textContent || '').trim();
        return ${exact} ? text === target : text.includes(target);
      };
      const matches = collect(document, []).filter((el) => visible(el) && matchText(el));
      if (!matches.length) return null;
      const clickable = (el) =>
        el.tagName === 'BUTTON' ||
        el.getAttribute('role') === 'button' ||
        /btn|button/i.test((el.className || '').toString());
      const area = (el) => {
        const r = el.getBoundingClientRect();
        return r.width * r.height;
      };
      matches.sort((a, b) => (clickable(b) - clickable(a)) || (area(a) - area(b)));
      const el = matches[0];
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, w: r.width, h: r.height, vw: innerWidth, vh: innerHeight };
    })()`);
    if (!rect) {
      throw new Error(`pointerClickByTextDeep: no visible element with text: ${text}`);
    }
    this.ensurePointerUsable(rect, "pointerClickByTextDeep");
    await this.humanClickAt({ x: rect.x, y: rect.y, width: rect.w, height: rect.h });
  }

  /** Activate an element with matching text inside a host's open shadow root. */
  async clickInShadow(hostSelector: string, text: string): Promise<boolean> {
    const s = JSON.stringify(hostSelector);
    const t = JSON.stringify(text);
    const ok = await this.evaluate<boolean>(`(() => {
      const host = document.querySelector(${s});
      const root = host && host.shadowRoot;
      if (!root) return false;
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
      };
      const disabled = (el) => {
        const cls = (el.className || '').toString();
        return Boolean(el.disabled) ||
          /disabled/i.test(cls) ||
          el.getAttribute('aria-disabled') === 'true' ||
          el.getAttribute('disabled') === 'true';
      };
      const clickable = (el) =>
        el.tagName === 'BUTTON' ||
        el.getAttribute('role') === 'button' ||
        /btn|button|publish/i.test((el.className || '').toString());
      const area = (el) => {
        const r = el.getBoundingClientRect();
        return r.width * r.height;
      };
      const matches = [...root.querySelectorAll('button, [role=button], div, span')]
        .filter((el) => visible(el) && !disabled(el) && (el.textContent || '').trim() === ${t});
      if (!matches.length) return false;
      matches.sort((a, b) => (clickable(b) - clickable(a)) || (area(a) - area(b)));
      const el = matches[0];
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
      const r = el.getBoundingClientRect();
      const init = {
        bubbles: true,
        cancelable: true,
        composed: true,
        view: window,
        clientX: r.left + r.width / 2,
        clientY: r.top + r.height / 2,
        button: 0
      };
      const fire = (type) => {
        const EventCtor = type.startsWith('pointer') && window.PointerEvent
          ? window.PointerEvent
          : window.MouseEvent;
        el.dispatchEvent(new EventCtor(type, init));
      };
      fire('pointerdown');
      fire('mousedown');
      if (typeof el.click === 'function') {
        el.click();
      } else {
        fire('click');
      }
      fire('mouseup');
      fire('pointerup');
      fire('click');
      return true;
    })()`);
    if (ok) {
      await this.wait(120);
    }
    return ok;
  }

  /**
   * Activate a custom element node without relying on viewport coordinates.
   * Some platform widgets (notably Xiaohongshu's <xhs-publish-btn>) render their
   * internal buttons outside of accessible light/shadow DOM, but expose enabled
   * state on the host element. In that case the stable contract is the host
   * node itself, so trigger the same click/pointer event sequence on that node.
   */
  async activateCustomElement(selector: string): Promise<boolean> {
    const ok = await this.evaluate<boolean>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const host = find(document);
      if (!host) return false;
      const rect = host.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return false;
      const disabled =
        host.getAttribute('submit-disabled') === 'true' ||
        host.getAttribute('disabled') === 'true' ||
        host.getAttribute('aria-disabled') === 'true' ||
        /disabled/i.test((host.className || '').toString());
      if (disabled) return false;
      host.scrollIntoView({ block: 'center', inline: 'nearest' });
      const nextRect = host.getBoundingClientRect();
      const init = {
        bubbles: true,
        cancelable: true,
        composed: true,
        view: window,
        clientX: nextRect.left + nextRect.width / 2,
        clientY: nextRect.top + nextRect.height / 2,
        button: 0
      };
      const fire = (type) => {
        const EventCtor = type.startsWith('pointer') && window.PointerEvent
          ? window.PointerEvent
          : window.MouseEvent;
        host.dispatchEvent(new EventCtor(type, init));
      };
      fire('pointerdown');
      fire('mousedown');
      if (typeof host.click === 'function') {
        host.click();
      } else {
        fire('click');
      }
      fire('mouseup');
      fire('pointerup');
      fire('click');
      return true;
    })()`);
    if (ok) {
      await this.wait(120);
    }
    return ok;
  }

  async waitTextEnabledDeep(
    text: string,
    timeout = 30_000,
    options: { exact?: boolean; hostSelector?: string } = {},
  ): Promise<boolean> {
    const t = JSON.stringify(text);
    const exact = options.exact !== false;
    const hostSelector = options.hostSelector ? JSON.stringify(options.hostSelector) : "null";
    const expr = `(() => {
      const target = ${t};
      const hostSelector = ${hostSelector};
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden';
      };
      const disabled = (el) => {
        let current = el;
        while (current && current.nodeType === Node.ELEMENT_NODE) {
          const cls = (current.className || '').toString();
          if (Boolean(current.disabled) ||
            /disabled/i.test(cls) ||
            current.getAttribute('aria-disabled') === 'true' ||
            current.getAttribute('disabled') === 'true' ||
            current.getAttribute('submit-disabled') === 'true' ||
            current.getAttribute('save-disabled') === 'true') {
            return true;
          }
          const root = current.getRootNode && current.getRootNode();
          current = current.parentElement || (root && root.host) || null;
        }
        return false;
      };
      const collect = (root, out) => {
        for (const el of root.querySelectorAll('*')) {
          out.push(el);
          if (el.shadowRoot) collect(el.shadowRoot, out);
        }
        return out;
      };
      const roots = [];
      if (hostSelector) {
        const host = document.querySelector(hostSelector);
        if (host?.shadowRoot) roots.push(host.shadowRoot);
        if (host) roots.push(host);
      } else {
        roots.push(document);
      }
      return roots.some((root) =>
        collect(root, []).some((el) => {
          const value = (el.textContent || '').trim();
          const textMatches = ${exact} ? value === target : value.includes(target);
          return textMatches && visible(el) && !disabled(el);
        })
      );
    })()`;
    return this.waitForFunction(expr, timeout, 1_000);
  }

  async waitCssEnabled(selector: string, timeout = 30_000): Promise<boolean> {
    const expr = `(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return false;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return false;
      const cls = (el.className || '').toString();
      // hasAttribute('disabled') 这一条是给**自定义元素**的:ytcp-button 之类的禁用态只体现在
      // 属性上,el.disabled 这个 DOM 属性对它们可能压根不存在,只看属性名才判得准。
      return !el.disabled &&
        !el.hasAttribute('disabled') &&
        !/disabled/i.test(cls) &&
        el.getAttribute('aria-disabled') !== 'true' &&
        el.getAttribute('submit-disabled') !== 'true' &&
        el.getAttribute('save-disabled') !== 'true';
    })()`;
    return this.waitForFunction(expr, timeout, 1_000);
  }

  /**
   * Wait until a button whose exact text === `text` exists and is not disabled.
   *
   * **参数是文案,不是选择器。** 驱动上其它方法几乎都收 CSS 选择器,所以这里最容易被顺手传进
   * 一个选择器 —— 而那样它只会去找「文本恰好等于 `#next-button` 的按钮」,永远找不到,于是**静默
   * 恒假**:调用方要么干等满超时再报一句"没就绪",要么直接跳过整段流程。TikTok 与 YouTube 两个
   * 适配器都这么写过,而两处的表现分别是"上传等满 10 分钟超时"和"没走到可见性步骤",谁也看不出
   * 病根在参数上。所以宁可当场炸:选择器请走 waitCssEnabled。
   */
  async waitButtonEnabled(text: string, timeout = 30_000): Promise<boolean> {
    if (/^[#.[]/.test(text.trim())) {
      throw new Error(
        `waitButtonEnabled takes button text, not a selector (got ${JSON.stringify(text.slice(0, 40))}); use waitCssEnabled for selectors`,
      );
    }
    const t = JSON.stringify(text);
    const expr = `(() => {
      const collect = (root, out = []) => {
        for (const el of root.querySelectorAll('button, [role=button]')) out.push(el);
        for (const el of root.querySelectorAll('*')) {
          if (el.shadowRoot) collect(el.shadowRoot, out);
        }
        return out;
      };
      const els = collect(document);
      const el = els.find((e) => e.textContent && e.textContent.trim() === ${t});
      if (!el) return false;
      const rect = el.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return false;
      const cls = (el.className || '').toString();
      return !el.disabled && !/disabled/i.test(cls) && el.getAttribute('aria-disabled') !== 'true';
    })()`;
    return this.waitForFunction(expr, timeout, 1_000);
  }

  // ---- real input events --------------------------------------------------

  /**
   * 逐字真实按键。**间隔带抖动**(25–75ms,偶尔停顿一下)—— 固定 20ms 的等距输入本身就是
   * 一条"这是程序"的证据,而风控会看节奏(2026-10-23:小红书点发布时要求扫码验证)。
   */
  async type(text: string): Promise<void> {
    for (const [index, ch] of [...text].entries()) {
      this.throwIfAborted();
      this.wc.sendInputEvent({ type: "char", keyCode: ch });
      const jitter = 25 + Math.random() * 50;
      //: 每打十几个字停一下,像人在想下一句怎么写。
      const pause = index > 0 && index % 12 === 0 ? 120 + Math.random() * 260 : 0;
      await this.wait(Math.round(jitter + pause));
    }
  }

  /**
   * **一行一行地打**:每行打完按一次真实回车,再打下一行。
   *
   * 为什么不把带 `\n` 的整段交给 `type()`:那些换行是「字符」,富文本编辑器往往先把它当普通文字收下,
   * 等失焦/下一次渲染才一次性变成段落 —— 人看到的就是「先出现一整段,然后一瞬间全部换行」
   * (维护者 2026-10-23 观察到的正是这个)。逐行打 + 真实回车,格式是**边打边成形的**,
   * 平台侧看到的也才是「人在分行写」。
   */
  async typeLines(text: string, options: { sacrificeFirstChar?: boolean } = {}): Promise<void> {
    const lines = text.split(/\r?\n/);
    for (const [index, line] of lines.entries()) {
      if (line) {
        //: 个别编辑器(X 的 DraftJS)会把聚焦/回车后的第一次 char 事件吞掉(2026-12-19 真机实测:
        //: 每段第一个字丢失)。先送一个空格当牺牲字符,被吞掉时正文一个字不少;若后续版本不再吞,
        //: 调用方的正文校验会发现多出的空格并回退到整段写入,不会把脏文本发出去。
        if (options.sacrificeFirstChar) await this.type(" ");
        await this.type(line);
      }
      if (index < lines.length - 1) {
        await this.pressKey("Enter");
        //: 换行之后停一下再打下一行,别让回车和下一行挤在同一毫秒里。
        await this.wait(90 + Math.round(Math.random() * 160));
      }
    }
  }

  async pressKey(key: "Enter" | "Escape" | "Space" | "Tab" | "Backspace"): Promise<void> {
    const code = KEY_MAP[key] ?? key;
    this.wc.sendInputEvent({ type: "keyDown", keyCode: code });
    if (key !== "Backspace") this.wc.sendInputEvent({ type: "char", keyCode: key === "Space" ? " " : code });
    this.wc.sendInputEvent({ type: "keyUp", keyCode: code });
    await this.wait(60);
  }

  /**
   * 用真实按键清空当前焦点字段(isTrusted=true,不碰 value setter)。
   *
   * 修饰键名必须是 `meta`,不是 `cmd` —— Electron 的 sendInputEvent 只认
   * shift/control/alt/meta,写 `cmd` 会被当成未知修饰键**静默忽略**:全选没发生,退格只删掉一个
   * 字符,新文本追加在旧文本后面。这条是实测踩出来的。
   *
   * 全选删除之后再校验一次:某些编辑器不响应全选(富文本、自定义 keymap),此时退回逐个退格 ——
   * 仍然全程是真实按键。
   */
  private async clearFocusedField(selector: string): Promise<void> {
    const accel = process.platform === "darwin" ? "meta" : "control";
    for (const type of ["keyDown", "keyUp"] as const) {
      this.wc.sendInputEvent({ type, keyCode: "a", modifiers: [accel] });
    }
    await this.wait(40);
    for (const type of ["keyDown", "keyUp"] as const) {
      this.wc.sendInputEvent({ type, keyCode: "Backspace" });
    }
    await this.wait(60);

    const left = (await this.fieldText(selector).catch(() => "")) ?? "";
    if (!left.length) return;
    // 全选没吃到:逐个退格。上限防止在「删不掉」的字段上无限敲。
    for (let i = 0; i < Math.min(left.length + 4, 400); i++) {
      this.throwIfAborted();
      for (const type of ["keyDown", "keyUp"] as const) {
        this.wc.sendInputEvent({ type, keyCode: "Backspace" });
      }
      if (i % 20 === 19) await this.wait(20);
    }
    await this.wait(80);
  }

  /** 字段当前的文本:`<input>`/`<textarea>` 读 value,contenteditable 读 innerText。 */
  private async fieldText(selector: string): Promise<string | null> {
    return this.evaluate<string | null>(`(() => {
      ${this.deepQueryPrelude(selector)}
      const el = find(document);
      if (!el) return null;
      return typeof el.value === 'string' ? el.value : (el.innerText || el.textContent || '');
    })()`);
  }

  /**
   * 用**真实按键**把文本敲进字段(全程 isTrusted=true)。
   *
   * 为什么值得费这个劲:`fillCss` / `fillField` / `insertText` 都是「native value setter + 派发
   * input/change」或 `dispatchEvent`,事件 `isTrusted === false` —— 平台风控一查就知道不是人打的。
   * 而标题、简介这些字段恰恰是最容易被审查的。这里改成落焦点(优先可信点击)→ 真实按键全选删除 →
   * 逐字符真实按键输入,和人手打字走的是同一条输入管线。
   *
   * **必须校验**:真实输入会触发平台自己的输入处理 —— @提及 / #话题 的自动补全弹层、长度截断、
   * 富文本编辑器的改写,都可能让最终文本和期望不一致。校验不过就抛错,让调用方降级回 DOM 事件那条
   * (宁可 isTrusted=false,也不能把简介写坏)。
   */
  async typeInto(selector: string, text: string): Promise<void> {
    // 落焦点:优先可信点击(等于人先点一下输入框);点不到再退回 el.focus()。
    await this.pointerClickCss(selector).catch(async () => {
      const focused = await this.evaluate<boolean>(`(() => {
        ${this.deepQueryPrelude(selector)}
        const el = find(document);
        if (!el || typeof el.focus !== 'function') return false;
        el.focus();
        return true;
      })()`);
      if (!focused) throw new Error(`typeInto: element not found or not focusable: ${selector}`);
    });
    await this.clearFocusedField(selector);
    await this.type(text);
    await this.wait(120);
    const landed = (await this.fieldText(selector).catch(() => null)) ?? "";
    // 平台常有长度上限,所以按「前缀一致」判定而不是全等;差得多就说明被弹层/改写搅了。
    const expected = text.trim();
    const actual = landed.trim();
    if (!actual.startsWith(expected.slice(0, Math.min(expected.length, 12))) || actual.length < expected.length * 0.6) {
      throw new Error(
        `typeInto: text did not land (want ${JSON.stringify(expected.slice(0, 24))}…, got ${JSON.stringify(actual.slice(0, 24))}…)`,
      );
    }
  }

  // ---- file upload via CDP ------------------------------------------------

  /**
   * 往文件框塞文件。`exact`:**只认这个选择器**(浏览器自动化的「上传文件」节点上用户点名的那一个),
   * 找不到就是找不到。不给的是发布适配器那种「这个平台的上传框大概长这样」:没对上时退回页面上第一个
   * 文件框(平台常把它藏进 shadow DOM)。见 findFileInputNode。
   */
  async setFiles(selector: string, filePath: string | string[], opts: FileInputLookup = {}): Promise<void> {
    this.throwIfAborted();
    const nodeId = await this.findFileInputNode(selector, opts);
    this.throwIfAborted();
    await this.wc.debugger.sendCommand("DOM.setFileInputFiles", {
      //: 图文一次交多份(顺序就是数组顺序)—— 平台的图片 input 都是 multiple。
      files: Array.isArray(filePath) ? filePath : [filePath],
      nodeId,
    });
  }

  /**
   * **点一下、再把文件交给它** —— 给"点开才创建 input"的平台用(抖音文章的封面就是这种)。
   *
   * 这类上传器页面上**根本没有 `input[type=file]`**:点了上传区,平台才临时造一个、弹出系统选文件框。
   * `setFiles(selector, …)` 在那种页面上永远等不到元素。这里走 CDP 的**文件选择框拦截**:
   * `Page.setInterceptFileChooserDialog` 打开后点一下上传区,平台弹出的选择框被拦下,
   * 事件里带 `backendNodeId` —— 直接 `DOM.setFileInputFiles` 把文件塞给那个瞬时 input。
   *
   * @param trigger 触发上传区的动作(通常是按文案可信点击)
   * @returns 平台是否真的弹出了文件选择框
   */
  async chooseFilesByClicking(trigger: () => Promise<void>, files: string[], timeout = 15_000): Promise<boolean> {
    this.ensureDebugger();
    const debuggerApi = this.wc.debugger;
    let nodeId: number | null = null;
    let arrived: () => void = () => undefined;
    const opened = new Promise<void>((resolve) => {
      arrived = resolve;
    });
    const onMessage = (_event: unknown, method: string, params: { backendNodeId?: number }) => {
      if (method !== "Page.fileChooserOpened") return;
      nodeId = params.backendNodeId ?? null;
      arrived();
    };
    debuggerApi.on("message", onMessage as never);
    try {
      await debuggerApi.sendCommand("Page.enable");
      await debuggerApi.sendCommand("Page.setInterceptFileChooserDialog", { enabled: true });
      await trigger();
      const got = await Promise.race([
        opened.then(() => true),
        new Promise<boolean>((resolve) => setTimeout(() => resolve(false), timeout)),
      ]);
      if (!got || nodeId === null) return false;
      await debuggerApi.sendCommand("DOM.setFileInputFiles", { files, backendNodeId: nodeId });
      return true;
    } finally {
      debuggerApi.removeListener("message", onMessage as never);
      await debuggerApi.sendCommand("Page.setInterceptFileChooserDialog", { enabled: false }).catch(() => undefined);
    }
  }

  async fileInputAttached(selector = 'input[type="file"]', timeout = 8_000, opts: FileInputLookup = {}): Promise<boolean> {
    const deadline = Date.now() + timeout;
    do {
      this.throwIfAborted();
      try {
        await this.findFileInputNode(selector, opts);
        return true;
      } catch {
        await this.wait(300);
      }
    } while (Date.now() < deadline);
    return false;
  }

  async fillInputNearText(text: string, value: string): Promise<boolean> {
    const t = JSON.stringify(text);
    const v = JSON.stringify(value);
    return this.evaluate<boolean>(`(() => {
      const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
      const candidates = [...document.querySelectorAll('label, div, span')]
        .filter((el) => visible(el) && (el.textContent || '').trim() === ${t});
      for (const label of candidates) {
        const scopes = [
          label,
          label.parentElement,
          label.parentElement?.parentElement,
          label.parentElement?.nextElementSibling,
          label.parentElement?.parentElement?.querySelector(':scope > div:last-child')
        ].filter(Boolean);
        for (const scope of scopes) {
          const input = scope.querySelector('input[type="text"], input:not([type]), textarea');
          if (!input || !visible(input)) continue;
          const proto = input.tagName === 'TEXTAREA'
            ? window.HTMLTextAreaElement.prototype
            : window.HTMLInputElement.prototype;
          const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
          input.focus();
          setter.call(input, ${v});
          input.dispatchEvent(new Event('input', { bubbles: true }));
          input.dispatchEvent(new Event('change', { bubbles: true }));
          return true;
        }
      }
      return false;
    })()`);
  }

  async diagnostics(): Promise<Record<string, unknown>> {
    return this.evaluate<Record<string, unknown>>(`(() => {
      const visible = (el) => !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);
      const pick = (el) => ({
        tag: el.tagName.toLowerCase(),
        type: el.getAttribute('type'),
        role: el.getAttribute('role'),
        text: (el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 100),
        placeholder: el.getAttribute('placeholder'),
        className: (el.getAttribute('class') || '').slice(0, 140),
        id: el.id || null,
        src: el.getAttribute('src'),
        accept: el.getAttribute('accept')
      });
      return {
        url: location.href,
        title: document.title,
        text: (document.body?.innerText || '').replace(/\\s+/g, ' ').slice(0, 1000),
        inputs: [...document.querySelectorAll('input, textarea')].slice(0, 80).map(pick),
        visibleInputs: [...document.querySelectorAll('input, textarea')].filter(visible).slice(0, 60).map(pick),
        fileInputs: [...document.querySelectorAll('input[type="file"]')].map(pick),
        editables: [...document.querySelectorAll('[contenteditable]')].slice(0, 40).map(pick),
        buttons: [...document.querySelectorAll('button, [role="button"], a')].filter(visible).slice(0, 100).map(pick),
        iframes: [...document.querySelectorAll('iframe')].slice(0, 20).map(pick)
      };
    })()`);
  }

  /** debugger 可能已被 accountViews 为注入 stealth 提前 attach:复用即可,别二次 attach(会抛)。 */
  private ensureDebugger(): void {
    if (!this.debuggerAttached && !this.wc.debugger.isAttached()) {
      this.wc.debugger.attach("1.3");
      this.debuggerAttached = true;
    }
  }

  /**
   * 给「没有布局」的后台视图造一个真实视口。
   *
   * 未挂进窗口的 WebContentsView 视口是 0×0(实测:挂进窗口但 bounds 移出屏幕、或摆到可视区
   * 下方,同样是 0×0——只有真正在可视区内才有布局)。视口为 0 时所有基于坐标的输入都落空:
   * `scrollIntoView` 把元素"居中"到负坐标,`sendInputEvent` 打过去点不到任何东西,**而且不报错**
   * ——表现成「表单填得好好的,就是发不出去」。
   *
   * 为什么不干脆改用 `el.click()`:那样事件 `isTrusted === false`,风控一眼能认出来。B 站和
   * 微信视频号的提交按钮特意走真实输入(见 humanClickAt 的拟人化点击)正是为了这个。
   * `Emulation.setDeviceMetricsOverride` 与控件实际大小无关,能让页面按给定尺寸真正布局——
   * 实测后台视图加了它之后 sendInputEvent 能命中,且事件仍然 isTrusted。两头都保住。
   */
  async setMetricsOverride(width: number, height: number): Promise<void> {
    this.ensureDebugger();
    await this.wc.debugger.sendCommand("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: false,
    });
  }

  /** 撤销视口覆盖。视图被亮到前台前必须撤,否则页面会被锁在覆盖尺寸上、和窗口对不上。 */
  async clearMetricsOverride(): Promise<void> {
    if (!this.debuggerAttached && !this.wc.debugger.isAttached()) return;
    await this.wc.debugger
      .sendCommand("Emulation.clearDeviceMetricsOverride")
      .catch(() => undefined);
  }

  private async findFileInputNode(selector: string, { exact = false, frame = "", last = false }: FileInputLookup = {}): Promise<number> {
    this.throwIfAborted();
    this.ensureDebugger();
    await this.wc.debugger.sendCommand("DOM.enable");
    //: 在框架里找时要 pierce:同源 iframe 的文档只有这样才出现在树上(带着 nodeId)。
    const doc = (await this.wc.debugger.sendCommand("DOM.getDocument", { depth: -1, pierce: Boolean(frame) })) as {
      root: DomNode;
    };
    const scope = frame ? await this.frameDocumentNode(doc.root, frame) : doc.root.nodeId;
    const found = (await this.wc.debugger.sendCommand(last ? "DOM.querySelectorAll" : "DOM.querySelector", {
      nodeId: scope,
      selector,
    })) as { nodeId?: number; nodeIds?: number[] };
    const matched = last ? ((found.nodeIds ?? []).filter(Boolean).at(-1) ?? 0) : (found.nodeId ?? 0);
    if (!matched && frame) throw new Error(`setFiles: file input not found in frame ${frame}: ${selector}`);
    if (!matched) {
      const flattened = (await this.wc.debugger.sendCommand("DOM.getFlattenedDocument", {
        depth: -1,
        pierce: true,
      })) as {
        nodes: Array<{ nodeId: number; nodeName: string; attributes?: string[] }>;
      };
      if (exact) {
        // 点了名的选择器:文档里没有就到每个 shadow root 里按同一个选择器找,仍然只认它。
        for (const root of flattened.nodes.filter((node) => node.nodeName === "#document-fragment")) {
          const inShadow = (await this.wc.debugger.sendCommand("DOM.querySelector", {
            nodeId: root.nodeId,
            selector,
          })) as { nodeId: number };
          if (inShadow.nodeId) return inShadow.nodeId;
        }
        throw new Error(`setFiles: file input not found: ${selector}`);
      }
      const fallback = flattened.nodes.find((node) => {
        if (node.nodeName !== "INPUT") {
          return false;
        }
        const attributes = node.attributes ?? [];
        for (let i = 0; i < attributes.length; i += 2) {
          if (attributes[i] === "type" && attributes[i + 1] === "file") {
            return true;
          }
        }
        return false;
      });
      if (fallback?.nodeId) {
        return fallback.nodeId;
      }
      throw new Error(`setFiles: file input not found: ${selector}`);
    }
    return matched;
  }

  /** `frameSelector` 那个 iframe 的文档在 CDP 树上的 nodeId(树要用 pierce 取)。找不到就说清是哪个框架。 */
  private async frameDocumentNode(root: DomNode, frameSelector: string): Promise<number> {
    const host = (await this.wc.debugger.sendCommand("DOM.querySelector", {
      nodeId: root.nodeId,
      selector: frameSelector,
    })) as { nodeId: number };
    const walk = (node: DomNode): DomNode | null => {
      if (node.nodeId === host.nodeId) return node;
      for (const child of [...(node.children ?? []), ...(node.contentDocument ? [node.contentDocument] : [])]) {
        const hit = walk(child);
        if (hit) return hit;
      }
      return null;
    };
    const documentId = host.nodeId ? walk(root)?.contentDocument?.nodeId : undefined;
    if (!documentId) throw new Error(`setFiles: frame not found: ${frameSelector}`);
    return documentId;
  }

  // ---- misc ---------------------------------------------------------------

  async removeElements(selector: string): Promise<void> {
    await this.evaluate(
      `document.querySelectorAll(${JSON.stringify(selector)}).forEach((e) => e.remove())`,
    );
  }

  /**
   * 存一张 PNG。**必须带超时**:后台账号视图不参与合成,`capturePage()` 在这种视图上可能永不
   * resolve(不是返回空图 —— 是挂住)。而这个方法的唯一调用点 captureFailure 位于失败分支里、
   * 在 reportTask **之前**:一挂就连锁成「日志已记 runTask error,但后端永远收不到回报」——
   * 任务永久停在 running、finally 不执行、镜像不停推帧、账号从 running 集合里再也放不出来。
   * 线上确实这么挂过,所以这里与 captureBase64 用同一套竞速。
   */
  async screenshot(path: string): Promise<void> {
    const image = await Promise.race([
      this.wc.capturePage(),
      new Promise<null>((resolve) => setTimeout(() => resolve(null), 5_000)),
    ]);
    if (!image || image.isEmpty()) {
      throw new Error("capturePage produced no image (view is not composited?)");
    }
    await writeFile(path, image.toPNG());
  }

  /** 截当前画面为 data URL(缩小到 480 宽省流)。优先用离屏渲染 paint 事件缓存的最近一帧(离屏
   *  视图 capturePage 空白,帧只从 paint 来);没有再退回 capturePage(竞速超时,绝不挂起)。 */
  async captureBase64(): Promise<string | null> {
    try {
      if (this.latestFrame && !this.latestFrame.isEmpty()) {
        return this.latestFrame.resize({ width: 480 }).toDataURL();
      }
      const image = await Promise.race([
        this.wc.capturePage(),
        new Promise<null>((resolve) => setTimeout(() => resolve(null), 3_000)),
      ]);
      if (!image || image.isEmpty()) return null;
      return image.resize({ width: 480 }).toDataURL();
    } catch {
      return null;
    }
  }

  /**
   * 截获这一页发出的、URL 命中 `endpoint` 的响应正文,直到 `stop()`。
   *
   * 用来读平台发布接口返回的作品 ID(见 publishedPost.ts)。走 CDP 的 Network 域:页面自己的
   * fetch/XHR 我们改不了也不该改,但浏览器看得见它们的响应。只收命中的那几个,正文截到 256KB ——
   * 这不是抓包,是等一个确定的回执。
   *
   * 出任何错都只是「没读到」:发布本身不能因为记录失败而失败。
   */
  captureResponses(endpoint: RegExp): { stop(): Promise<Array<{ url: string; body: string }>> } {
    const pending = new Map<string, string>();
    const bodies: Array<Promise<{ url: string; body: string } | null>> = [];
    const onMessage = (_event: unknown, method: string, params: Record<string, unknown>): void => {
      if (method === "Network.responseReceived") {
        const response = params.response as { url?: string } | undefined;
        if (response?.url && endpoint.test(response.url)) pending.set(String(params.requestId), response.url);
      } else if (method === "Network.loadingFinished") {
        const requestId = String(params.requestId);
        const url = pending.get(requestId);
        if (!url) return;
        pending.delete(requestId);
        bodies.push(
          (this.wc.debugger.sendCommand("Network.getResponseBody", { requestId }) as Promise<{ body?: string; base64Encoded?: boolean }>)
            .then((result) => {
              const raw = result.base64Encoded ? Buffer.from(result.body ?? "", "base64").toString("utf8") : (result.body ?? "");
              return { url, body: raw.slice(0, 256 * 1024) };
            })
            .catch(() => null),
        );
      }
    };
    try {
      this.ensureDebugger();
      this.wc.debugger.on("message", onMessage);
      void this.wc.debugger.sendCommand("Network.enable").catch(() => undefined);
    } catch (error) {
      plog("captureResponses unavailable:", String(error).slice(0, 120));
    }
    return {
      stop: async () => {
        try {
          this.wc.debugger.removeListener("message", onMessage);
          // 只在「提交 → 等确认」这一段开着(PUBLISHING.md:不让 CDP 常驻干扰页面)。
          void this.wc.debugger.sendCommand("Network.disable").catch(() => undefined);
        } catch {
          // webContents 已销毁
        }
        const settled = await Promise.all(bodies);
        return settled.filter((item): item is { url: string; body: string } => item !== null);
      },
    };
  }

  detach(): void {
    if (this.debuggerAttached) {
      try {
        this.wc.debugger.detach();
      } catch {
        // already detached
      }
      this.debuggerAttached = false;
    }
  }
}
