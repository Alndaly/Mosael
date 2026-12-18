/**
 * 「这个账号登上了吗」——发布器判定登录态的那条规则。
 *
 * 被测的是 electron/browser/publish/adapters.ts。
 *
 * ## 为什么值得单独测
 *
 * 登录轮询(publishWorker.openLogin)每 5 秒问一次 `checkLogin()`,而它**不能导航**——用户正在
 * 那个页面上敲密码。也就是说:判定必须在「用户此刻恰好停在哪一页」都成立。
 *
 * 线上翻车过一次:YouTube 走完 Google 登录会跳到 `www.youtube.com`(看视频那个站,不是 Studio),
 * 那里既没有文件输入也没有任何 Studio 字样,于是**明明登上了,账号池一直显示「登录已失效」**。
 * 修法是加一条与页面无关的判据(分区里的会话 cookie),这几条用例把它钉住。
 *
 * 另一半同样重要:cookie 只能做**正向**信号。会话过期时平台会把人重定向回登录页,那一条必须
 * 先命中——否则残留 cookie 会把已经失效的会话说成有效,任务照发不误,然后在上传那一步才炸。
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

// log.ts 会 `import { app } from "electron"` 落盘日志;这里只测判定逻辑,给个最小替身。
vi.mock("electron", () => ({ app: { getPath: () => "/tmp" } }));

import type { PageDriver } from "./pageDriver";

// 动态 import:vi.mock("electron") 必须在模块求值前生效。
const { TiktokAdapter, WeixinChannelsAdapter, WechatOfficialAdapter, YoutubeAdapter, XAdapter } = await import("../publish/adapters");

interface FakePage {
  url: string;
  /** 分区里存着的 cookie 名(模拟 Electron session,与当前页面无关)。 */
  cookies?: string[];
  /** 页面上能找到的文案(创作页标志 / 登录页标志)。 */
  texts?: string[];
  /** 页面上有没有文件输入(创作页的上传入口)。 */
  fileInput?: boolean;
  /** 匹配得上、**看得见**的 CSS(TikTok 用 data-e2e 标记判登录页)。 */
  css?: string[];
  /** 挂在 DOM 里但藏着的 CSS —— 登录后信息流上残留的登录弹窗就是这样。 */
  hiddenCss?: string[];
  /** 读 url() 时页面已经换成的下一个地址(模拟判定途中被服务端踢回登录页)。 */
  nextUrl?: string;
}

/** 只实现 checkLogin 会用到的那几个原语;其余一律不该被调用。 */
function fakeDriver(page: FakePage) {
  const calls: string[] = [];
  const driver = {
    url: () => {
      const now = page.url;
      if (page.nextUrl && calls.includes("hasTextDeep")) page.url = page.nextUrl;
      return now;
    },
    hasCookie: async (_url: string, names: readonly string[]) => {
      calls.push("hasCookie");
      return (page.cookies ?? []).some((name) => names.includes(name));
    },
    fileInputAttached: async () => {
      calls.push("fileInputAttached");
      return page.fileInput === true;
    },
    cssAttached: async (selector: string) => [...(page.css ?? []), ...(page.hiddenCss ?? [])].includes(selector),
    cssVisible: async (selector: string) => (page.css ?? []).includes(selector),
    hasTextDeep: async (text: string) => {
      calls.push("hasTextDeep");
      return (page.texts ?? []).includes(text);
    },
  };
  return { driver: driver as unknown as PageDriver, calls };
}

const task = { platformOptions: {} } as never;

