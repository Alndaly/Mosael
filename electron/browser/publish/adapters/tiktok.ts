import type { PublishTask } from "../publishTypes";
import type { PageDriver } from "../../driver/pageDriver";
import type { PublishAdapter } from "./shared";
import { ACTION_TIMEOUT, RESULT_TIMEOUT, UPLOAD_TIMEOUT, clickTextPreferTrusted, enumOption, hasStoredSession, plogPageState, publishError, typeAppendOrPaste, typeTextOrPaste, wait } from "./shared";
import { SELECTORS } from "../selectors";
import { AutomationBlockedError } from "../../errors";
import { t } from "../../../i18n.cjs";
import { platformName } from "../platforms";
import { plog } from "../../log";
import { contractFor, fieldsFor } from "../platformContracts";
import { awaitResult } from "../verify";

export class TiktokAdapter implements PublishAdapter {

  /** 这一档的入口地址:契约里写的那一条(平台改了投稿地址只需要改契约)。 */
  private entryUrl(): string {
    const url = this.c.entry[this.task.contentKind]?.url ?? this.c.entry.video?.url;
    if (!url) throw publishError("tiktok", "publishErr_kindNotImplemented", { kind: this.task.contentKind });
    return url;
  }
  /** 已接的形状(ADR 0076)。 */
  /** 已接的形状:声明在**类**上 —— 契约测试与执行器要按平台读它(实例字段读不到)。 */
  static readonly KINDS = ["video", "image-text"] as const;
  readonly supports = TiktokAdapter.KINDS;
  private readonly s = SELECTORS.tiktok;
  /** 页面契约:入口 / 提交 / 成功信号都从这儿来。 */
  private readonly c = contractFor("tiktok");
  private get f() {
    return fieldsFor(this.c, this.task.contentKind);
  }

  // 文案走 fillTitle/fillTags 的入参,但**发布选项要从 task 上取**(可见性),所以两个都留。
  constructor(
    private readonly driver: PageDriver,
    private readonly task: PublishTask,
  ) {}

  async openCreatorPage(): Promise<void> {
    //: 图文走**直连的 ?tab=photo**(2026-10-24 真机核对):TikTok Studio 的投稿页有「视频 / 照片」
    //: 两个 tab,照片档的地址就是 `?tab=photo`,比进去再点 tab 确定。
    await this.driver.goto(this.entryUrl());
    // 同 B 站:持久视图复用同一个 WebContents,上一次发完可能停在结果态,goto 同一 URL 常被
    // SPA abort。没探到文件输入就先断开再回来。
    if (!(await this.driver.fileInputAttached(this.s.fileInput, 6_000))) {
      await this.driver.goto("about:blank");
      await this.driver.goto(this.entryUrl());
    }
  }

  async checkLogin(): Promise<boolean> {
    if (this.s.thirdPartyGoogleBlocked.test(this.driver.url())) {
      //: Google 不给嵌入式 webview 做第三方 OAuth(与 YouTube 同一个策略)。这不是我们能绕的,
      //: 但必须说清楚:"改用手机号 / 邮箱登录"是**能走通**的那条路。
      throw new AutomationBlockedError(
        "manual_required",
        t("publishErr_thirdPartyGoogleBlocked", { platform: platformName("tiktok") }),
      );
    }
    if (this.s.isLoginUrl(this.driver.url())) {
      return false;
    }
    // 结构优先:登录页的 data-e2e 标记比句子稳。**要看得见才算** —— 信息流页登录后仍可能把
    // 登录弹窗挂在 DOM 里只是藏着;只看"挂没挂"会让已登录的人在信息流上一直被判成未登录,
    // 内嵌浏览器也就一直不收起(线上那次:登完停在 /foryou,轮询满 10 分钟都没认出来)。
    if (await this.driver.cssVisible(this.s.loggedOutMarks, 2_000)) {
      return false;
    }
    // 页面无关的一条:登录成功后 TikTok 常把人留在 www.tiktok.com 的信息流,不是 Studio。
    if (await hasStoredSession(this.driver, "tiktok")) {
      return true;
    }
    if (await this.driver.fileInputAttached(this.s.fileInput, 8_000)) {
      return true;
    }
    for (const text of this.s.loggedInTexts) {
      if (await this.driver.hasTextDeep(text)) {
        return true;
      }
    }
    for (const text of this.s.loggedOutTexts) {
      if (await this.driver.hasTextDeep(text)) {
        return false;
      }
    }
    return false;
  }

