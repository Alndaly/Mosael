import type { OverlayRule } from "./overlays";
import { resolvePlatform } from "./platforms";

/**
 * Centralized platform page contracts. CSS selectors are used with the driver's css* methods
 * (valid querySelector syntax only — attribute matchers like [class^='x'] are
 * fine, but Playwright's :has-text/text= are NOT, so text matching goes through
 * PageDriver's *Text helpers). Grounded in public automation projects + a live
 * pass against each login page; post-upload form selectors still warrant a
 * confirmation pass after a real in-app login.
 */
/**
 * 「发布成功后会跳到哪里」的 URL 模式。提到模块级共用:`isManageUrl`/`isListUrl` 用它做终态判定,
 * 适配器的 commitClick 受理判定也用它——同一个语义写两遍必然会分叉。
 */
export const MANAGE_URL_PATTERNS = {
  douyin: /content\/manage/,
  xiaohongshu: /creator\.xiaohongshu\.com\/(new\/notes|publish\/success)/,
  weixinChannels: /platform\/post\/list/,
  bilibili: /upload-manager|content-manager|article/,
  tiktok: /tiktokstudio\/content|tiktokstudio\/upload\?.*posted/,
  // **不能只写 /videos/** —— 上传页本身就是 `.../videos/upload?...`,那样这条在点提交之前就已经
  // 为真,收尾判定等于没做(实测:提交后 3 毫秒就"确认成功")。排除掉 /upload 才是"回到了列表页"。
  youtube: /studio\.youtube\.com\/channel\/[^/]+\/videos(?!\/upload)/,
  // X 发完没有「管理页」:提交后会把人送回首页 —— 那就是它的终态页。
  x: /x\.com\/home/,
} as const;

