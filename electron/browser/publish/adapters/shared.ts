import type { ContentKind, PublishTask } from "../publishTypes";
import type { SupportedPlatform } from "../platforms";
import { platformName, resolvePlatform } from "../platforms";
import type { PageDriver } from "../../driver/pageDriver";
import { plog } from "../../log";
import { t } from "../../../i18n.cjs";

export interface PublishAdapter {
  /**
   * 这个适配器真做得到的形状(ADR 0076)。后端注册表声明平台**能发**什么,这里声明我们**实现了**
   * 什么 —— 两者对不上由测试发现(见 electron/browser/publish/adapters/supports.test.ts)。
   * **必填**:没有"没声明就当只有视频"这一档,漏声明是类型错误。
   */
  readonly supports: readonly ContentKind[];
  openCreatorPage(): Promise<void>;
  checkLogin(): Promise<boolean>;
  uploadVideo(videoPath: string): Promise<void>;
  /** 图文:一次交多份图片,顺序就是数组顺序。 */
  uploadImages?(paths: string[]): Promise<void>;
  /** 文章封面(有的平台必填,而且是"点了才创建 input"的上传区)。`paths` 最多一张。 */
  uploadCover?(paths: string[]): Promise<void>;
  /** 正文 / 长文(富文本编辑器)。 */
  fillBody?(body: string): Promise<void>;
  fillTitle(title: string): Promise<void>;
  fillTags(tags: string[]): Promise<void>;
  submit(): Promise<void>;
  waitResult(): Promise<void>;
  /** 适配器在页面上已经确认过的作品 ID(有的平台详情页会直接显示)。接口没读到时补上。 */
  knownPostId?(): string | null;
}

/**
 * 适配器报给用户的失败原因。它会被回报给后端、出现在任务行里,所以按界面语言翻(见 electron/i18n.cjs
 * 的 publishErr_*),主语是平台名。从平台页面上抄来的原文(比如被拒的理由)作为参数放进句子,不拼接。
 */
export const publishError = (
  platform: SupportedPlatform,
  key: string,
  params: Record<string, unknown> = {},
): Error => new Error(t(key, { platform: platformName(platform), ...params }));

export const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

// 站内文案:拿去和真实中文站点做文本匹配的**选择器**,不是本应用的 UI 文案 —— 翻译了就点不中。
// 提成常量而不是行内字面量:行内时 `// i18n-ok` 只能挂在 `{` 后面,prettier 会把它挪进块内,
// 而 check-i18n 的豁免是逐行判的(规则 5),挪走就漏判。属性/声明后的行尾注释 prettier 不动
// (与下方各平台配置里 submitText 等的写法一致)。
export const TEXT_PUBLISH_VIDEO = "发布视频"; // i18n-ok
export const TEXT_NEW_TOPIC = "新建话题"; // i18n-ok

// Generous because real video uploads/transcoding can take minutes.
export const UPLOAD_TIMEOUT = 10 * 60 * 1000;
export const RESULT_TIMEOUT = 2 * 60 * 1000;
export const ACTION_TIMEOUT = 30 * 1000;
export const HUMAN_INTERVENTION_TIMEOUT = 10 * 60 * 1000;

/** 收尾判定失败时,把「当时页面究竟是什么」记下来:URL + 正文开头。
 *
 * 没有这条,故障在日志里只剩一句 `did not confirm publish`,而「平台改版导致文案/选择器失配」
 * 和「按钮点了但没生效」是两种完全不同的原因,却长得一模一样——只能靠猜。 */
export async function plogPageState(tag: string, driver: PageDriver): Promise<void> {
  const text = await driver
    .evaluate<string>(`(document.body?.innerText || '').slice(0, 300)`)
    .catch(() => "");
  plog(tag, { url: driver.url(), text });
}

/**
 * 真人打字上限:短文案走真实按键(isTrusted=true),长正文仍走粘贴/整段插入。
 *
 * 人手在平台里发帖,标题、短简介会逐字敲;几千字长文则直接粘贴,逐字敲既不像真人也会把任务拖到超时。
 * 超过上限直接走调用方原来的粘贴路径,而不是假装逐字输入。
 */
export const HUMAN_TYPING_MAX_CHARS = 480;
/** 标签/话题后缀一般只有几个字:同样走真实按键。 */
export const HUMAN_TYPING_SUFFIX_MAX_CHARS = 80;

