import type { PublishTask } from "../publishTypes";
import { existsSync } from "node:fs";

import type { PageDriver } from "../../driver/pageDriver";
import type { PublishAdapter } from "./shared";
import { ACTION_TIMEOUT, clickTextPreferTrusted, plogPageState, publishError, typeTextOrPaste, wait } from "./shared";
import { SELECTORS } from "../selectors";
import { plog } from "../../log";
import { contractFor } from "../platformContracts";
import { awaitResult, editorText, squash } from "../verify";
import { ensureWechatHtml } from "../wechatHtml";

function htmlText(html: string): string {
  return html
    .replace(/<(script|style)[\s\S]*?<\/\1>/gi, "")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'");
}


function countInlineImages(html: string): Map<string, number> {
  const counts = new Map<string, number>();
  for (const match of html.matchAll(/MOSAEL_WX_IMAGE_([A-Za-z0-9_-]+)/g)) {
    const id = match[1] ?? "";
    if (id) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  return counts;
}

/**
 * 微信公众号后台(浏览器池)。当前只接图文草稿:
 *
 * - 文档编辑器已经负责写作;这里接收排版后的**内联样式 HTML**、标题，写入后台图文编辑器并点「保存为草稿」。
 * - 不直接点「发表」/群发 —— 发表前还有创作声明与管理员扫码，必须交给人在公众号后台确认。
 * - 登录态判据来自 mp.weixin.qq.com 后台地址里的数字 `token`、登录页扫码框文案和会话 cookie。
 */
export class WechatOfficialAdapter implements PublishAdapter {
  static readonly KINDS = ["article"] as const;
  readonly supports = WechatOfficialAdapter.KINDS;
  private readonly s = SELECTORS.wechatOfficial;
  private readonly c = contractFor("wechat-official");

  constructor(
    private readonly driver: PageDriver,
    private readonly task: PublishTask,
  ) {}

  private sessionToken(): string | null {
    try {
      const url = new URL(this.driver.url());
      if (url.hostname.toLowerCase() !== "mp.weixin.qq.com") return null;
      const token = url.searchParams.get("token") ?? "";
      return /^\d{5,15}$/.test(token) ? token : null;
    } catch {
      return null;
    }
  }

  async openCreatorPage(): Promise<void> {
    const action = typeof this.task.platformOptions.action === "string" ? this.task.platformOptions.action : "draft";
    if (action !== "draft") {
      throw publishError("wechat-official", "publishErr_actionUnsupported", { action });
    }
    if (this.task.contentKind !== "article") {
      // 账号复检/登录探测会用 dummy task 调到这里，只回到后台首页让 checkLogin 判断。
      await this.driver.goto(this.s.homeUrl);
      await wait(300);
      return;
    }
    await this.driver.goto(this.s.homeUrl);
    await wait(800);
    const token = this.sessionToken();
    if (!token) return; // 没登录:让随后的 checkLogin 回报 login_required
    await this.driver.goto(`${this.s.articleUrlBase}${token}`);
    const ready = await this.driver.cssVisible(this.s.titleEditor, 20_000).catch(() => false);
    if (!ready) {
      await plogPageState("Wechat official article editor missing:", this.driver);
      throw publishError("wechat-official", "publishErr_editorMissing");
    }
  }

  async checkLogin(): Promise<boolean> {
    const url = this.driver.url();
    if (!this.s.isPlatformUrl(url) || this.s.isLoginUrl(url)) return false;
    if (await this.driver.cssVisible(this.s.loginQr, 2_500)) return false;
    for (const text of this.s.loggedOutTexts) {
      if (await this.driver.hasTextDeep(text)) return false;
    }
    const settled = this.driver.url();
    if (!this.s.isPlatformUrl(settled) || this.s.isLoginUrl(settled)) return false;

    let positive = this.s.hasSessionToken(settled);
    if (!positive) {
      if (!this.s.isBackendUrl(settled)) return false;
      if (await this.driver.cssVisible(this.s.accountMarker, 1_500)) positive = true;
      if (!positive) {
        const hasSid = await this.driver.hasCookie(this.s.cookieUrl, ["slave_sid"]);
        const hasBiz = await this.driver.hasCookie(this.s.cookieUrl, ["data_bizuin", "bizuin"]);
        positive = hasSid && hasBiz;
      }
    }
    if (!positive) return false;
    const finalUrl = this.driver.url();
    return this.s.isPlatformUrl(finalUrl) && !this.s.isLoginUrl(finalUrl);
  }

  async uploadCover(paths: string[]): Promise<void> {
    const cover = paths[0];
    if (!cover) return;
    try {
      await this.driver.pointerClickCss(this.s.coverButtonCss);
      await wait(600);
      //: 当前公众号编辑器:点封面区后出现「从图片库选择 / 从正文选择 / 微信扫码上传」,
      //: 点图片库后对话框里出现隐藏图片文件框,注入封面文件。
      if (await this.driver.cssVisible(this.s.coverMenuButtonCss, 1_200).catch(() => false)) {
        await this.driver.pointerClickCss(this.s.coverMenuButtonCss);
        await wait(900);
      }
      const attached = await this.driver
        .fileInputAttached('input[type="file"][accept*="image"]', 3_000)
        .catch(() => false);
      if (!attached) throw new Error("cover upload input was not found");
      await this.driver.setFiles('input[type="file"][accept*="image"]', cover, { last: true });
      const deadline = Date.now() + 25_000;
      while (Date.now() < deadline) {
        await wait(900);
        let clicked = false;
        for (const text of [...this.s.coverNextTexts, ...this.s.coverConfirmTexts]) {
          try {
            await this.driver
              .evaluate(
                `(() => {
                  const wanted = ${JSON.stringify(text)};
                  const els = [...document.querySelectorAll("button, [role=button], a, .weui-desktop-btn")];
                  const hit = els.filter((e) => (e.textContent || "").trim() === wanted && e.getClientRects().length);
                  for (const entry of hit) entry.scrollIntoView({ block: "center", inline: "nearest" });
                })()`,
                3_000,
              )
              .catch(() => undefined);
            await wait(200);
            await clickTextPreferTrusted(this.driver, text, { exact: true });
            clicked = true;
            break;
          } catch {
            /* 该步骤的按钮还没出现/不需要 */
          }
        }
        const dialogOpen = await this.driver
          .evaluate<boolean>(
            `(() => [...document.querySelectorAll(".weui-desktop-dialog, .weui-desktop-dialog__wrp, [role=dialog], .jcrop-holder, .jcrop-tracker")]
              .some((e) => {
                const r = e.getBoundingClientRect();
                const style = getComputedStyle(e);
                return r.width > 0 && r.height > 0 && style.display !== "none" && style.visibility !== "hidden";
              }))()`,
          )
          .catch(() => false);
        if (!dialogOpen) break;
        if (!clicked) await wait(500);
      }
      const hasCover = await this.driver
        .evaluate<boolean>(
          `(() => {
            const area = document.querySelector("#js_cover_area");
            if (!area) return false;
            const text = (area.innerText || "").trim();
            return Boolean(area.querySelector("img, [style*='background-image']")) || !text.includes(${JSON.stringify(this.s.coverTriggerText)});
          })()`,
        )
        .catch(() => false);
      if (!hasCover) throw new Error("cover upload finished but the editor still shows no cover");
    } catch (error) {
      await plogPageState(`Wechat official cover upload failed: ${cover}`, this.driver);
      throw publishError("wechat-official", "publishErr_coverUploadFailed", {
        reason: error instanceof Error ? error.message : String(error),
      });
    }
  }

  knownPostId(): string | null {
    const match = /[?&]appmsgid=(\d{5,24})/.exec(this.driver.url());
    return match?.[1] ?? null;
  }

  async uploadVideo(_videoPath: string): Promise<void> {
    throw publishError("wechat-official", "publishErr_kindNotImplemented", { kind: "video" });
  }

  async fillTitle(title: string): Promise<void> {
    const value = title.trim();
    if (!value) throw publishError("wechat-official", "publishErr_titleRejected");
    if (!(await this.driver.cssVisible(this.s.titleEditor, ACTION_TIMEOUT))) {
      await plogPageState("Wechat official title editor missing:", this.driver);
      throw publishError("wechat-official", "publishErr_editorMissing");
    }
    await typeTextOrPaste(this.driver, "wechat-official title", this.s.titleEditor, value, async () => {
      await this.driver.focusAndClearField(this.s.titleEditor);
      await this.driver.insertText(this.s.titleEditor, value);
    });
    await wait(500);
    const shown = squash(await editorText(this.driver, this.s.titleEditor));
    if (!shown.includes(squash(value))) {
      await plogPageState("Wechat official title mismatch:", this.driver);
      throw publishError("wechat-official", "publishErr_titleRejected");
    }
    await this.fillOptionalMeta();
  }

  private async fillOptionalMeta(): Promise<void> {
    const fields: Array<[string, string, string]> = [
      ["author", this.s.authorInput, "wechat-official author"],
      ["digest", this.s.digestInput, "wechat-official digest"],
    ];
    for (const [key, selector, label] of fields) {
      const value = String(this.task.platformOptions[key] ?? "").trim();
      if (!value) continue;
      if (!(await this.driver.cssVisible(selector, 3_000).catch(() => false))) {
        await plogPageState(`Wechat official ${key} input missing:`, this.driver);
        throw publishError("wechat-official", "publishErr_editorMissing");
      }
      await typeTextOrPaste(this.driver, label, selector, value, async () => {
        await this.driver.focusAndClearField(selector);
        await this.driver.insertText(selector, value);
      });
      await wait(300);
      const current = await this.driver.evaluate<string>(
        `(() => { const el = document.querySelector(${JSON.stringify(selector)}); return el && "value" in el ? String(el.value ?? "") : String(el?.textContent ?? ""); })()`,
      );
      if (!squash(current).includes(squash(value))) {
        await plogPageState(`Wechat official ${key} mismatch:`, this.driver);
        throw publishError("wechat-official", "publishErr_metaRejected", { field: key });
      }
    }
  }

  async fillBody(body: string): Promise<void> {
    //: 正文是排版后的富文本 HTML(来自文档编辑器/工作流),真人做法就是整段粘贴;逐字敲 HTML 反而失真。
    const theme = typeof this.task.platformOptions.theme === "string" ? this.task.platformOptions.theme : "";
    const html = ensureWechatHtml(body.trim(), theme);
    if (!html) throw publishError("wechat-official", "publishErr_descriptionRejected");
    if (!(await this.driver.cssVisible(this.s.bodyEditor, ACTION_TIMEOUT))) {
      await plogPageState("Wechat official body editor missing:", this.driver);
      throw publishError("wechat-official", "publishErr_editorMissing");
    }
    const payload = JSON.stringify(html);
    let inserted = await this.driver
      .evaluate<boolean>(
        `(async () => {
          const api = window.__MP_Editor_JSAPI__;
          if (!api || !api.invoke) return false;
          const call = (apiName, apiParam) => new Promise((resolve) => {
            try {
              api.invoke({
                apiName,
                apiParam: apiParam ?? {},
                sucCb: (result) => resolve(result === undefined ? true : result),
                errCb: () => resolve(null),
              });
            } catch {
              resolve(null);
            }
          });
          const ready = await call("mp_editor_get_isready", {});
          if (!ready || ready.isReady === false) return false;
          const done = await call("mp_editor_set_content", { content: ${payload} });
          return done !== null && done !== false;
        })()`,
        15_000,
      )
      .catch(() => false);
    if (!inserted) {
      inserted = await this.driver
        .evaluate<boolean>(
          `(() => {
            const el = document.querySelector(${JSON.stringify(this.s.bodyEditor)});
            if (!el) return false;
            el.focus();
            document.execCommand('selectAll', false, null);
            const ok = document.execCommand('insertHTML', false, ${payload});
            el.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText' }));
            return ok;
          })()`,
          15_000,
        )
        .catch(() => false);
    }
    if (!inserted) {
      await plogPageState("Wechat official body insert failed:", this.driver);
      throw publishError("wechat-official", "publishErr_descriptionRejected");
    }
    for (const [id, count] of countInlineImages(html)) {
      for (let index = 0; index < count; index += 1) {
        await this.replaceInlineImage(id);
      }
    }
    await wait(800);
    const expected = squash(htmlText(html).replace(/MOSAEL_WX_IMAGE_[A-Za-z0-9_-]+/g, " "));
    const shown = squash(await editorText(this.driver, this.s.bodyEditor));
    const probe = expected.slice(0, 24);
    if (probe && !shown.includes(probe)) {
      await plogPageState("Wechat official body mismatch:", this.driver);
      throw publishError("wechat-official", "publishErr_descriptionRejected");
    }
  }

  private async bodyImageCount(): Promise<number> {
    return this.driver
      .evaluate<number>(
        `(() => {
          const root = document.querySelector(${JSON.stringify(this.s.bodyEditor)});
          return root ? root.querySelectorAll("img").length : 0;
        })()`,
        5_000,
      )
      .catch(() => 0);
  }

  private async replaceInlineImage(id: string): Promise<void> {
    const marker = `MOSAEL_WX_IMAGE_${id}`;
    const path = this.task.inlineMedia?.[id] ?? "";
    if (!path || !existsSync(path)) {
      throw publishError("wechat-official", "publishErr_imageUploadFailed", { image: id, reason: "missing local image" });
    }
    const selected = await this.driver
      .evaluate<boolean>(
        `(() => {
          const root = document.querySelector(${JSON.stringify(this.s.bodyEditor)});
          if (!root) return false;
          const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
          let node;
          while ((node = walker.nextNode())) {
            const offset = (node.textContent || "").indexOf(${JSON.stringify(marker)});
            if (offset < 0) continue;
            const range = document.createRange();
            range.setStart(node, offset);
            range.setEnd(node, offset + ${marker.length});
            const selection = window.getSelection();
            selection?.removeAllRanges();
            selection?.addRange(range);
            root.focus();
            return true;
          }
          return false;
        })()`,
        8_000,
      )
      .catch(() => false);
    if (!selected) {
      throw publishError("wechat-official", "publishErr_imageUploadFailed", { image: id, reason: "marker not found" });
    }
    await this.driver.pressKey("Backspace");
    const before = await this.bodyImageCount();
    const attached = await this.driver.fileInputAttached(this.s.inlineImageInput, ACTION_TIMEOUT).catch(() => false);
    if (!attached) {
      throw publishError("wechat-official", "publishErr_imageUploadFailed", { image: id, reason: "file input missing" });
    }
    await this.driver.setFiles(this.s.inlineImageInput, path, { last: true });
    const deadline = Date.now() + 30_000;
    while (Date.now() < deadline) {
      await wait(700);
      const count = await this.bodyImageCount();
      const markerStill = await this.driver.hasTextDeep(marker).catch(() => false);
      if (count > before && !markerStill) return;
    }
    await plogPageState(`Wechat official inline image upload timeout: ${id}`, this.driver);
    throw publishError("wechat-official", "publishErr_imageUploadFailed", { image: id, reason: "upload timeout" });
  }

  async fillTags(_tags: string[]): Promise<void> {
    // 公众号图文没有标签栏;标签由文档自身内容决定。
  }

  async submit(): Promise<void> {
    for (const text of this.s.saveDraftTexts) {
      try {
        await clickTextPreferTrusted(this.driver, text, { exact: true });
        plog("wechat-official submit: clicked", text);
        await wait(600);
        return;
      } catch {
        /* 换下一种按钮文案 */
      }
    }
    await plogPageState("Wechat official save-draft button missing:", this.driver);
    throw publishError("wechat-official", "publishErr_submitDisabled");
  }

  async waitResult(): Promise<void> {
    const outcome = await awaitResult(this.driver, this.c.done, { timeout: 30_000, poll: 500 });
    if (outcome.status !== "success") {
      await plogPageState("Wechat official draft save failed:", this.driver);
      throw publishError("wechat-official", "publishErr_draftSaveFailed", { reason: outcome.reason ?? outcome.status });
    }
  }
}
