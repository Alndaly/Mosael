import type { PublishTask } from "../publishTypes";
import type { PageDriver } from "../../driver/pageDriver";
import type { PublishAdapter } from "./shared";
import { ACTION_TIMEOUT, RESULT_TIMEOUT, TEXT_PUBLISH_VIDEO, UPLOAD_TIMEOUT, clickTextPreferTrusted, enumOption, normalizeTag, plogPageState, publishError, stringOption, typeAppendOrPaste, typeOrFill, typeTextOrPaste, wait } from "./shared";
import { MANAGE_URL_PATTERNS, SELECTORS } from "../selectors";
import { contractFor, fieldsFor } from "../platformContracts";
import { PROCESSING_TEXTS, commitClick, domAttempt, pageReacted, pointerAttempt } from "../clickChain";
import { plog } from "../../log";
import { clearOverlays } from "../overlays";
import { linesEntered } from "../verify";

export class DouyinAdapter implements PublishAdapter {
  /**
   * 已接的形状(ADR 0076 第 2 步):视频与**图文**。
   * 图文 2026-10-23 真机核对:投稿页「发布图文」tab → 交图 → 跳到 `/content/post/image`,
   * 标题 0/20、描述 0/1000、最多 35 张图,可见性三档与视频同一套 label。
   */
  /** 已接的形状:声明在**类**上 —— 契约测试与执行器要按平台读它(实例字段读不到)。 */
  static readonly KINDS = ["video", "image-text", "article"] as const;
  readonly supports = DouyinAdapter.KINDS;
  private readonly s = SELECTORS.douyin;
  /** 页面契约:入口 / 提交 / 成功信号 / 浮层都从这儿来。 */
  private readonly c = contractFor("douyin");
  private get f() {
    return fieldsFor(this.c, this.task.contentKind);
  }

  constructor(
    private readonly driver: PageDriver,
    private readonly task: PublishTask,
  ) {}

  private get isArticle(): boolean {
    return this.task.contentKind === "article";
  }

  async openCreatorPage(): Promise<void> {
    if (this.isArticle) {
      //: 文章是独立页面(标题 / 摘要 / 正文 / 封面),不是投稿页的 tab。
      const url = this.c.entry.article?.url;
      if (!url) throw publishError("douyin", "publishErr_kindNotImplemented", { kind: "article" });
      await this.driver.goto(url);
      if (!(await this.driver.cssVisible(this.f.title, 20_000).catch(() => false))) {
        await plogPageState("Douyin article editor missing:", this.driver);
        throw publishError("douyin", "publishErr_editorMissing");
      }
      return;
    }
    await this.driver.goto(this.s.uploadUrl);
    if (this.task.contentKind === "image-text") {
      //: 投稿页**默认是视频**那一档(真机),图文的文件框在点了「发布图文」之后才可用:
      //: 视频那个框只收 `video/*`,把图片交给它,页面只会回一句「请先切换到图文」。
      //:
      //: **先等那一排 tab 画出来再点**:SPA 落地时它们晚一拍才出现,直接点会"点了个空气",
      //: 然后以「找不到入口」失败(2026-10-23 真机就是这么红的一条)。判据用页面自己的文案。
      const tabsReady = await this.driver.waitForFunction(
        `(() => (document.body?.innerText || '').includes(${JSON.stringify(this.s.imageTextTabText)}))()`,
        ACTION_TIMEOUT,
        300,
      );
      if (!tabsReady) {
        throw publishError("douyin", "publishErr_tabMissing", { tab: this.s.imageTextTabText });
      }
      //: 点两次(精确 / 包含):tab 上可能带角标之类附加字。
      for (const exact of [true, false]) {
        await clickTextPreferTrusted(this.driver, this.s.imageTextTabText, {
          exact,
          selector: "div, button, [role=button], a, span, li",
        }).catch(() => undefined);
        if (await this.driver.cssAttached(this.s.imageFileInput, 5_000)) return;
      }
      throw publishError("douyin", "publishErr_tabMissing", { tab: this.s.imageTextTabText });
    }
    const uploadReady = await this.driver.fileInputAttached(this.s.fileInput, 6_000);
    if (!uploadReady && (await this.driver.hasText(TEXT_PUBLISH_VIDEO))) {
      await clickTextPreferTrusted(this.driver, TEXT_PUBLISH_VIDEO, {
        exact: true,
        selector: "button, [role=button], a, div, span",
      }).catch(() => undefined);
    }
  }