async function clearQuietly(driver: PageDriver, selector: string): Promise<void> {
  try {
    await driver.focusAndClearField(selector);
  } catch {
    // 假驱动/极少数不可聚焦控件没有这个方法:让调用方的 fallback 自己处理。
  }
}

/** 短文本优先模拟真人按键输入,超长或真实输入落不稳时回退到原粘贴路径。 */
export async function typeTextOrPaste(
  driver: PageDriver,
  what: string,
  selector: string,
  text: string,
  fallback: () => Promise<unknown>,
  options: { multiline?: boolean; maxChars?: number } = {},
): Promise<void> {
  const maxChars = options.maxChars ?? HUMAN_TYPING_MAX_CHARS;
  if ([...text].length > maxChars) {
    plog(`${what}: ${text.length} chars over typing budget (${maxChars}), using paste path`);
    await clearQuietly(driver, selector);
    await fallback();
    return;
  }
  await typeOrFill(driver, what, selector, text, async () => {
    await clearQuietly(driver, selector);
    await fallback();
  }, async () => {
    if (!options.multiline) {
      await driver.typeInto(selector, text);
      return;
    }
    try {
      await driver.pointerClickCss(selector);
    } catch {
      // 悬浮面板未挂上时退回 el.focus() + clearFocusedField。
    }
    await driver.focusAndClearField(selector);
    await driver.typeLines(text);
  });
}

/** 在已有文本末尾人肉追加标签/话题后缀,失败时回退到 DOM 插入(不清空已有正文)。 */
export async function typeAppendOrPaste(
  driver: PageDriver,
  what: string,
  selector: string,
  text: string,
  fallback: () => Promise<unknown>,
): Promise<void> {
  if ([...text].length > HUMAN_TYPING_SUFFIX_MAX_CHARS) {
    await fallback();
    return;
  }
  try {
    await driver.focusEnd(selector);
    await driver.type(text);
    plog(`${what}: typed suffix (trusted)`);
  } catch (error) {
    plog(`${what}: suffix typing fell back to DOM insert —`, String(error).replace(/^Error: /, "").slice(0, 130));
    await fallback();
  }
}
/**
 * 填字段:**优先真实按键**(isTrusted=true),落不稳再退回 DOM 事件那条。
 *
 * 为什么值得:`fillCss` / `fillField` / `insertText` 都是「native value setter + 派发 input/change」
 * 或 `dispatchEvent`,事件 isTrusted=false —— 而标题、简介恰恰是平台最会审查的字段。真实按键走的是
 * 和人手打字同一条输入管线。
 *
 * 为什么必须能降级:真实输入会触发平台自己的输入处理 —— @提及 / #话题 的自动补全弹层、长度截断、
 * 富文本编辑器改写,都可能让最终文本和期望不一致。typeInto 因此自带校验,校验不过就抛;这里接住并
 * 降级。**宁可 isTrusted=false,也不能把文案写坏。**
 */
export async function typeOrFill(
  driver: PageDriver,
  what: string,
  selector: string,
  text: string,
  fallback: () => Promise<unknown>,
  /**
   * 「可信输入」这一步具体怎么打。默认 `typeInto`(聚焦 + 清空 + 逐字);
   * 多行正文要传**逐行打**(`driver.typeLines`),否则换行会事后才成段。
   */
  trusted: () => Promise<void> = () => driver.typeInto(selector, text),
): Promise<void> {
  try {
    await trusted();
    plog(`${what}: typed (trusted)`);
  } catch (error) {
    plog(`${what}: trusted typing did not stick, falling back to DOM events —`, String(error).replace(/^Error: /, "").slice(0, 130));
    await fallback();
  }
}

/**
 * 按文案点击:**先可信、后降级**。
 *
 * pointerClickByText 发真实鼠标事件(isTrusted=true),但依赖真实布局与命中测试 —— 视图挂成悬浮面板
 * 之后才具备(见 publishWorker 里 panelAttach 早于 openCreatorPage)。挂不上或被遮挡时它会**显式抛错**,
 * 这里接住并退回 el.click():isTrusted 为 false,但点得到。
 */
export async function clickTextPreferTrusted(
  driver: PageDriver,
  text: string,
  options?: { exact?: boolean; selector?: string },
): Promise<void> {
  try {
    await driver.pointerClickByText(text, options);
  } catch {
    await driver.clickByText(text, options);
  }
}