describe("YouTube 登录态判定", () => {
  beforeEach(() => vi.clearAllMocks());

  it("**登完停在 www.youtube.com 也要认得出来** —— 那里没有任何 Studio 标志", async () => {
    // 线上真实现场:用户已登录、内嵌浏览器停在 youtube.com,账号池却报「登录已失效」。
    const { driver } = fakeDriver({ url: "https://www.youtube.com/", cookies: ["SAPISID"] });
    expect(await new YoutubeAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("在 Studio 上传页上,按页面判据认(不依赖 cookie)", async () => {
    const { driver } = fakeDriver({ url: "https://www.youtube.com/upload", fileInput: true });
    expect(await new YoutubeAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("**被重定向到 Google 登录页 = 未登录,残留 cookie 不能翻案**", async () => {
    // 会话过期正是这个形状:cookie 还躺在分区里,但服务端已经不认了。
    const { driver } = fakeDriver({
      url: "https://accounts.google.com/ServiceLogin?service=youtube",
      cookies: ["SAPISID", "__Secure-3PAPISID"],
    });
    expect(await new YoutubeAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("既没有会话 cookie 也没有创作页标志 —— 判未登录,不许兜底成已登录", async () => {
    const { driver } = fakeDriver({ url: "https://www.youtube.com/" });
    expect(await new YoutubeAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("cookie 命中就不必再等 8 秒的文件输入探测", async () => {
    // 轮询每 5 秒一轮,而 fileInputAttached 要等满 8 秒;顺序错了会让每一轮都白等。
    const { driver, calls } = fakeDriver({ url: "https://www.youtube.com/", cookies: ["SAPISID"] });
    await new YoutubeAdapter(driver, task).checkLogin();
    expect(calls).toEqual(["hasCookie"]);
  });
});

describe("第三方授权页上,cookie 不算数", () => {
  // 这条是被一次真实故障换来的:TikTok 的「用 Google 继续」把人带到 accounts.google.com,
  // 而分区里可能还躺着一枚过期的 sessionid。判成已登录不只是显示错 —— 登录成功会自动收起
  // 内嵌浏览器,于是人还在输密码,窗口就没了。
  it("停在 accounts.google.com 时,TikTok 的残留 cookie 不能判成已登录", async () => {
    const { driver } = fakeDriver({
      url: "https://accounts.google.com/o/oauth2/v2/auth?client_id=tiktok",
      cookies: ["sessionid"],
    });
    expect(await new TiktokAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("停在 about:blank 时同样不算数", async () => {
    const { driver } = fakeDriver({ url: "about:blank", cookies: ["SAPISID"] });
    expect(await new YoutubeAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("子域算平台自己的站(studio.youtube.com)", async () => {
    const { driver } = fakeDriver({ url: "https://studio.youtube.com/", cookies: ["SAPISID"] });
    expect(await new YoutubeAdapter(driver, task).checkLogin()).toBe(true);
  });
});

describe("TikTok 登录态判定", () => {
  it("登完停在 www.tiktok.com 信息流也要认得出来", async () => {
    const { driver } = fakeDriver({ url: "https://www.tiktok.com/foryou", cookies: ["sessionid"] });
    expect(await new TiktokAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("**在登录页就是未登录**,残留 cookie 不能翻案", async () => {
    const { driver } = fakeDriver({ url: "https://www.tiktok.com/login", cookies: ["sessionid"] });
    expect(await new TiktokAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("页面上挂着登录页的 data-e2e 标记时,同样判未登录", async () => {
    const { driver } = fakeDriver({
      url: "https://www.tiktok.com/tiktokstudio/upload",
      cookies: ["sessionid"],
      css: ['[data-e2e="login-title"], [data-e2e="channel-item"]'],
    });
    expect(await new TiktokAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("没 cookie 没标志 —— 判未登录", async () => {
    const { driver } = fakeDriver({ url: "https://www.tiktok.com/foryou" });
    expect(await new TiktokAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("**信息流上藏着的登录弹窗不算** —— 登完停在 /foryou,内嵌浏览器要能自己收起", async () => {
    const { driver } = fakeDriver({
      url: "https://www.tiktok.com/foryou?lang=en",
      cookies: ["sessionid"],
      hiddenCss: ['[data-e2e="login-title"], [data-e2e="channel-item"]'],
    });
    expect(await new TiktokAdapter(driver, task).checkLogin()).toBe(true);
  });
});

describe("视频号登录态判定", () => {
  const platform = "https://channels.weixin.qq.com/platform/post/create";

  it("**「微信快捷登录」卡片不是已登录** —— 还没点确认,助手里没有会话", async () => {
    // 线上现场:URL 已经是 post/create(被踢回登录页的那一瞬),页面还是登录页,底部介绍卡片
    // 叫「内容管理」。两条都成立,账号被写成了已登录。
    const { driver } = fakeDriver({
      url: platform,
      texts: ["登录视频号助手", "微信快捷登录", "使用其他头像、昵称或账号", "内容管理", "通知中心"],
    });
    expect(await new WeixinChannelsAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("不在 /platform/ 下,创作页文案不算数", async () => {
    const { driver } = fakeDriver({ url: "https://channels.weixin.qq.com/", texts: ["通知中心"] });
    expect(await new WeixinChannelsAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("判定途中被踢回登录页 —— 刚才看到的不是创作页", async () => {
    const { driver } = fakeDriver({
      url: platform,
      texts: ["通知中心"],
      nextUrl: "https://channels.weixin.qq.com/login.html",
    });
    expect(await new WeixinChannelsAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("真在助手后台里:认得出来", async () => {
    const { driver } = fakeDriver({ url: platform, texts: ["通知中心", "数据中心"] });
    expect(await new WeixinChannelsAdapter(driver, task).checkLogin()).toBe(true);
  });
});

describe("微信公众号登录态判定", () => {
  const backend = "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token=123456789";
  const loginQr =
    ".login__type__container__scan__qrcode, img.login__type__container__scan__qrcode, .login__type__container__scan";
  const accountMarker =
    ".weui-desktop-account__nickname, .account_nickname, #account_nickname, .weui-desktop-dropdown__button .weui-desktop-account__nickname";

  it("登录成功落在带数字 token 的后台地址:认已登录,哪怕停在任意后台页", async () => {
    const { driver } = fakeDriver({ url: backend });
    expect(await new WechatOfficialAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("编辑页等其它后台页带 token 也算已登录", async () => {
    const { driver } = fakeDriver({
      url: "https://mp.weixin.qq.com/cgi-bin/appmsg?t=media/appmsg_edit_v2&action=edit&isNew=1&type=77&token=123456789&lang=zh_CN",
    });
    expect(await new WechatOfficialAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("登录页 / 扫码页 / 根路径一律未登录 —— 残留 cookie 不能翻案", async () => {
    for (const url of [
      "https://mp.weixin.qq.com/",
      "https://mp.weixin.qq.com/cgi-bin/loginpage?t=wxm2-login&lang=zh_CN",
      "https://mp.weixin.qq.com/cgi-bin/scanloginqrcode?action=start&lang=zh_CN",
    ]) {
      const { driver } = fakeDriver({ url, cookies: ["slave_sid", "data_bizuin"] });
      expect(await new WechatOfficialAdapter(driver, task).checkLogin(), url).toBe(false);
    }
  });

  it("URL 还是后台地址但页面已经显示二维码 / 「登录超时」:判未登录", async () => {
    const { driver: qr } = fakeDriver({ url: backend, css: [loginQr] });
    expect(await new WechatOfficialAdapter(qr, task).checkLogin()).toBe(false);

    const { driver: expired } = fakeDriver({ url: backend, texts: ["登录超时", "请重新登录"] });
    expect(await new WechatOfficialAdapter(expired, task).checkLogin()).toBe(false);
  });

  it("判定途中被踢回扫码页 —— 刚才看到的后台地址不算数", async () => {
    const { driver } = fakeDriver({ url: backend, nextUrl: "https://mp.weixin.qq.com/" });
    expect(await new WechatOfficialAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("后台页没有 token 时,账号昵称可以作正向判据", async () => {
    const { driver } = fakeDriver({ url: "https://mp.weixin.qq.com/cgi-bin/home?lang=zh_CN", css: [accountMarker] });
    expect(await new WechatOfficialAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("后台页没有 token 也没有昵称时,要 slave_sid + bizuin 两个会话 cookie 都在", async () => {
    const { driver: both } = fakeDriver({
      url: "https://mp.weixin.qq.com/cgi-bin/home?lang=zh_CN",
      cookies: ["slave_sid", "data_bizuin"],
    });
    expect(await new WechatOfficialAdapter(both, task).checkLogin()).toBe(true);

    const { driver: one } = fakeDriver({
      url: "https://mp.weixin.qq.com/cgi-bin/home?lang=zh_CN",
      cookies: ["slave_sid"],
    });
    expect(await new WechatOfficialAdapter(one, task).checkLogin()).toBe(false);
  });

  it("不在 mp.weixin.qq.com 或 about:blank:不算已登录", async () => {
    for (const url of ["about:blank", "https://channels.weixin.qq.com/platform/post/create", "https://example.com/"]) {
      const { driver } = fakeDriver({ url, cookies: ["slave_sid", "data_bizuin"] });
      expect(await new WechatOfficialAdapter(driver, task).checkLogin(), url).toBe(false);
    }
  });
});

describe("X 登录态判定", () => {
  beforeEach(() => vi.clearAllMocks());

  it("auth_token cookie 在,就算停在信息流也认得出来", async () => {
    // x.com 登完常把人留在首页/信息流,不在 /compose/post(同 YouTube 走完停在 www 那一课)。
    const { driver } = fakeDriver({ url: "https://x.com/home", cookies: ["auth_token"] });
    expect(await new XAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("没有 cookie、撰写框也渲染不出来:看页面文案", async () => {
    const { driver } = fakeDriver({ url: "https://x.com/home", texts: ["推荐", "有什么新鲜事?"] });
    expect(await new XAdapter(driver, task).checkLogin()).toBe(true);
  });

  it("左边栏挂着登录入口 = 未登录", async () => {
    const { driver } = fakeDriver({
      url: "https://x.com/home",
      // fakeDriver 按整串选择器匹配(不做 querySelector),逗号列表要整串给
      css: ['[data-testid="loginButton"], a[href="/i/flow/login"]'],
      cookies: ["auth_token"], // 过期 cookie 还在分区里 —— 页面判据先命中,不被它盖过去
    });
    expect(await new XAdapter(driver, task).checkLogin()).toBe(false);
  });

  it("人被送到了 /i/flow/login:直接判未登录", async () => {
    const { driver } = fakeDriver({ url: "https://x.com/i/flow/login" });
    expect(await new XAdapter(driver, task).checkLogin()).toBe(false);
  });
});