  /** 图文:一次交多张图片(**顺序就是数组顺序**),等它跳到图文编辑器。 */
  async uploadImages(paths: string[]): Promise<void> {
    if (!paths.length) throw publishError("douyin", "publishErr_noAssets");
    await this.driver.fileInputAttached(this.s.imageFileInput, ACTION_TIMEOUT);
    await this.driver.setFiles(this.s.imageFileInput, paths);
    //: 交完图上会跳到 `/content/post/image`;那一页**没有文件框**,只有标题与描述。
    const landed = await this.driver.waitForFunction(
      `(() => location.href.includes('/content/post/image'))()`,
      UPLOAD_TIMEOUT,
      500,
    );
    if (!landed) throw publishError("douyin", "publishErr_editorMissing");
    await this.driver.cssVisible(this.f.title, UPLOAD_TIMEOUT);
    await this.clearStuckOverlays();
  }

  /**
   * 文章的封面(必填)。
   *
   * 抖音的封面和文章头图都是**点了才创建 `input[type=file]`** 的上传区 —— 页面上没有现成的
   * input,`setFiles(selector)` 会一直等不到元素。这里用驱动的「文件选择框拦截」:
   * 开拦截 → 点「点击上传封面图」→ 平台弹出的选择框被拦下、事件里带 backendNodeId →
   * 把文件塞给那个瞬时 input。**一张**;没有素材就直接说清楚,别等到提交时被平台拒。
   */
  async uploadCover(paths: string[]): Promise<void> {
    if (paths.length === 0) {
      throw publishError("douyin", "publishErr_coverRequired");
    }
    const [cover] = paths;
    //: 封面设置位于页面下半部分,必须先滚进视口;上传区是 DIV/SPAN,不在默认的按钮候选里。
    await this.driver
      .evaluate(
        `(() => {
          const el = [...document.querySelectorAll("*")].find(
            (one) => (one.textContent || "").trim() === ${JSON.stringify(this.s.articleCoverText)},
          );
          el?.scrollIntoView({ block: "center", inline: "nearest" });
          return Boolean(el);
        })()`,
      )
      .catch(() => false);
    await wait(300);
    const attached = await this.driver.chooseFilesByClicking(
      () =>
        clickTextPreferTrusted(this.driver, this.s.articleCoverText, {
          exact: true,
          selector: "button, [role=button], a, div, span",
        }),
      [cover],
    );
    if (!attached) {
      await plogPageState("Douyin article cover picker did not open:", this.driver);
      throw publishError("douyin", "publishErr_noUploadEntry");
    }
    //: 上传后弹出「编辑封面」裁剪框,要等图片加载完、「完成」可点后再确认。
    const doneVisible = await this.driver
      .waitForFunction(
        `(() => {
          const visible = (el) => {
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0 && getComputedStyle(el).visibility !== "hidden";
          };
          return [...document.querySelectorAll("button, [role=button], div, span")].some(
            (el) => (el.textContent || "").trim() === ${JSON.stringify(this.s.articleCoverDoneText)} && visible(el),
          );
        })()`,
        30_000,
        300,
      )
      .catch(() => false);
    if (doneVisible) {
      await clickTextPreferTrusted(this.driver, this.s.articleCoverDoneText, {
        exact: true,
        selector: "button, [role=button], div, span",
      }).catch(() => undefined);
      //: 等裁剪弹层真正关闭再继续:弹层还在收尾时点标题会被挡住,还可能吞掉尾字符。
      await this.driver
        .waitForFunction(
          `(() => ![...document.querySelectorAll("button, [role=button], div, span")].some(
            (el) => (el.textContent || "").trim() === ${JSON.stringify(this.s.articleCoverDoneText)} &&
              el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0,
          ))()`,
          30_000,
          300,
        )
        .catch(() => false);
    }
    //: 封面上传完会出现缩略图与「编辑封面」入口(「点击上传封面图」提示仍留在旁边,不能等它消失)。
    const replaced = await this.driver
      .waitForFunction(
        `(() => {
          const text = document.body?.innerText || "";
          if (text.includes(${JSON.stringify(this.s.articleCoverEditText)})) return true;
          return Boolean(document.querySelector(${JSON.stringify(this.s.articleCoverReady)}));
        })()`,
        UPLOAD_TIMEOUT,
        500,
      )
      .catch(() => false);
    if (!replaced) {
      await plogPageState("Douyin article cover not accepted:", this.driver);
      throw publishError("douyin", "publishErr_uploadTimeout");
    }
  }