/**
 * 「这个账号分区里存着登录态吗」——**页面无关**的那一条判据。
 *
 * 登录轮询在用户此刻停留的页面上反复问 `checkLogin()`,而各平台登录完落在哪一页由它们自己决定:
 * YouTube 走完 Google 登录会把人送到 `www.youtube.com`(看视频那个站),那里既没有文件输入、
 * 也没有任何 Studio 字样 —— 只认创作页长相的判据在这里必然答错,于是**登上了却一直显示未登录**。
 *
 * 只用作正向补充,且必须排在「当前在登录页」之后:会话过期时平台会把人重定向回登录页,那一条
 * 先命中,残留 cookie 不会把已失效的会话说成有效。没配 `session` 的平台原样返回 false。
 */
export async function hasStoredSession(driver: PageDriver, platform: SupportedPlatform): Promise<boolean> {
  const { session } = resolvePlatform(platform);
  if (!session) return false;
  // **只在平台自己的站上算数。** cookie 说的是「分区里存着一个会话」,它不解释当前这一页是什么:
  // 用户点「用 Google 继续」时人在 accounts.google.com,而分区里可能还躺着一枚过期的旧 cookie。
  // 那一刻判成已登录不只是显示错 —— 登录成功会自动收起内嵌浏览器,人还在登录,窗口就没了。
  if (!onPlatformSite(driver.url(), session.hosts)) return false;
  const ok = await driver.hasCookie(session.url, session.cookies);
  if (ok) plog(`${platform} checkLogin: session cookie present (independent of the current page)`);
  return ok;
}

/** 当前页面是不是这个平台自己的站(按域名后缀,子域算)。 */
function onPlatformSite(url: string, hosts: readonly string[]): boolean {
  let hostname: string;
  try {
    hostname = new URL(url).hostname.toLowerCase();
  } catch {
    return false; // about:blank / 空串 —— 谈不上"在平台站上"
  }
  return hosts.some((host) => hostname === host || hostname.endsWith(`.${host}`));
}

/**
 * 把用户给的话题**规范成平台认的那一格**。
 *
 * 小红书话题只认「中英文 / 数字 / 下划线」([social-auto-upload 的实测结论](
 * https://github.com/dreammis/social-auto-upload/blob/main/uploader/xiaohongshu_uploader/main.py),
 * 它的做法是逐字打 `#tag`、候选没出现就跳过)。
 * 用户从别处复制来的标签常带**顿号、逗号、书名号、emoji** —— 平台收到会弹
 * 「话题内不允许包含特殊符号」(2026-10-23 真机截图),话题框挂着、后面的话题全加不进去。
 *
 * 这里做两件事:① 去掉 # 头和空白(原有);② 把**不允许的字符整个丢掉**,把顿号 / 逗号
 * 换成空格(可能是一个标签里塞了两个词,如「生图、AI」)。
 */
export const normalizeTag = (tag: string): string => {
  const withoutHash = tag.replace(/^#/, "").trim();
  //: 顿号 / 逗号是「一个格子里塞了两个标签」最常见的写法:换成空格,后面按空格拆开。
  const splitSafe = withoutHash.replace(/[、,，]/g, " ");
  //: 话题字符集:中英文、数字、下划线。其它(书名号、引号、emoji、减号…)全部丢掉。
  return splitSafe.replace(/[^\w\u4e00-\u9fff ]/g, "").trim();
};

export const escapeHtml = (value: string): string =>
  value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export const stringOption = (task: PublishTask, key: string): string | null => {
  const value = task.platformOptions[key];
  return typeof value === "string" && value.trim() ? value.trim() : null;
};

/**
 * 平台自己的发布选项(可见性、允许评论…),取值范围由后端 PLATFORM_OPTIONS 定义并在建任务时校验,
 * 所以这里拿到的一定是合法值。**兜底值必须取最保守的那档** —— 万一真拿不到(老任务、字段缺失),
 * 宁可发成私享让用户去改,也不能默认公开:误发公开是收不回的。
 */
export const enumOption = <T extends string>(task: PublishTask, key: string, fallback: T, allowed: readonly T[]): T => {
  const value = task.platformOptions[key];
  return typeof value === "string" && (allowed as readonly string[]).includes(value) ? (value as T) : fallback;
};

export const boolOption = (task: PublishTask, key: string, fallback: boolean): boolean => {
  const value = task.platformOptions[key];
  return typeof value === "boolean" ? value : fallback;
};