  async uploadVideo(videoPath: string): Promise<void> {
    if (!(await this.driver.fileInputAttached(this.s.fileInput, ACTION_TIMEOUT))) {
      throw publishError("tiktok", "publishErr_noUploadEntry");
    }
    await this.driver.setFiles(this.s.fileInput, videoPath);

    // 文案编辑器出现 = 表单渲染了,**不等于视频传完**(同 B 站那一课)。真正的完成信号是
    // 「发布按钮可用」:TikTok 在转码完成前一直禁用它。
    if (!(await this.driver.cssVisible(this.s.captionEditor, UPLOAD_TIMEOUT))) {
      throw publishError("tiktok", "publishErr_editorMissing");
    }
    const failedPattern = this.s.uploadFailedTexts.join("|");
    const deadline = Date.now() + UPLOAD_TIMEOUT;
    while (Date.now() < deadline) {
      const failed = await this.driver
        .evaluate<boolean>(`new RegExp(${JSON.stringify(failedPattern)}).test(document.body?.innerText || '')`)
        .catch(() => false);
      if (failed) {
        await plogPageState("TikTok upload failed:", this.driver);
        throw publishError("tiktok", "publishErr_uploadFailed");
      }
      if (await this.driver.waitCssEnabled(this.s.postButton, 2_000).catch(() => false)) {
        return;
      }
      await wait(1_000);
    }
    await plogPageState("TikTok upload did not settle:", this.driver);
    throw publishError("tiktok", "publishErr_uploadTimeout");
  }

  async uploadImages(paths: string[]): Promise<void> {
    //: 照片档一次交多张(平台上限 35,单张 ≤50MB);文件框按 `accept` 选图片那一个。
    if (!paths.length) throw publishError("tiktok", "publishErr_noAssets");
    //: 契约里照片档的文件框是必填的(契约测试也钉着),这里断言一次让类型收窄。
    const input = this.c.fileInput["image-text"] ?? this.s.fileInput;
    if (!(await this.driver.fileInputAttached(input, ACTION_TIMEOUT))) {
      await plogPageState("TikTok photo upload entry missing:", this.driver);
      throw publishError("tiktok", "publishErr_noUploadEntry");
    }
    await this.driver.setFiles(input, paths);
    //: 进到编辑页(`/tiktokstudio/upload/post/photo`)并且文案编辑器出现 = 图接住了。
    if (!(await this.driver.cssVisible(this.f.body, UPLOAD_TIMEOUT))) {
      throw publishError("tiktok", "publishErr_editorMissing");
    }
  }

  /** 图文的文案:标题 + 空行 + 正文,一次写进同一条作品。 */
  async fillBody(body: string): Promise<void> {
    const value = body.trim();
    if (!value) return;
    const title = this.task.title.trim();
    const text = title ? `${title}\n\n${value}` : value;
    await this.driver.cssVisible(this.f.body, ACTION_TIMEOUT);
    await typeTextOrPaste(this.driver, "tiktok photo caption", this.f.body, text, async () => {
      await this.driver.focusAndClearField(this.f.body);
      await this.driver.insertTextLines(this.f.body, text);
    }, { multiline: true });
    await wait(500);
    const actual = ((await this.driver.cssValue(this.f.body)) ?? "").trim();
    if (!actual.includes(title || value.split("\n")[0])) {
      await plogPageState("TikTok photo caption mismatch:", this.driver);
      throw publishError("tiktok", "publishErr_descriptionRejected");
    }
  }

  async fillTitle(title: string): Promise<void> {
    //: **图文**:标题和正文写成同一段文案,由 `fillBody` 一次写入(分两次写是后一次覆盖前一次)。
    if (this.task.contentKind === "image-text") return;
    // TikTok 没有独立标题栏,这一栏是**文案**;标签在 fillTags 里接到同一段文字后面。
    // 和 YouTube 一样:TikTok 用**文件名**预填文案,清不干净就会发出一条叫 3cce8622… 的片子,
    // 而且是静默的。填完回读校验一次。
    await typeTextOrPaste(this.driver, "tiktok caption", this.f.title, title, async () => {
      await this.driver.focusAndClearField(this.f.title);
      await this.driver.insertText(this.f.title, title);
    });
    await wait(500);
    const actual = ((await this.driver.cssValue(this.f.title)) ?? "").trim();
    if (!actual.includes(title.trim())) {
      await plogPageState("TikTok caption mismatch:", this.driver);
      throw publishError("tiktok", "publishErr_titleMismatch", {
        expected: JSON.stringify(title.slice(0, 40)),
        actual: JSON.stringify(actual.slice(0, 80)),
      });
    }
  }