  /** 图文的正文:抖音的 zone 编辑器(和视频那一档的「作品描述」是同一个控件家族)。 */
  async fillBody(body: string): Promise<void> {
    const value = body.trim();
    if (!value) return;
    if (this.isArticle) {
      await this.driver.cssVisible(this.f.body, ACTION_TIMEOUT);
      if (!(await this.driver.clearRichEditor(this.f.body))) {
        throw publishError("douyin", "publishErr_editorNotEmpty");
      }
      await this.driver.insertTextLines(this.f.body, value);
      const shown = await this.driver.cssValue(this.f.body);
      const squash = (text: string) => text.replace(/\s+/g, "");
      if (!squash(shown ?? "").includes(squash(value).slice(0, 40))) {
        await plogPageState("Douyin article body mismatch:", this.driver);
        throw publishError("douyin", "publishErr_descriptionRejected");
      }
      return;
    }
    const selector = this.f.body;
    await this.driver.cssVisible(selector, ACTION_TIMEOUT);
    //: **先把它清干净再打**。抖音的正文编辑器会恢复上一次的字(平台自己存草稿),而原来那套
    //: 清空(`execCommand selectAll + delete`)在它身上静默失败 —— 于是新字插进旧字中间,得到
    //: 「2. 详细描述…1. 避免空泛的描述2. …」这种东西,校验永远不成立。真机 2026-10-23 就是这样。
    if (!(await this.driver.clearRichEditor(selector))) {
      throw publishError("douyin", "publishErr_editorNotEmpty");
    }
    //: **整段插入,不逐行打**。逐行打要在每行末尾按一次回车,而抖音这个编辑器会把 `1. ` 变成
    //: 有序列表、回车又新起一个段 —— 几行文字于是被拆散、重排(真机 2026-10-23 得到
    //: 「2. 衣着描述…\n1」这种顺序)。整段 `insertText` 里带真换行,由编辑器自己决定怎么成段。
    //: **多行要真的成行**:整段 `insertText` 里带真换行,由编辑器自己成段;不成就逐行 +
    //: `insertLineBreak`。此前那条路是"打完一行按一次回车" —— 真机的回车要求窗口焦点,
    //: 没落上时四行会并成一行发出去(2026-10-23 真机,判定却只查"包含原文",照样放行)。
    await this.driver.insertTextLines(selector, value);
    //: 判定交给统一原语:按行、按顺序,且不许混进旧字 —— 三件都是真机上踩过的坑
    //: (2026-10-23:只判"包含"会放过旧草稿;只判整段会放过被重排的正文)。
    const { ok, matched, total } = await linesEntered(this.driver, selector, value, {
      counter: /(\d+)\s*\/\s*1000/,
    });
    if (!ok) {
      plog("douyin body: did not land as written —", JSON.stringify({ matched, total }));
      throw publishError("douyin", "publishErr_descriptionRejected");
    }
  }

  async checkLogin(): Promise<boolean> {
    for (const text of this.s.loggedOutTexts) {
      if (await this.driver.hasText(text)) {
        return false;
      }
    }
    for (const text of this.s.loggedInTexts) {
      if (await this.driver.hasText(text)) {
        return true;
      }
    }
    return this.driver.cssAttached(this.s.fileInput, 8_000);
  }

