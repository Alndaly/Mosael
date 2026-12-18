import { describe, expect, it, vi } from "vitest";

vi.mock("electron", () => ({ app: { getPath: () => "/tmp" }, clipboard: { write() {} } }));

const { WechatOfficialAdapter } = await import("./adapters/wechatOfficial");
const { SELECTORS } = await import("./selectors");

function makeDriver() {
  const page = {
    url: "https://mp.weixin.qq.com/",
    title: "标题",
    body: "正文段落",
    texts: new Set<string>(),
    clicked: [] as string[],
    elements: new Set<string>([SELECTORS.wechatOfficial.titleEditor, SELECTORS.wechatOfficial.bodyEditor]),
    jsapi: true,
  };
  const driver = {
    url: () => page.url,
    async goto(url: string) {
      page.url = url;
      if (url === SELECTORS.wechatOfficial.homeUrl) {
        page.url = "https://mp.weixin.qq.com/cgi-bin/home?t=home/index&lang=zh_CN&token=123456789";
      }
    },
    async cssVisible(selector: string) {
      return page.elements.has(selector);
    },
    async hasTextDeep(text: string) {
      return [...page.texts].some((one) => one.includes(text));
    },
    async hasCookie() {
      return false;
    },
    async focusAndClearField(selector: string) {
      if (selector === SELECTORS.wechatOfficial.titleEditor) page.title = "";
      else page.body = "";
      return true;
    },
    async insertText(selector: string, text: string) {
      if (selector === SELECTORS.wechatOfficial.titleEditor) page.title = text;
      else page.body += text;
    },
    async pointerClickByText(text: string) {
      page.clicked.push(text);
      if (text === "保存为草稿") page.texts.add("保存成功");
    },
    async clickByText(text: string) {
      page.clicked.push(text);
      if (text === "保存为草稿") page.texts.add("保存成功");
    },
    async evaluate(expression: string) {
      if (expression.includes("mp_editor_set_content")) {
        if (!page.jsapi) return false;
        page.body = "正文段落";
        return true;
      }
      if (expression.includes("insertHTML")) {
        page.body = "正文段落";
        return true;
      }
      if (expression.includes("innerText") && expression.includes("shadowRoot")) {
        return [...page.texts].join("\n");
      }
      if (expression.includes("querySelectorAll")) {
        if (expression.includes("ueditor_0")) return page.body;
        if (expression.includes("title-editor")) return page.title;
        return "";
      }
      return false;
    },
  };
  return { page, driver: driver as never };
}

const task = {
  contentKind: "article",
  title: "标题",
  body: "<p>正文段落</p>",
  tags: [],
  platformOptions: {},
} as never;

describe("WechatOfficialAdapter 图文草稿", () => {
  it("从后台首页取 token 进入图文编辑器,填标题正文并点保存草稿", async () => {
    const { page, driver } = makeDriver();
    const adapter = new WechatOfficialAdapter(driver, task);
    await adapter.openCreatorPage();
    expect(page.url).toContain("/cgi-bin/appmsg");
    expect(page.url).toContain("token=123456789");
    expect(await adapter.checkLogin()).toBe(true);
    await adapter.fillTitle("标题");
    expect(page.title).toBe("标题");
    await adapter.fillBody("<p>正文段落</p>");
    await adapter.fillTags([]);
    await adapter.submit();
    expect(page.clicked).toContain("保存为草稿");
    await expect(adapter.waitResult()).resolves.toBeUndefined();
  });

  it("JSAPI 不可用时退回 insertHTML,仍校验正文进编辑器", async () => {
    const { page, driver } = makeDriver();
    page.jsapi = false;
    const adapter = new WechatOfficialAdapter(driver, task);
    await adapter.fillBody("<p>正文段落</p>");
    expect(page.body).toBe("正文段落");
  });

  it("未登录时 openCreatorPage 不硬跳编辑器,交给 checkLogin 报 login_required", async () => {
    const { page, driver } = makeDriver();
    driver.goto = async (url: string) => { page.url = url; };
    const adapter = new WechatOfficialAdapter(driver, task);
    await adapter.openCreatorPage();
    expect(page.url).toBe("https://mp.weixin.qq.com/");
    expect(await adapter.checkLogin()).toBe(false);
  });

  it("保存成功后地址写入 appmsgid 时,即使没有成功文案也算保存成功", async () => {
    const { page, driver } = makeDriver();
    const savedUrl =
      "https://mp.weixin.qq.com/cgi-bin/appmsg?t=media/appmsg_edit&action=edit&reprint_confirm=0&type=77&appmsgid=100000319&token=123456789";
    driver.pointerClickByText = async (text: string) => {
      page.clicked.push(text);
      page.url = savedUrl;
    };
    driver.clickByText = driver.pointerClickByText;
    const adapter = new WechatOfficialAdapter(driver, task);
    await adapter.submit();
    await expect(adapter.waitResult()).resolves.toBeUndefined();
    expect(page.url).toBe(savedUrl);
  });

  it("账号复检用 dummy video 调 openCreatorPage 时只回首页,不报不支持视频", async () => {
    const { page, driver } = makeDriver();
    const adapter = new WechatOfficialAdapter(driver, { ...(task as object), contentKind: "video" } as never);
    await expect(adapter.openCreatorPage()).resolves.toBeUndefined();
    expect(page.url).toContain("/cgi-bin/home");
  });
});