export const SELECTORS = {
  douyin: {
    uploadUrl: resolvePlatform("douyin").publishUrl,
    //: 新手引导浮层(shepherd.js):没有固定文案,按结构认;Esc 是它默认的退出键。
    overlays: [
      {
        detect: { selector: ".shepherd-element, .shepherd-modal-overlay-container" },
        dismiss: { escape: true },
        gone: { selector: ".shepherd-element, .shepherd-modal-overlay-container" },
      },
    ] satisfies OverlayRule[],
    fileInput: "div[class^='container'] input[type='file'], input[type='file']",
    titleInput: 'input[placeholder*="填写作品标题"], input[placeholder*="作品标题"]', // i18n-ok 平台页面的匹配文案/选择器/注入脚本,非产品文案
    descEditor: 'div.zone-container[contenteditable="true"], div[contenteditable="true"]',
    submitText: "发布", // i18n-ok
    uploadDoneText: "重新上传", // i18n-ok
    uploadFailedText: "上传失败", // i18n-ok
    loggedOutTexts: ["扫码登录", "手机号登录", "二维码失效"], // i18n-ok
    loggedInTexts: ["高清发布", "发布视频", "作品管理", "内容管理", "创作者中心"], // i18n-ok
    // 可见性(实测):三档各是一个 label 包着 input[type=checkbox],默认「公开」已选中。
    // **按文案找,不按类名** —— radio-d4zkru 这种是构建期哈希,下次发版就变。
    visibilityTexts: { public: ["公开"], friends: ["好友可见"], private: ["仅自己可见"] } as const, // i18n-ok
    //: 发完之后落在哪:作品管理 / 内容管理(`MANAGE_URL_PATTERNS.douyin`)。
    isPublishUrl: (u: string): boolean => /content\/(publish|post\/video|post\/image)/.test(u),
    isManageUrl: (u: string): boolean => MANAGE_URL_PATTERNS.douyin.test(u),
    //: ---- 图文(ADR 0076 第 2 步;2026-10-23 真机核对)----
    //: 投稿页四个 tab「发布视频 / 发布图文 / 发布全景视频 / 发布文章」,**默认是视频**;
    //: 图文档的文件框 `accept` 是 `image/png,image/jpeg,…`(视频那个是 `video/*`),按它区分。
    //: 上传成功后会跳到 `/creator-micro/content/post/image?…media_type=image…`,那一页**没有**文件框,
    //: 只有标题(`添加作品标题`,0/20)与描述(`添加作品描述...`,0/1000)。
    imageTextTabText: "发布图文", // i18n-ok
    //: ---- 文章(2026-10-24 真机)----
    //: 入口 `creator-micro/content/post/article`:标题(≤30)/ 摘要(≤30)/ 正文 tiptap(0/20000)/
    //: 文章头图(可选)/ **封面设置(必填)**。封面和头图的“+”**点了才创建 file input**
    //: (页面上没有现成的 input),所以走驱动的文件选择框拦截(chooseFilesByClicking)。
    articleTitleInput: 'input[placeholder*="文章标题"]', // i18n-ok
    articleSummaryInput: 'input[placeholder*="内容摘要"]', // i18n-ok
    articleEditor: ".tiptap.ProseMirror[contenteditable='true'], .tiptap.ProseMirror",
    articleCoverText: "点击上传封面图", // i18n-ok
    articleCoverDoneText: "完成", // i18n-ok
    articleCoverEditText: "编辑封面", // i18n-ok
    articleCoverReady: ".content-upload-ksKds3 img, [class*='cover'] img",
    articleTopicAddText: "点击添加话题", // i18n-ok
    articleTopicSearchInput: 'input[placeholder*="搜索或输入"]', // i18n-ok
    articleTopicConfirmText: "确认添加", // i18n-ok
    articleModal: ".semi-modal-content",
    imageFileInput: 'input[type="file"][accept*="image"]',
    imageTextUrl: (u: string): boolean => /content\/post\/image/.test(u),
    imageTitleInput: 'input[placeholder="添加作品标题"]', // i18n-ok
    //: 描述编辑器(真机 2026-10-23):`div.zone-container` 里的 contenteditable,`data-placeholder`
    //: 只是空态提示,传完图 DOM 会重建、提示也可能换成别的字。所以给**一条按稳定性排的链**:
    //: 先 zone-container,再 contenteditable,最后才是按提示文案找。
    imageDescEditor:
      'div.zone-container[contenteditable="true"], div.zone-container, div[data-placeholder*="作品描述"], div[contenteditable="true"]',
    publishDoneTexts: ["发布成功", "作品发布成功", "审核中"], // i18n-ok
  },
  xiaohongshu: {
    publishUrl: resolvePlatform("xiaohongshu").publishUrl,
    //: **会挡路的浮层**(见 overlays.ts):每条写清怎么认、怎么关。执行器每一步之前统一跑一遍,
    //: 适配器不再自己记得调 `dismissHints`。
    overlays: [
      //: 上传成功后平台弹的编辑器介绍框,盖在页面中间。
      {
        id: "editor-intro", // i18n-ok 规则名
        detect: { text: "图片可以编辑啦" },
        //: 按**选择器**点:那个提示框里外层容器(`div.feature-guide__footer`)的文字也是「我知道了」,
        //: 按文案点会先命中它 —— 点容器什么都不会发生(真机 2026-10-23:日志说关掉了七次,框一直在)。
        dismiss: { clickSelector: ".feature-guide__btn", click: "我知道了" },
        gone: { text: "图片可以编辑啦" },
      },
      //: 勾「原创声明」后的权益说明:**先勾同意框**,「声明原创」才是可点的
      //: (真机实测那是 `d-button-default disabled`)。不关掉它,可见性下拉的选项点不到。
      {
        id: "original-modal", // i18n-ok 规则名,不是界面文案
        detect: { text: "笔记完成原创声明后" },
        dismiss: { tick: ".d-modal-mask input[type=checkbox]", click: "声明原创" },
      },
    ] satisfies OverlayRule[],
    //: **各档的直连地址**(借鉴 social-auto-upload 的做法):这一页认 `?target=image` / `?target=video`,
    //: 直接导航过去比「点 tab」确定得多 —— 点不中、点到离屏克隆、SPA 还没渲染,这几种都能躲开。
    //: 点 tab 仍然留着当兜底(地址被平台改掉时还有一条路)。
    entryUrlByKind: {
      video: `${resolvePlatform("xiaohongshu").publishUrl}?from=homepage&target=video`,
      "image-text": `${resolvePlatform("xiaohongshu").publishUrl}?from=homepage&target=image`,
    } as Record<string, string>,
    //: 创作页顶部是几个 tab:**上传视频 / 上传图文**(另有「写长文」「发播客」)。
    //: 之前假设「默认就是图文」,实测不是 —— 落进去是视频那一档,于是图文任务在视频页上交图片,
    //: 页面回一句「请先切换到图文 tab」。**按形状显式点对应的 tab**,不猜默认值。
    videoTabText: "上传视频", // i18n-ok
    imageTextTabText: "上传图文", // i18n-ok
    //: 两个 tab 的拖拽区文案不同(「拖拽视频到此或点击上传」/「拖拽图片…」)——**用它判 tab 真的切了**。
    //: 只看「文件 input 在不在」不行:视频 tab 上也有一个 input,于是图文被交到视频页,平台回一句
    //: 「上传图文,请先切换到图片tab」(维护者 2026-10-23 真机)。
    //: 视频档是「拖拽视频到此或点击上传」;图文档是「**上传图片**,或写文字生成图片」——
    //: 两种文案不一样,而且改版会换(上一版这里是「拖拽图片」,线上并不是)。
    //: 所以除了文案,还看**文件 input 的 accept**:视频档只收 video、图文档只收 image,
    //: 那是页面自己的契约,比文案稳。
    dropHintByKind: { video: "拖拽视频", "image-text": "上传图片" } as Record<string, string>, // i18n-ok
    //: 真机读到的 accept 是**扩展名清单**(`.mp4,.mov,.flv…` / 图片那档同理),不含 `video/` 或
    //: `image/`,所以不能拿它当判据。真正可靠的信号是**当前选中的是哪个 tab**:`.creator-tab.active`。
    activeTab: ".creator-tab.active",
    //: 风控要人当场过一下的信号(扫码 / 身份验证 / 人脸)。**我们不尝试绕过**,
    //: 只把它当成「需要人」的一档交出去:亮出窗口让用户扫,扫完继续(见 ADR 0078)。
    verificationTexts: ["扫码验证", "安全验证", "身份验证", "请完成验证", "拖动滑块", "人脸验证"], // i18n-ok
    //: 打 `#话题` 时平台拒收的字样(图 1 红提示):「话题内不允许包含特殊符号」。出现 = 这个话题
    //: 带不了特殊符号,跳过而不是硬发。
    topicInvalidText: "话题内不允许包含特殊符号", // i18n-ok
    fileInput: 'input[type="file"]',
    //: **按 accept 选图文档那个 input**(借鉴 social-auto-upload):视频档的 accept 是一串视频扩展名,
    //: 图文档是 `.jpg,.jpeg,.png,.webp` —— 用 accept 定位,图片不会交给视频那个框。
    imageFileInput: 'input[type="file"][accept*=".jpg"], input[type="file"][accept*="image"]',
    titleInput:
      'input[placeholder*="填写标题"], input[placeholder*="请输入标题"], input[placeholder*="标题"], textarea[placeholder*="标题"]', // i18n-ok
    //: 正文编辑器:真机是个 `<p data-placeholder="输入正文描述">`(contenteditable 在它身上),
    //: 所以它排第一;后面几条是历史形态的兜底。
    contentEditor:
      'p[data-placeholder*="输入正文描述"], div[contenteditable="true"], .ql-editor, [data-placeholder*="正文"], [aria-label*="正文"]', // i18n-ok
    submitButton:
      'xhs-publish-btn[is-publish="true"][submit-disabled="false"], .publish-page-publish-btn button',
    // Custom element whose host exposes enabled/loading state via attributes.
    // Recent Xiaohongshu builds do not expose an open shadow root, so submit is
    // triggered through the host node contract instead of coordinate clicks.
    submitHost: "xhs-publish-btn",
    // 「原创声明」:实测是 .original-wrapper 里的 input[type=checkbox],默认不勾。
    originalSwitch: ".original-wrapper input[type=checkbox]",
    //: 勾「原创声明」会**弹出权益说明弹窗**(真机 2026-10-23):「笔记完成原创声明后,将获得以下权益」
    //: + 一颗「声明原创」确认钮。不点掉它,后面打开可见性下拉时选项被它挡着 —— 于是「可见范围
    //: 没能设成 private」,整条发布中止。这是这次失败的真正原因。
    // 可见性(实测):`.permission-card-select` 是小红书自己的 d-select,**合成事件和可信点击都打不开它**,
    // 只有「聚焦 + 回车」能展开(那个 wrapper 带 tabindex="1")。展开后三档渲染成 .group-info .name。
    visibilityTrigger: ".permission-card-select",
    visibilityValue: ".permission-card-wrapper",
    visibilityOption: ".group-info .name",
    visibilityTexts: { public: ["公开可见"], friends: ["仅互关好友可见"], private: ["仅自己可见"] } as const, // i18n-ok
    submitText: "发布", // i18n-ok
    //: 图文任务等的是「正在上传图片」;两个都列上 —— 等错文案会白等到超时。
    uploadProgressTexts: ["正在上传视频", "视频上传中", "正在上传图片", "图片上传中", "上传中"], // i18n-ok
    //: 真机成功页(维护者截图):大字「发布成功」+ 小字「0 秒后将返回发布页」,几秒后自己回发布页。
    //: 所以文案先于跳转出现 —— 判定要**先看文案**,别等它把页面换掉之后再去猜。
    publishDoneTexts: ["发布成功", "发布完成", "笔记发布成功", "提交成功", "后将返回发布页"], // i18n-ok
    //: ---- 长文(写长文,2026-10-24 真机核对)----
    //: 直连 `?target=article` 到的是"长文列表"页(开始写作 / 导入链接 / 合集),点「开始写作」
    //: 才进编辑器:标题 `textarea[placeholder="输入标题"]`(≤64)、正文 tiptap、可选自定义封面、
    //: 右下「暂存离开 / 一键排版」。排版之后才有「下一步」→ 进到普通发布页。
    articleNewText: "开始写作", // i18n-ok
    articleTitle: 'textarea[placeholder="输入标题"]', // i18n-ok
    articleEditor: ".tiptap.ProseMirror[contenteditable='true'], .tiptap.ProseMirror",
    articleAddCoverText: "添加封面", // i18n-ok
    articleCustomCoverButton: "button.custom-cover-button",
    articleCoverConfirmText: "确定", // i18n-ok
    articleFormatText: "一键排版", // i18n-ok
    articleNextText: "下一步", // i18n-ok
    //: **发出去之后落在哪**:笔记详情、笔记管理、创作者首页的笔记列表。三种都算成功(平台改版时
    //: 它在这三处之间换)。此前只看文案,于是「发出去了但停在管理页」会被当成没确认(2026-10-23)。
    //: **`published=true`**(真机 2026-10-23):发完之后小红书回到创作页时,地址里带着这个参数
    //: (`?source=&published=true`)。它比"成功文案"可靠 —— 那行字只在屏幕上停一两秒,而地址不会骗人。
    publishDoneUrls: [/published=true/, /explore\//, /note-manager/, /\/new\/notes/, /discovery\/item/],
    loggedInTexts: ["发布笔记", "创作中心", "数据中心"], // i18n-ok
    isLoginUrl: (u: string): boolean => /\/login/.test(u),
    isPublishEditorUrl: (u: string): boolean => /\/publish\/publish|\/new\/publish/.test(u),
  },
  weixinChannels: {
    createUrl: resolvePlatform("weixin-channels").publishUrl,
    revealUploadText: "发表视频", // i18n-ok
    fileInput: 'input[type="file"]',
    descEditor: 'div.input-editor[contenteditable="true"], div.input-editor',
    shortTitleInput:
      'input[placeholder*="填写短标题"], input[placeholder*="短标题"], input.weui-desktop-form__input', // i18n-ok
    submitText: "发表", // i18n-ok
    uploadFailed: 'div.status-msg.error, .status-msg.error, [class*="error"]',
    publishDoneTexts: ["发表成功", "发布成功", "已发表", "审核中", "提交成功"], // i18n-ok
    adminVerifyText: "管理员本人验证", // i18n-ok
    noPermissionText: "你还不能发表视频", // i18n-ok
    // 「内容管理」不在这里:登录落地页底部的功能介绍卡片就叫「内容管理」,登录页上也搜得到。
    loggedInTexts: ["通知中心", "数据中心"], // i18n-ok
    // 登录页的「微信快捷登录」卡片(已在手机上登过、只差点一下确认)。它**不是已登录** —— 这时
    // 分区里没有助手的会话,点了确认才有。它不在 iframe 里,也不带 loginLanding 那几个类名。
    loggedOutTexts: ["微信快捷登录", "登录视频号助手", "使用其他头像、昵称或账号"], // i18n-ok
    // 已登录的助手页面都在 /platform/ 下。创作页标志只在这里算数(见 checkLogin)。
    isPlatformUrl: (u: string): boolean => /^https:\/\/channels\.weixin\.qq\.com\/platform\//.test(u),
    // QR lives in a CROSS-ORIGIN iframe, so detect the login landing container.
    loginLanding:
      '.login-view, .login-qrcode-wrap, .qrcode-wrap, iframe[src*="login-for-iframe"], iframe[src*="login"]',
    isLoginUrl: (u: string): boolean => /login/.test(u),
    isListUrl: (u: string): boolean => MANAGE_URL_PATTERNS.weixinChannels.test(u),
    //: ---- 图文(2026-10-24 真机核对)----
    //: 「发表动态」页:**整个表单在 `empty.html` 那个同源 iframe 里**(外层页面只有导航)。
    //: 标题 22 字、描述 1000 字、≤18 张图(单张 ≤20MB),按钮「发表」也在框架里。
    imageTextUrl: "https://channels.weixin.qq.com/platform/post/lifeCreate",
    imageTextFrame: 'iframe[src*="empty.html"]',
    imageTitleInput: 'input[placeholder*="填写标题"]', // i18n-ok
    imageDescEditor: 'div.input-editor[contenteditable], div.input-editor', // i18n-ok
    imageFileInput: 'input[type="file"][accept*="image"]',
    imageUploaded: '.post-upload-wrap img, .ant-upload-list-item img, [class*="upload-item"] img',
    imageTitleKey: "图文标题", // i18n-ok
  },
  /**
   * 微信公众号后台（mp.weixin.qq.com）。这一阶段只接浏览器池登录与登录态复检，不接发布。
   *
   * 登录成功判据参考开源实现（social-auto-upload、wechat-mp-archive、wechat-article-claw）：
   * - 登录后服务端把人送到 `/cgi-bin/home?...&token=<数字>`；token 是会话级参数，必须从**当前**
   *   后台 URL 读取，不能存成账号身份。
   * - 登录页路径包含 login / scanlogin / cgi-bin/loginpage，或停在根路径 `/`；二维码元素
   *   `.login__type__container__scan__qrcode` 是登录页的明确标志。
   * - 会话凭证是 `slave_sid` + `bizuin` / `data_bizuin` 这类 HttpOnly cookie；但 cookie 只能当
   *   正向补充，必须先通过 URL / 登录页判据，避免过期 cookie 把失效会话翻成已登录。
   */
  wechatOfficial: {
    homeUrl: resolvePlatform("wechat-official").publishUrl,
    cookieUrl: "https://mp.weixin.qq.com/",
    articleUrlBase: "https://mp.weixin.qq.com/cgi-bin/appmsg?t=media/appmsg_edit_v2&action=edit&isNew=1&type=77&createType=0&lang=zh_CN&token=",
    titleEditor:
      '.title-editor__input .ProseMirror[contenteditable="true"], #title-editor .ProseMirror[contenteditable="true"], .title-editor__input [contenteditable="true"], .title-editor__input .ProseMirror, #title-editor .ProseMirror',
    bodyEditor:
      '#ueditor_0 .ProseMirror[contenteditable="true"], .rich_media_content .ProseMirror[contenteditable="true"], .rich_media_content [contenteditable="true"], #ueditor_0 [contenteditable="true"], #ueditor_0[contenteditable="true"], .rich_media_content[contenteditable="true"], #ueditor_0 .ProseMirror, .rich_media_content .ProseMirror',
    digestInput: "#js_description",
    authorInput: "#author",
    saveDraftTexts: ["保存为草稿", "保存草稿", "保存"], // i18n-ok
    saveDoneUrls: [/[?&]appmsgid=\d+/],
    saveDoneTexts: ["保存成功", "草稿保存成功", "保存草稿成功", "已保存到草稿箱"], // i18n-ok
    saveFailTexts: ["保存失败", "标题不能为空", "正文不能为空", "内容不能为空"], // i18n-ok
    coverButtonCss: ".select-cover__btn.js_cover_btn_area, .js_cover_btn_area",
    coverMenuButtonCss: ".pop-opr__button.js_imagedialog",
    coverTriggerText: "拖拽或选择封面", // i18n-ok
    coverNextTexts: ["下一步"], // i18n-ok
    coverConfirmTexts: ["确定", "完成", "确认"], // i18n-ok
    inlineImageInput: 'input[type="file"][accept*="image"]',
    loginQr:
      '.login__type__container__scan__qrcode, img.login__type__container__scan__qrcode, .login__type__container__scan',
    accountMarker:
      ".weui-desktop-account__nickname, .account_nickname, #account_nickname, .weui-desktop-dropdown__button .weui-desktop-account__nickname",
    loggedOutTexts: [
      "微信扫码登录", // i18n-ok
      "扫码登录", // i18n-ok
      "请使用微信扫码登录", // i18n-ok
      "二维码已失效", // i18n-ok
      "二维码已过期", // i18n-ok
      "登录超时", // i18n-ok
      "登录已过期", // i18n-ok
      "请重新登录", // i18n-ok
    ],
    isPlatformUrl: (u: string): boolean => {
      try {
        return new URL(u).hostname.toLowerCase() === "mp.weixin.qq.com";
      } catch {
        return false;
      }
    },
    isLoginUrl: (u: string): boolean => {
      try {
        const parsed = new URL(u);
        if (parsed.hostname.toLowerCase() !== "mp.weixin.qq.com") return true;
        const path = parsed.pathname.toLowerCase();
        if (path === "" || path === "/") return true;
        return path.includes("login") || path.includes("scanlogin") || path.includes("cgi-bin/loginpage");
      } catch {
        return true;
      }
    },
    isBackendUrl: (u: string): boolean => {
      try {
        const parsed = new URL(u);
        return (
          parsed.hostname.toLowerCase() === "mp.weixin.qq.com" &&
          parsed.pathname.toLowerCase().startsWith("/cgi-bin/")
        );
      } catch {
        return false;
      }
    },
    hasSessionToken: (u: string): boolean => {
      try {
        const parsed = new URL(u);
        if (parsed.hostname.toLowerCase() !== "mp.weixin.qq.com") return false;
        if (!parsed.pathname.toLowerCase().startsWith("/cgi-bin/")) return false;
        if (parsed.pathname.toLowerCase().includes("login")) return false;
        const token = parsed.searchParams.get("token") ?? "";
        return /^\d{5,15}$/.test(token);
      } catch {
        return false;
      }
    },
  },
  bilibili: {
    uploadUrl: resolvePlatform("bilibili").publishUrl,
    manageUrl: resolvePlatform("bilibili").manageUrl,
    fileInput: 'input[type="file"]',
    titleInput:
      'input[placeholder*="标题"], textarea[placeholder*="标题"], input[maxlength="80"], input[maxlength="100"]', // i18n-ok
    descEditor:
      'textarea[placeholder*="简介"], textarea[placeholder*="描述"], div[contenteditable="true"], .ql-editor, .bcc-editor, .desc-textarea textarea', // i18n-ok
    tagInput:
      'input[placeholder*="标签"], input[placeholder*="tag"], input[placeholder*="Tag"], input[placeholder*="Enter"], input[placeholder*="回车"]', // i18n-ok
    statementInput: 'input[placeholder*="创作声明"]', // i18n-ok
    statementOptionText: "内容无需标注", // i18n-ok
    recommendedTag: ".tag-wrp .hot-tag-container, .tag-list .hot-tag-container",
    coverSelected: ".cover .cover-item, .cover .img-item-cover-selected",
    coverRecommendation: ".cover .img-item-cover",
    submitButton: ".submit-add",
    submitTexts: ["立即投稿", "投稿", "发布"], // i18n-ok
    //: 明确的失败原文(出现即失败):不用等满 15 分钟才报「未确认发布」。
    publishFailTexts: ["投稿失败", "提交失败", "发布失败", "标题重复"], // i18n-ok
    //: ---- 专栏(article)2026-10-24 真机核对 ----
    //: 编辑器整个在 `read-editor` 这个 iframe 里(同源):标题是 `textarea.title-input__inner`,
    //: 正文是 tiptap/ProseMirror 的 contenteditable,右边「发布设置」里有可见范围。
    //: 新建专栏的入口是 `/text/edit`(**不是** `/text/new-article`:那个地址只挂了 `read-draft`
    //: 框架、编辑器根本不挂载 —— 真机 2026-10-24 两扇页面逐一对过)。它会自行跳到 `new-edit`,
    //: 编辑器在 `read-editor` 框架里。
    articleUrl: "https://member.bilibili.com/platform/upload/text/edit",
    articleFrame: 'iframe[src*="read-editor"]',
    articleTitle: "textarea.title-input__inner",
    articleEditor: '.tiptap[contenteditable="true"], .ProseMirror[contenteditable="true"]',
    articleSettingsButton: "button.settings-button",
    articleCoverText: "自定义封面", // i18n-ok
    articleCoverUploadButton: ".select-cover .upload-button",
    articleCoverLocalUploadText: "本地上传", // i18n-ok
    articleCoverInput: 'input[type="file"][accept*=".jpg"], input[type="file"][accept*="image"], input[type="file"]',
    articleCoverConfirmText: "确定", // i18n-ok
    articleCoverReadyTexts: ["重新上传", "删除封面", "更换封面", "修改封面"], // i18n-ok
    articlePublishText: "发布", // i18n-ok
    articleDraftText: "保存为草稿", // i18n-ok
    articlePrivateText: "仅自己可见", // i18n-ok
    articleDoneTexts: ["发布成功", "投稿成功", "审核中", "专栏发布成功"], // i18n-ok
    loggedOutTexts: ["登录", "扫码登录", "密码登录", "短信登录"], // i18n-ok
    loggedInTexts: ["创作首页", "稿件管理", "内容管理", "投稿", "创作中心"], // i18n-ok
    uploadDoneTexts: ["上传完成", "上传成功", "视频上传完成", "上传完毕"], // i18n-ok
    uploadFailedTexts: ["上传失败", "上传出错", "重新上传"], // i18n-ok
    publishDoneTexts: ["投稿成功", "提交成功", "发布成功", "审核中", "稿件投递成功"], // i18n-ok
    isLoginUrl: (u: string): boolean => /passport\.bilibili\.com|\/login/.test(u),
    isManageUrl: (u: string): boolean => MANAGE_URL_PATTERNS.bilibili.test(u),
  },
  /**
   * TikTok。**界面语言跟账号走**(英文 / 中文 / 其它),所以能用结构就不用文案:
   * TikTok 站内大量使用 `data-e2e` 属性,实测登录页上就有 `login-title`、`tiktok-logo` 等 —— 它们
   * 比 "Log in to TikTok" 这种句子稳得多。文案只作为兜底,且中英各列一份。
   */
  tiktok: {
    //: 「用 Google 继续」是**第三方 OAuth**:Google 不给嵌入式 webview 做这件事,输完账号会跳到
    //: `accounts.google.com/v3/signin/rejected?app_domain=…www.tiktok.com&client_id=…`。
    //: 认出来,告诉人改用手机号 / 邮箱登录 —— 别让人对着 Google 那张拒绝页以为是我们坏了。
    thirdPartyGoogleBlocked: /accounts\.google\.com\/.*(rejected|denied)/,
    uploadUrl: resolvePlatform("tiktok").publishUrl,
    manageUrl: resolvePlatform("tiktok").manageUrl,
    fileInput: 'input[type="file"]',
    // 文案编辑器是 DraftJS,不是 <input>。
    captionEditor:
      '.public-DraftEditor-content[contenteditable="true"], div[contenteditable="true"][role="combobox"], div[contenteditable="true"]',
    postButton: '[data-e2e="post_video_button"], button[data-e2e="post_video_button"]',
    // 可见性(实测 DOM):容器带 data-e2e,里面是个 Select 的 combobox 按钮,默认值 Everyone。
    visibilityTrigger:
      '[data-e2e="video_visibility_container"] [role="combobox"], [data-e2e="video_visibility_container"] button',
    visibilityValue: '[data-e2e="video_visibility_container"]',
    // 下拉项:Select 组件的选项,中英各列一份(界面语言跟账号走)。
    visibilityOption: '[role="option"], .Select__item, li',
    // 可见性三档的选项文案(实测下拉里是 div[role=option].Select__item;界面语言跟账号走)。
    visibilityTexts: {
      private: ["Only you", "仅自己可见", "仅自己"], // i18n-ok
      friends: ["Friends", "好友"], // i18n-ok
      public: ["Everyone", "所有人"], // i18n-ok
    } as const,
    // 上传页会弹「是否开启自动内容检查」;它是个模态,挡住真实点击。**点取消**——不替用户改账号设置。
    dismissTexts: ["Cancel", "取消", "Got it", "知道了"], // i18n-ok
    postTexts: ["Post", "发布"], // i18n-ok
    //: 投稿页的两个档:视频 / 照片(照片档的地址是 `?tab=photo`)。
    photoTabText: "照片", // i18n-ok
    loggedOutMarks: '[data-e2e="login-title"], [data-e2e="channel-item"]',
    loggedOutTexts: ["Log in to TikTok", "Use QR code", "登录 TikTok", "扫码登录"], // i18n-ok
    loggedInTexts: ["Upload video", "Select video", "上传视频", "选择视频"], // i18n-ok
    uploadingTexts: ["Uploading", "上传中", "%"], // i18n-ok
    uploadFailedTexts: ["Upload failed", "上传失败", "Failed to upload"], // i18n-ok
    // **别放宽泛词。** 原先这里有 "posted" 和 "Manage your posts" —— 前者是内容列表的列名,后者是
    // 导航项,两者在**点发布之前**就在页面上,判定因此恒真(YouTube 那边的「已上传」栽过同一个跟头,
    // 表现是提交后几毫秒即"成功",而什么都还没发生)。只留发布完成后才会出现的完整说法。
    publishDoneTexts: ["Your video is being uploaded", "视频正在上传", "发布成功", "已发布", "Video posted"], // i18n-ok
    isLoginUrl: (u: string): boolean => /\/login|accounts\.tiktok\.com/.test(u),
    isManageUrl: (u: string): boolean => MANAGE_URL_PATTERNS.tiktok.test(u),
  },
  /**
   * YouTube Studio。**未登录会跳到 accounts.google.com** —— 这是最可靠的登录判据,实测过。
   *
   * Studio 是 Polymer 应用,节点大多带稳定 id(`#title-textarea`、`#next-button`…),
   * 这些 id 在公开的自动上传项目里长期有效,比文案稳。
   *
   * **可见性默认发为 Private**:自动上传一旦误发公开是收不回的。想公开由人到 YouTube 上改一次,
   * 代价远小于反过来。这一点也写进了后端的平台说明,用户在界面上看得到。
   */
  youtube: {
    //: **Google 会把内嵌浏览器挡在登录之外**:输完账号密码后跳到
    //: `accounts.google.com/v3/signin/rejected`,页面上写「此浏览器或应用可能不安全」(2026-10-23 真机)。
    //: 这不是我们能洗掉的指纹问题 —— Google 明确不为嵌入式 webview 提供网页登录。认出来,说清楚,
    //: 别让用户对着那张 Google 页面猜。
    embeddedLoginBlockedUrl: /accounts\.google\.com\/.*(rejected|denied)/,
    // /upload 会直接把 Studio 带进上传对话框,比先进 Studio 再点「创建」少两跳。
    uploadUrl: "https://www.youtube.com/upload",
    fileInput: 'input[type="file"]',
    titleBox: '#title-textarea #textbox, ytcp-social-suggestions-textbox[id="title-textarea"] #textbox',
    descBox: '#description-textarea #textbox, ytcp-social-suggestions-textbox[id="description-textarea"] #textbox',
    notMadeForKids: 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]',
    madeForKids: 'tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_MFK"]',
    nextButton: "#next-button",
    // 可见性三档:name 是 Studio 自己的枚举,比文案稳(界面语言跟账号走)。
    visibilityRadio: {
      private: 'tp-yt-paper-radio-button[name="PRIVATE"]',
      unlisted: 'tp-yt-paper-radio-button[name="UNLISTED"]',
      public: 'tp-yt-paper-radio-button[name="PUBLIC"]',
    } as const,
    privateRadio: 'tp-yt-paper-radio-button[name="PRIVATE"]',
    doneButton: "#done-button",
    closeDialog: "#close-button",
    // 「还在传」的痕迹。**只认上传那一段**,不含 Processing/处理中 —— 处理可以长达几十分钟,而
    // YouTube 允许在处理期间就把稿件发出去;把处理也算成"没传完"会让流程白等到超时。
    uploadProgressPattern: "Uploading|上传中|正在上传|\\d+%", // i18n-ok
    // 实测中文界面的真实文案(2026-08 抓的现场):**「检查完毕」不是「检查完成」**,而最强的一条是
    // 「已保存为私享视频」—— 草稿一落库就出现,正是"传完了"的意思。原先那份是照着英文猜的翻译,
    // 一条都没命中,于是判据只能靠超时收场。
    uploadDoneTexts: [
      "已保存为私享视频", "已保存为草稿", "上传完毕", "上传完成", "检查完毕", "检查完成", "处理完毕", "处理完成", // i18n-ok
      "Saved as private", "Saved as draft", "Upload complete", "Checks complete", "Processing complete",
    ],
    uploadFailedTexts: ["Upload failed", "上传失败", "Daily upload limit reached"], // i18n-ok
    // 「已上传」删掉:Studio 列表页上到处都是这两个字,留着等于判定恒真。只认发布完成对话框里
    // 那句完整的话。
    publishDoneTexts: ["视频已发布", "视频已上传", "Video published", "Video uploaded"], // i18n-ok
    loggedInTexts: ["YouTube Studio", "Channel dashboard", "创作者工作室", "频道数据"], // i18n-ok
    // 未登录时 Google 会把你送去登录页;这比找文案可靠得多。
    isLoginUrl: (u: string): boolean => /accounts\.google\.com|\/ServiceLogin|signin/.test(u),
    isManageUrl: (u: string): boolean => MANAGE_URL_PATTERNS.youtube.test(u),
  },
  /**
   * X(Twitter)。**结构优先**:x.com 全站组件都带 data-testid(它们自己的 web 测试在用,
   * 比类名稳 —— 类名是构建期哈希),界面语言跟账号走,所以文案只作兜底、中英各一份。
   *
   * 视频限制:≤2:20、≤512MB(超出时页面自己在上传后报错,waitResult 会等到超时而非常青)。
   * 境内需要可用的出站代理,和 TikTok/YouTube 同一类。
   */
  x: {
    uploadUrl: resolvePlatform("x").publishUrl,
    manageUrl: resolvePlatform("x").manageUrl,
    // 撰写组件的照片/视频按钮背后就是这一个 input,媒体类型由 accept 限定。
    fileInput: 'input[data-testid="fileInput"], input[type="file"]',
    textEditor: '[data-testid="tweetTextarea_0"][contenteditable="true"], div[contenteditable="true"][data-testid]',
    postButton: 'button[data-testid="tweetButton"]',
    // 媒体缩略图容器:出现 = 接住了;里面的 progressbar 消失 = 处理完。
    attachments: '[data-testid="attachments"]',
    uploadProgress: '[data-testid="attachments"] [role="progressbar"]',
    // 首访/久未登录会挂 onboarding、换语言等模态,挡真实点击 —— 逐条试关。
    dismissTexts: ["Got it", "知道了", "Continue", "继续", "Not now", "暂不", "Skip for now", "暂时跳过", "Maybe later", "稍后"], // i18n-ok
    postTexts: ["Post", "发布", "发帖"], // i18n-ok
    //: ---- 长文(Articles,2026-10-24 真机核对)----
    //: 入口是 `x.com/compose/articles` 的列表页,点「Write」才**新建一篇草稿**并跳到
    //: `/compose/articles/edit/<id>`;编辑器里:标题 `textarea[placeholder="Add a title"]`(≤100)、
    //: 正文 DraftJS contenteditable、封面走一个 file input;右上「Publish」。
    articleListUrl: "https://x.com/compose/articles",
    articleWriteText: "Write", // i18n-ok
    articleTitle: 'textarea[placeholder="Add a title"]', // i18n-ok
    articleEditor: ".public-DraftEditor-content[contenteditable='true'], .public-DraftEditor-content",
    articleCoverAddButton:
      '[aria-label="Add photos or video"], [aria-label="添加照片或视频"], [aria-label="写真や動画を追加"], [aria-label="사진 또는 동영상 추가"]', // i18n-ok
    articleCoverInput: 'input[data-testid="fileInput"], input[type="file"][accept*="image"]',
    articleCoverApplyButton: '[data-testid="applyButton"]',
    articleCoverDialog: '[role="dialog"][aria-modal="true"]',
    articleCoverImage: '[data-testid="articleCoverImage"], [data-testid="articleCover"] img',
    articlePublishText: "Publish", // i18n-ok
    articleEditUrl: /\/compose\/articles\/edit\//,
    articleDoneTexts: ["Your article has been published", "Article published", "Your Article is live"], // i18n-ok
    // 未登录:左边栏是「登录」而不是账号头像切换钮;登录流程也会把人直接送到 /i/flow/login。
    loggedOutMarks: '[data-testid="loginButton"], a[href="/i/flow/login"]',
    loggedOutTexts: ["Sign in to X", "登录 X", "Join X", "加入 X", "Create your account", "创建你的账号"], // i18n-ok
    loggedInTexts: ["For You", "推荐", "Following", "正在关注", "Home", "主页", "What is happening?!", "有什么新鲜事?"], // i18n-ok
    uploadFailedTexts: ["Your video could not be uploaded", "视频无法上传", "Video is too long", "视频过长", "Upload failed", "上传失败", "could not be processed", "Incompatible video codecs", "无法处理", "不兼容的视频编解码器"], // i18n-ok
    // 「已发送」toast;中英文面各一份。组件消失(发帖框卸载)是另一条更强的判据,见适配器。
    publishDoneTexts: ["Your post was sent", "帖子已发送", "已发布", "Post successful", "发布成功"], // i18n-ok
    isLoginUrl: (u: string): boolean => /\/i\/flow\/login|\/login/.test(u),
    isManageUrl: (u: string): boolean => MANAGE_URL_PATTERNS.x.test(u),
  },
} as const;