  async uploadVideo(videoPath: string): Promise<void> {
    await this.driver.cssAttached(this.s.fileInput, ACTION_TIMEOUT);
    await this.driver.setFiles(this.s.fileInput, videoPath);
    await this.driver.waitForUrl(this.s.isPublishUrl, ACTION_TIMEOUT);

    const settled = await this.driver.waitForFunction(
      `/(${this.s.uploadDoneText}|${this.s.uploadFailedText})/.test(document.body.innerText)`,
      UPLOAD_TIMEOUT,
      1_500,
    );
    if (!settled) {
      throw publishError("douyin", "publishErr_uploadTimeout");
    }
    if (await this.driver.hasText(this.s.uploadFailedText)) {
      throw publishError("douyin", "publishErr_uploadFailed");
    }
  }

  async fillTitle(title: string): Promise<void> {
    if (this.isArticle) {
      const value = title.slice(0, 30);
      await this.driver.cssVisible(this.f.title, ACTION_TIMEOUT);
      await typeTextOrPaste(this.driver, "douyin article title", this.f.title, value, () =>
        this.driver.fillField(this.f.title, value),
      );
      const current = await this.driver.cssValue(this.f.title);
      if (!current?.includes(value)) throw publishError("douyin", "publishErr_titleRejected");
      return;
    }
    const selector = this.f.title;
    await this.driver.cssVisible(selector, ACTION_TIMEOUT);
    //: 图文标题上限 20(真机 0/20),视频那一档是 30。
    const value = title.slice(0, this.task.contentKind === "image-text" ? 20 : 30);
    await typeOrFill(this.driver, "douyin title", selector, value, () => this.driver.fillCss(selector, value));
  }

  /** 描述/正文那一格:视频是 `作品描述`,图文是 `添加作品描述...` —— 同一个编辑器家族的两种壳。 */
  private get descField(): string {
    return this.f.description ?? this.f.body;
  }

  async fillTags(tags: string[]): Promise<void> {
    if (this.isArticle) {
      const summary = stringOption(this.task, "description");
      const summaryField = this.f.description;
      if (summary && summaryField) {
        await this.driver.cssVisible(summaryField, ACTION_TIMEOUT);
        await typeTextOrPaste(this.driver, "douyin article summary", summaryField, summary, () =>
          this.driver.fillField(summaryField, summary),
        );
      }
      await this.fillArticleTopics(tags);
      return;
    }
    //: 说明只在**视频**那一档由这里填;图文的正文已经由 `fillBody` 填过(再填一遍就是两段重复文字)。
    const description = this.task.contentKind === "video" ? stringOption(this.task, "description") : "";
    if (description) {
      await this.driver.cssVisible(this.descField, ACTION_TIMEOUT);
      await typeOrFill(this.driver, "douyin desc", this.descField, description, async () => {
        // 降级前必须先清空:typeInto 可能已敲进去一部分,而 insertText 是在光标处插入,
        // 不清就会把残留和完整文案叠在一起。
        await this.driver.focusAndClearField(this.descField);
        await this.driver.insertText(this.descField, description);
      });
    }
    if (!tags.length) {
      return;
    }
    await this.driver.cssVisible(this.descField, ACTION_TIMEOUT);
    for (const tag of tags) {
      const normalizedTag = normalizeTag(tag);
      if (!normalizedTag) {
        continue;
      }
      const topicText = `#${normalizedTag}`;
      const suffix = ` ${topicText}`;
      await typeAppendOrPaste(this.driver, "douyin hashtag", this.descField, suffix, () =>
        this.driver.insertText(this.descField, suffix),
      );
      await wait(800);
      const pickedTopic = await this.driver
        .pointerClickByText(topicText, {
          selector: '[class*="mention-suggest"] div, [class*="mention-suggest"] span',
        })
        .then(() => true)
        .catch(() => false);
      if (pickedTopic) {
        await this.driver.waitForFunction(
          `[...document.querySelectorAll('[data-mention="#"]')].some((el) => (el.textContent || '').includes(${JSON.stringify(
            topicText,
          )}))`,
          2_000,
          200,
        );
      } else {
        await this.driver.pressKey("Space");
      }
      await this.driver.insertText(this.descField, " ");
      await wait(300);
    }
    await this.driver.pressKey("Escape");
  }