  async fillTags(tags: string[]): Promise<void> {
    if (tags.length === 0) {
      return;
    }
    // 话题写进文案末尾:TikTok 的标签本来就是文案里的 #hashtag,没有独立标签框。
    // 逐个敲进去而不是一次性插入 —— 站内的话题联想面板会在输入时弹出,一次性插入常常
    // 让最后一个话题停在"未确认"状态。
    await this.driver.focusEnd(this.f.tags);
    for (const tag of tags) {
      const clean = tag.replace(/^#/, "").trim();
      if (!clean) continue;
      const suffix = ` #${clean}`;
      await typeAppendOrPaste(this.driver, "tiktok hashtag", this.f.tags, suffix, () =>
        this.driver.insertText(this.f.tags, suffix),
      );
      await wait(600);
      // 关掉联想面板,免得它把下一次输入吃掉。
      await this.driver.pressKey("Escape").catch(() => undefined);
      await wait(200);
    }
  }

  /**
   * 按发布选项设可见性,**设不上就不许发**。
   *
   * TikTok 默认 Everyone,而我们的兜底是「仅自己可见」—— 自动发布一旦误发公开是收不回的(别人
   * 已经看到、可以转存)。所以这里的失败必须是硬失败,绝不能"设不上就照发":用户要的是私享而
   * 页面还停在 Everyone,照发就等于把它公开了。
   */
  private async selectVisibility(): Promise<void> {
    // 上传页会弹「是否开启自动内容检查」之类的模态,挡住真实点击。先关掉(点取消,不替用户改设置)。
    for (const text of this.s.dismissTexts) {
      await clickTextPreferTrusted(this.driver, text, { exact: true }).catch(() => undefined);
    }
    if (!(await this.driver.cssVisible(this.s.visibilityTrigger, ACTION_TIMEOUT))) {
      await plogPageState("TikTok visibility control missing:", this.driver);
      throw publishError("tiktok", "publishErr_visibilityMissing");
    }
    // 打开下拉:先真实鼠标事件,再完整指针序列,最后 el.click()。
    //
    // 三条都要:这个 Select 的触发器只认 pointerdown/mousedown 一类事件,单发 el.click() 打不开
    // (实测第一次跑就是这样:下拉根本没开,于是可见性停在 Everyone,被回读校验挡下)。而可信
    // 指针点击又会被**话题联想面板**遮住(实测 hit:false,命中的是那个浮层里的 #Mosael),
    // 所以它也不能是唯一手段。
    await this.driver.pointerClickCss(this.s.visibilityTrigger).catch(async () => {
      await this.driver.dispatchFullClickCss(this.s.visibilityTrigger).catch(async () => {
        await this.driver.clickCss(this.s.visibilityTrigger).catch(() => undefined);
      });
    });
    await wait(900);
    const visibility = enumOption(this.task, "visibility", "private", ["private", "friends", "public"] as const);
    const wanted = this.s.visibilityTexts[visibility];
    for (const text of wanted) {
      const picked = await clickTextPreferTrusted(this.driver, text, {
        exact: true,
        selector: this.s.visibilityOption,
      })
        .then(() => true)
        .catch(() => false);
      if (picked) break;
    }
    await wait(600);
    // 回读校验:控件上显示的必须已经是「仅自己可见」。这一步不能省 —— 点没点中和设没设上是两件事,
    // 而它们的区别就是"公开发了一条"。
    const shown = ((await this.driver.cssValue(this.s.visibilityValue)) ?? "").replace(/\s+/g, " ");
    if (!wanted.some((text) => shown.includes(text))) {
      await plogPageState("TikTok visibility not applied:", this.driver);
      plog("tiktok visibility still shows:", shown.slice(0, 60));
      throw publishError("tiktok", "publishErr_visibilityNotApplied", { visibility });
    }
    plog("tiktok visibility:", visibility);
  }

  async submit(): Promise<void> {
    await this.selectVisibility();
    if (!(await this.driver.waitCssEnabled(this.s.postButton, ACTION_TIMEOUT).catch(() => false))) {
      // 结构选择器失配时退回文案(界面语言跟账号走,中英各试一遍)。
      for (const text of this.s.postTexts) {
        try {
          await clickTextPreferTrusted(this.driver, text);
          return;
        } catch {
          // 换下一种说法
        }
      }
      await plogPageState("TikTok submit button unavailable:", this.driver);
      throw publishError("tiktok", "publishErr_submitDisabled");
    }
    await this.driver.clickCss(this.s.postButton);
  }

  async waitResult(): Promise<void> {
    //: 判据在契约里:成功文案 **且** 发布按钮已经不在(页面导航里本来就有 "Manage your posts"
    //: 这类词,只认文案会恒真);跳到内容管理页也算成功。
    const outcome = await awaitResult(this.driver, this.c.done, { timeout: RESULT_TIMEOUT });
    plog("tiktok waitResult:", outcome);
    if (outcome.status === "success") return;
    await plogPageState("waitResult failed (tiktok):", this.driver);
    throw publishError("tiktok", "publishErr_notConfirmed");
  }
}

/**
 * YouTube Studio。
 *
 * **可见性一律先发 Private**:自动上传误发公开是收不回来的,而"发完自己去改公开"代价小得多。
 * 这条也写进了后端的平台说明,用户在新建发布时看得到。
 *
 * 标签走**描述里的 #hashtag** 而不是「更多选项」里的关键词框:后者要多展开一层折叠面板,
 * 是这条链路上最容易因改版而断的一环;而 hashtag 在 YouTube 上本来就是创作者实际在用的形式。
 *
 * **境内需要可用的出站代理**;另外 Google 会拒绝在部分内嵌浏览器里登录 —— 应用已经把 UA 里的
 * `Electron/x.y.z` 抹掉(见 accountViews.platformUserAgent),但这一关只有真登录一次才知道。
 */