  /**
   * 文章话题:点「点击添加话题」打开平台话题弹层,搜索并选中每个话题,再点「确认添加」。
   * 网页文章编辑器没有正文话题补全,话题不能像视频描述那样append进正文。
   */
  private async fillArticleTopics(tags: string[]): Promise<void> {
    const usable = tags.map(normalizeTag).filter(Boolean).slice(0, 5);
    if (!usable.length) return;
    await this.driver
      .evaluate(
        `(() => {
          const el = [...document.querySelectorAll("*")].find(
            (one) => (one.textContent || "").trim() === ${JSON.stringify(this.s.articleTopicAddText)},
          );
          el?.scrollIntoView({ block: "center", inline: "nearest" });
          return Boolean(el);
        })()`,
      )
      .catch(() => false);
    await wait(300);
    await clickTextPreferTrusted(this.driver, this.s.articleTopicAddText, {
      exact: true,
      selector: "button, [role=button], a, div, span",
    });
    const opened = await this.driver.cssVisible(this.s.articleTopicSearchInput, 5_000).catch(() => false);
    if (!opened) {
      await plogPageState("Douyin article topic modal missing:", this.driver);
      throw publishError("douyin", "publishErr_tagRejected", { tag: usable[0] });
    }
    for (const tag of usable) {
      await this.driver.pointerClickCss(this.s.articleTopicSearchInput).catch(() => undefined);
      await this.driver.focusAndClearField(this.s.articleTopicSearchInput);
      await this.driver.type(tag);
      const picked = await this.driver
        .waitForFunction(
          `(() => {
            const modal = document.querySelector(${JSON.stringify(this.s.articleModal)});
            if (!modal) return false;
            const wanted = ${JSON.stringify(`#${tag}`)};
            const candidates = [...modal.querySelectorAll("*")]
              .filter((el) => (el.textContent || "").trim() === wanted)
              .sort((a, b) => (a.textContent || "").length - (b.textContent || "").length);
            const leaf = candidates[0];
            if (!leaf) return false;
            let row = leaf;
            for (let i = 0; i < 5 && row.parentElement; i += 1) {
              const cls = String(row.className || "");
              if (/item|suggest|option/i.test(cls)) break;
              row = row.parentElement;
            }
            row.click();
            return true;
          })()`,
          8_000,
          300,
        )
        .catch(() => false);
      if (!picked) {
        await plogPageState(`Douyin article topic not found: ${tag}`, this.driver);
        throw publishError("douyin", "publishErr_tagRejected", { tag });
      }
      await wait(350);
    }
    const confirmed = await this.driver
      .evaluate<boolean>(
        `(() => {
          const modal = document.querySelector(${JSON.stringify(this.s.articleModal)});
          if (!modal) return false;
          const button = [...modal.querySelectorAll("button, [role=button]")].find(
            (el) => (el.textContent || "").includes(${JSON.stringify(this.s.articleTopicConfirmText)}) && !el.disabled,
          );
          if (!button) return false;
          button.click();
          return true;
        })()`,
      )
      .catch(() => false);
    if (!confirmed) {
      await plogPageState("Douyin article topic confirm missing:", this.driver);
      throw publishError("douyin", "publishErr_tagRejected", { tag: usable[0] });
    }
    await this.driver
      .waitForFunction(
        `(() => {
          const modal = document.querySelector(${JSON.stringify(this.s.articleModal)});
          if (!modal) return true;
          const rect = modal.getBoundingClientRect();
          return rect.width === 0 || rect.height === 0 || getComputedStyle(modal).visibility === "hidden";
        })()`,
        8_000,
        300,
      )
      .catch(() => false);
    const text = await this.driver.evaluate<string>(`(document.body?.innerText || "")`).catch(() => "");
    for (const tag of usable) {
      if (!text.includes(`#${tag}`)) {
        await plogPageState(`Douyin article topic not applied: ${tag}`, this.driver);
        throw publishError("douyin", "publishErr_tagRejected", { tag });
      }
    }
  }

  /**
   * 按发布选项设「谁可以看」,**设不上就不许发**。
   *
   * 抖音默认公开,而我们的兜底是仅自己可见 —— 误发公开收不回。三档各是一个 label 包着
   * input[type=checkbox](不是 radio),所以点完必须回读那个 input 的 checked:点没点到和选没选中
   * 是两件事,而它们的区别就是"本该只给自己看的片子公开了"。
   */
  private async selectVisibility(): Promise<void> {
    const visibility = enumOption(this.task, "visibility", "private", ["private", "friends", "public"] as const);
    const wanted = JSON.stringify(this.s.visibilityTexts[visibility]);
    const find = `[...document.querySelectorAll('label')].find((el) => ${wanted}.includes((el.textContent || '').trim()))`;
    await this.driver
      .evaluate(`(() => {
        const label = ${find};
        if (!label) return false;
        label.scrollIntoView({ block: 'center', inline: 'nearest' });
        const input = label.querySelector('input');
        if (input && !input.checked) input.click();
        else label.click();
        return true;
      })()`)
      .catch(() => false);
    await wait(400);
    const ok = await this.driver
      .evaluate<boolean>(`(() => {
        const label = ${find};
        const input = label && label.querySelector('input');
        return Boolean(input && input.checked);
      })()`)
      .catch(() => false);
    if (!ok) {
      await plogPageState("Douyin visibility not applied:", this.driver);
      throw publishError("douyin", "publishErr_visibilityNotApplied", { visibility });
    }
    plog("douyin visibility:", visibility);
  }

  async submit(): Promise<void> {
    await this.selectVisibility();
    await this.clearStuckOverlays();
    await commitClick({
      what: "douyin submit",
      attempts: [
        // 可信优先:真实鼠标事件(isTrusted=true)。视图已挂成悬浮面板,有真实布局与命中测试。
        pointerAttempt(`pointer text ${this.s.submitText}`, () =>
          this.driver.pointerClickByText(this.s.submitText, { exact: true }),
        ),
        // 精确匹配优先,免得「发布」命中「定时发布」/「发布设置」;宽松匹配兜底(按钮文案可能带装饰)。
        domAttempt(`text ${this.s.submitText} (exact)`, () =>
          this.driver.clickByText(this.s.submitText, { exact: true }),
        ),
        domAttempt(`text ${this.s.submitText} (loose)`, () =>
          this.driver.clickByText(this.s.submitText),
        ),
      ],
      // 抖音成功后跳转内容管理页,URL 变化是最强的受理信号。
      accepted: pageReacted(this.driver, {
        texts: [...PROCESSING_TEXTS, this.s.uploadFailedText],
        urlPattern: MANAGE_URL_PATTERNS.douyin,
      }),
    });
  }

  /**
   * 关掉 shepherd.js 的新手引导浮层 —— **优先可信手段**。
   *
   * 原先直接 removeElements 删节点:那不是"交互",而且比"关掉"更可疑(MutationObserver 看得见,
   * 还会让 shepherd 内部状态以为引导仍在进行)。人会按 Esc 或点关闭按钮,两者都是真实输入。
   * 都不成才退回删节点。
   */
  /** 把这一页上挂着的浮层(新手引导)按声明关掉 —— 关法在 selectors 的 `overlays` 里。 */
  private async clearStuckOverlays(): Promise<void> {
    await clearOverlays(this.driver, this.c.overlays, "douyin", (text) =>
      clickTextPreferTrusted(this.driver, text, {
        exact: true,
        selector: "button, [role=button], div, span",
      }),
    );
  }

  async waitResult(): Promise<void> {
    const ok = await this.driver.waitForUrl(this.s.isManageUrl, RESULT_TIMEOUT);
    if (!ok) {
      await plogPageState("waitResult failed (douyin):", this.driver);
      throw publishError("douyin", "publishErr_notConfirmed");
    }
  }
}
