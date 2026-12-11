/**
 * MosaelCloud 的客户端 + 服务端取数封装。
 *
 * **浏览器只打同源的 `/api/cloud/v1/*`** —— 生产由 Caddy 把这个前缀转给 cloud 服务,本地开发由
 * `next.config.ts` 的 rewrite 转给 `CLOUD_API_URL`。同源有两个直接好处:会话 cookie 是第一方的,
 * 不需要 CORS + `SameSite=None`;云端那侧的 Origin 校验认的就是官网自己的地址。
 *
 * 会话 token 由服务端放在 HttpOnly cookie 里,**客户端拿不到、也不该拿**。所以浏览器这一侧没有
 * localStorage、没有 Authorization 头 —— 只有 `fetch` 默认带着的同源 cookie。
 *
 * 服务端渲染时不能靠浏览器的 cookie jar:调 `cloudForServer({ baseUrl, cookie })` 拿一个
 * 「显式把 cookie 头带上、直连 Cloud 内网地址」的客户端。**仍然是同一个 request 实现**,
 * 没有第二套 fetch。
 */

export const CLOUD_API = "/api/cloud/v1";

/**
 * 公开身份三列,**没有 email** —— 公开响应里本来就不带它。
 *
 * `official` 是官方账号的公开徽章(只有部署脚本会写 true),分享卡片用它标「官方」;
 * 它不参与身份校验,也不改变任何读接口的可见范围。
 */
export type CloudIdentity = {
  display_name: string | null;
  handle: string | null;
  avatar_seed: string | null;
  official?: boolean;
};

export type CloudUser = {
  id: string;
  email: string | null;
  email_verified_at: string | null;
  phone: string | null;
  phone_verified_at: string | null;
  created_at: string;
  display_name?: string | null;
  handle?: string | null;
  avatar_seed?: string | null;
  /** 是否已经设过密码;验证码登录新建的账号为 false。 */
  has_password?: boolean;
  /** 本人角色；只有 `role=admin` 能进入 MosaelCloud 管理端。 */
  role?: "member" | "admin";
  /** 是否开启了 TOTP 双因素(由本人 /me 返回,不进入公开身份)。 */
  mfa_enabled?: boolean;
};

export type CloudLoginResult = { user: CloudUser } | { mfa_required: true; ticket: string; methods: string[] };

export function isMfaChallenge(value: CloudLoginResult): value is { mfa_required: true; ticket: string; methods: string[] } {
  return "mfa_required" in value && value.mfa_required === true;
}

export type CloudMfaStatus = { available: boolean; enabled: boolean; has_password: boolean; recovery_codes_remaining: number };
export type CloudMfaSetup = { secret: string; otpauth_uri: string };

export type CloudMessage = { en: string; zh: string };

/** 分享类型。`plugin` 和插件市场里的静态条目是同一件东西。 */
export type CloudShareKind = "workflow" | "board" | "plugin";

/** 分享标题 / 简介的语言。云端只认这两种;`POST /shares` 必填。 */
export type CloudShareLocale = "zh-CN" | "en-US";

/**
 * 站点语言 → 云端分享语言。
 *
 * 路由段是短码(`/en` `/zh`),云端存的是 BCP 47(`en-US` / `zh-CN`);列表取数必须显式带
 * 后者 —— 不传的话云端两种都返回,英文站就会看到中文分享。
 */
export function cloudLocale(locale: "en" | "zh"): CloudShareLocale {
  return locale === "zh" ? "zh-CN" : "en-US";
}

export type CloudShareStats = {
  downloads: number;
  likes: number;
  favorites: number;
  comments: number;
};

export type CloudShare = {
  id: string;
  /**
   * 官方内容的稳定标识(来自 seed bundle 的 slug);**用户分享是 null**。
   *
   * 官网用它把云端分享对回静态详情页:`/plugins/<slug>` / `/workflows/<slug>` 已经有了,
   * 列表里就不再重复渲染一张分享卡片。
   */
  slug: string | null;
  kind: CloudShareKind;
  /** 这一行标题 / 简介的语言,不是 payload 的语言。 */
  locale: CloudShareLocale;
  title: string;
  summary: string | null;
  bytes: number;
  license: string | null;
  created_at: string;
  author: CloudIdentity;
  stats: CloudShareStats;
  liked_by_me: boolean;
  favorited_by_me: boolean;
};

/** 一件分享都没有时的统计。**全 0 是真实结果**,不是占位符。 */
export const ZERO_SHARE_STATS: CloudShareStats = {
  downloads: 0,
  likes: 0,
  favorites: 0,
  comments: 0,
};

/**
 * 把若干条分享的 `stats` 加起来。
 *
 * 「我的」控制台概览上的五个数字只有这一个来源:云端在 `/users/{handle}/shares` 里已经算好
 * 每条分享的下载 / 点赞 / 收藏 / 评论,这里只是求和 —— 不另开统计接口、不猜、不补 0。
 * 纯函数:浏览器、服务端和 node 测试跑的是同一份逻辑。
 */
export function sumShareStats(shares: ReadonlyArray<Pick<CloudShare, "stats">>): CloudShareStats {
  const total: CloudShareStats = { ...ZERO_SHARE_STATS };
  for (const share of shares) {
    total.downloads += Number(share.stats?.downloads) || 0;
    total.likes += Number(share.stats?.likes) || 0;
    total.favorites += Number(share.stats?.favorites) || 0;
    total.comments += Number(share.stats?.comments) || 0;
  }
  return total;
}

export type CloudSharePage = { items: CloudShare[]; next_cursor: string | null };

export type CloudComment = {
  id: string;
  share_id: string;
  body: string;
  created_at: string;
  author: CloudIdentity;
};

export type CloudCommentPage = { items: CloudComment[]; next_cursor: string | null };

/** 通知的三种来由。 */
export type CloudNotificationKind = "like" | "favorite" | "comment";

/** 被通知的那条分享 —— 只够画一行,详情要点进去。 */
export type CloudNotificationShare = { id: string; title: string; kind: CloudShareKind };

/**
 * 一条通知。`actor` 就是公开身份三列(`CloudIdentity`),**没有 email**。
 *
 * `comment_preview` 只在 `kind === "comment"` 时出现,是后端按字符截断的**纯文本**,
 * 不是 markdown —— 前端原样当文字渲染。
 */
export type CloudNotification = {
  id: string;
  kind: CloudNotificationKind;
  read_at: string | null;
  created_at: string;
  actor: CloudIdentity;
  share: CloudNotificationShare;
  comment_preview?: string;
};

export type CloudNotificationPage = {
  items: CloudNotification[];
  next_cursor: string | null;
  /** **未读总数**,不是本页未读数。 */
  unread: number;
};

/**
 * 顶栏角标上的数字:0 条未读不显示(`null`),超过 99 收成 `99+`。
 *
 * 纯函数放这里,顶栏和 node 测试跑的是同一份;不在组件里另写一遍取整 / 截断。
 */
export function formatUnreadBadge(count: number): string | null {
  const value = Number.isFinite(count) ? Math.max(0, Math.floor(count)) : 0;
  if (value === 0) return null;
  return value > 99 ? "99+" : String(value);
}

export type CloudNotificationQuery = { limit?: number; cursor?: string };

export type CloudShareInput = {
  kind: CloudShareKind;
  /** 发布时"自己的语言"由当前语言段明确声明;云端缺这个字段会回 422。 */
  locale: CloudShareLocale;
  title: string;
  summary?: string;
  payload: unknown;
  license?: string;
};

export type CloudShareQuery = {
  q?: string;
  kind?: string;
  /** 省略 = 云端两种语言都返回。按语言取数时**必须**带上。 */
  locale?: CloudShareLocale;
  sort?: string;
  limit?: number;
  cursor?: string;
};

const NETWORK_MESSAGE: CloudMessage = {
  en: "Can't reach MosaelCloud. Check your connection and try again.",
  zh: "连不上 MosaelCloud，请检查网络后重试。",
};

const FALLBACK_MESSAGE: CloudMessage = {
  en: "That didn't work. Try again.",
  zh: "操作没有完成，请重试。",
};

/** 云端的一次拒绝。`message` 是中英两份,页面按当前语言挑。 */
export class CloudApiError extends Error {
  // 用显式字段而不是构造器参数属性:Node 的 type-stripping 测试要直接 import 这个模块,
  // 参数属性属于"需要编译"的 TS 语法,strip-only 模式会拒绝。
  readonly code: string;
  readonly messages: CloudMessage;
  readonly status: number;

  constructor(code: string, messages: CloudMessage, status: number) {
    super(messages.en);
    this.name = "CloudApiError";
    this.code = code;
    this.messages = messages;
    this.status = status;
  }

  text(locale: "en" | "zh"): string {
    return this.messages[locale] || this.messages.en;
  }
}

function messageOf(value: unknown): CloudMessage {
  if (value && typeof value === "object" && "en" in value && "zh" in value) {
    const found = value as { en?: unknown; zh?: unknown };
    if (typeof found.en === "string" && typeof found.zh === "string") {
      return { en: found.en, zh: found.zh };
    }
  }
  return FALLBACK_MESSAGE;
}

/**
 * 一次请求的落点。浏览器不传 `context`(同源、带 cookie);服务端传 `baseUrl` + `cookie`
 * —— 直连 Cloud,不走公网回环。
 */
type RequestContext = { baseUrl?: string; cookie?: string };

function apiBase(context: RequestContext): string {
  if (!context.baseUrl) return CLOUD_API;
  return `${context.baseUrl.replace(/\/+$/, "")}${CLOUD_API}`;
}

async function request<T>(path: string, init: RequestInit = {}, context: RequestContext = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body) headers.set("Content-Type", "application/json");
  if (context.cookie) headers.set("cookie", context.cookie);

  let response: Response;
  try {
    response = await fetch(`${apiBase(context)}${path}`, {
      ...init,
      // 同源请求本来就带 cookie;写出来是让"会话在 cookie 里"这件事在调用处可见。
      // 服务端那条腿把 cookie 显式放进请求头,Node 的 fetch 不理会 credentials(浏览器概念)。
      credentials: "same-origin",
      cache: "no-store",
      headers,
    });
  } catch {
    throw new CloudApiError("network_error", NETWORK_MESSAGE, 0);
  }

  const body = (await response.json().catch(() => ({}))) as Record<string, unknown>;
  if (!response.ok) {
    throw new CloudApiError(
      typeof body.error === "string" ? body.error : "request_failed",
      messageOf(body.message),
      response.status,
    );
  }
  return body as T;
}

function queryString(query: CloudShareQuery): string {
  const search = new URLSearchParams();
  if (query.q) search.set("q", query.q);
  if (query.kind) search.set("kind", query.kind);
  if (query.locale) search.set("locale", query.locale);
  if (query.sort) search.set("sort", query.sort);
  if (query.limit) search.set("limit", String(query.limit));
  if (query.cursor) search.set("cursor", query.cursor);
  const value = search.toString();
  return value ? `?${value}` : "";
}

/**
 * 同一个客户端的两条腿:账号(登录 / 会话)与社区(分享 / 互动)。
 *
 * 工厂而不是两份对象:服务端只是换一个 `baseUrl` / `cookie` 的来源,方法名、类型和错误语义
 * 必须完全一致,否则「浏览器能点、首屏渲染却挂」这种错会藏在两套代码的缝里。
 */
function createClient(context: RequestContext = {}) {
  return {
    account: {
      /** 哪些第三方登录已配置。官网只渲染 true 的那几颗按钮。 */
      oauthProviders(): Promise<{ providers: { github: boolean; google: boolean } }> {
        return request("/oauth/providers", {}, context);
      },
      sendSignupCode(email: string): Promise<{ sent: boolean }> {
        return request("/signup/code", { method: "POST", body: JSON.stringify({ email }) }, context);
      },
      signup(email: string, code: string, password: string): Promise<{ user: CloudUser }> {
        return request("/signup", { method: "POST", body: JSON.stringify({ email, code, password }) }, context);
      },
      login(email: string, password: string): Promise<CloudLoginResult> {
        return request("/login", { method: "POST", body: JSON.stringify({ email, password }) }, context);
      },
      loginWithPhone(phone: string, password: string): Promise<CloudLoginResult> {
        return request("/login/phone", { method: "POST", body: JSON.stringify({ phone, password }) }, context);
      },
      sendLoginCode(email: string): Promise<{ sent: boolean }> {
        return request("/login/code", { method: "POST", body: JSON.stringify({ email }) }, context);
      },
      loginWithCode(email: string, code: string): Promise<CloudLoginResult> {
        return request("/login/code/verify", { method: "POST", body: JSON.stringify({ email, code }) }, context);
      },
      sendLoginSmsCode(phone: string): Promise<{ sent: boolean }> {
        return request("/login/sms/code", { method: "POST", body: JSON.stringify({ phone }) }, context);
      },
      loginWithSms(phone: string, code: string): Promise<CloudLoginResult> {
        return request("/login/sms/verify", { method: "POST", body: JSON.stringify({ phone, code }) }, context);
      },
      logout(): Promise<void> {
        return request("/logout", { method: "POST" }, context);
      },
      me(): Promise<{ user: CloudUser }> {
        return request("/me", {}, context);
      },
      /** 第二因素换会话;ticket 由登录响应给出。 */
      verifyMfa(ticket: string, code: string): Promise<{ user: CloudUser }> {
        return request("/mfa/verify", { method: "POST", body: JSON.stringify({ ticket, code }) }, context);
      },
      mfaStatus(): Promise<CloudMfaStatus> {
        return request("/mfa", {}, context);
      },
      setupMfa(currentPassword: string): Promise<CloudMfaSetup> {
        return request(
          "/mfa/setup",
          { method: "POST", body: JSON.stringify({ current_password: currentPassword }) },
          context,
        );
      },
      enableMfa(code: string): Promise<{ enabled: true; recovery_codes: string[] }> {
        return request("/mfa/enable", { method: "POST", body: JSON.stringify({ code }) }, context);
      },
      disableMfa(code: string): Promise<{ enabled: false }> {
        return request("/mfa/disable", { method: "POST", body: JSON.stringify({ code }) }, context);
      },
      regenerateMfaRecoveryCodes(code: string): Promise<{ recovery_codes: string[] }> {
        return request("/mfa/recovery-codes", { method: "POST", body: JSON.stringify({ code }) }, context);
      },
      /** 设置 / 修改密码。已有密码必须给当前密码,否则只给新密码。 */
      changePassword(currentPassword: string, newPassword: string): Promise<{ user: CloudUser }> {
        return request(
          "/me/password",
          {
            method: "POST",
            body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
          },
          context,
        );
      },
      deleteAccount(): Promise<void> {
        return request("/me", { method: "DELETE" }, context);
      },
    },
    profile: {
      /** 公开主页的公开身份;短名不存在时 404。 */
      byHandle(handle: string): Promise<{ user: CloudIdentity }> {
        return request(`/users/${encodeURIComponent(handle)}`, {}, context);
      },
      /** `PUT /me`:第一次设置昵称 / 短名时用。 */
      update(patch: { display_name?: string; handle?: string }): Promise<{ user: CloudUser }> {
        return request("/me", { method: "PUT", body: JSON.stringify(patch) }, context);
      },
    },
    shares: {
      list(query: CloudShareQuery = {}): Promise<CloudSharePage> {
        return request(`/shares${queryString(query)}`, {}, context);
      },
      get(id: string): Promise<CloudShare> {
        return request(`/shares/${encodeURIComponent(id)}`, {}, context);
      },
      /** 下载:**只有这里**把工程文件取出来,并且让 downloads +1。 */
      download(id: string): Promise<{ payload: unknown }> {
        return request(`/shares/${encodeURIComponent(id)}/download`, { method: "POST" }, context);
      },
      create(input: CloudShareInput): Promise<{ share: CloudShare }> {
        return request("/shares", { method: "POST", body: JSON.stringify(input) }, context);
      },
      remove(id: string): Promise<void> {
        return request(`/shares/${encodeURIComponent(id)}`, { method: "DELETE" }, context);
      },
      like(id: string, liked: boolean): Promise<void> {
        return request(`/shares/${encodeURIComponent(id)}/like`, { method: liked ? "POST" : "DELETE" }, context);
      },
      favorite(id: string, favorited: boolean): Promise<void> {
        return request(`/shares/${encodeURIComponent(id)}/favorite`, {
          method: favorited ? "POST" : "DELETE",
        }, context);
      },
      comments(id: string, query: { limit?: number; cursor?: string } = {}): Promise<CloudCommentPage> {
        const search = new URLSearchParams();
        if (query.limit) search.set("limit", String(query.limit));
        if (query.cursor) search.set("cursor", query.cursor);
        const suffix = search.toString();
        return request(`/shares/${encodeURIComponent(id)}/comments${suffix ? `?${suffix}` : ""}`, {}, context);
      },
      createComment(id: string, body: string): Promise<{ comment: CloudComment }> {
        return request(`/shares/${encodeURIComponent(id)}/comments`, {
          method: "POST",
          body: JSON.stringify({ body }),
        }, context);
      },
      deleteComment(id: string, commentId: string): Promise<void> {
        return request(
          `/shares/${encodeURIComponent(id)}/comments/${encodeURIComponent(commentId)}`,
          { method: "DELETE" },
          context,
        );
      },
      byUser(handle: string, query: { limit?: number; cursor?: string } = {}): Promise<CloudSharePage> {
        const search = new URLSearchParams();
        if (query.limit) search.set("limit", String(query.limit));
        if (query.cursor) search.set("cursor", query.cursor);
        const suffix = search.toString();
        return request(`/users/${encodeURIComponent(handle)}/shares${suffix ? `?${suffix}` : ""}`, {}, context);
      },
    },
    notifications: {
      /** 本人的通知,新序在前;`unread` 是未读**总数**,不是本页条数。 */
      list(query: CloudNotificationQuery = {}): Promise<CloudNotificationPage> {
        const search = new URLSearchParams();
        if (query.limit) search.set("limit", String(query.limit));
        if (query.cursor) search.set("cursor", query.cursor);
        const suffix = search.toString();
        return request(`/notifications${suffix ? `?${suffix}` : ""}`, {}, context);
      },
      /** 顶栏角标只需要这个数字。 */
      unreadCount(): Promise<{ count: number }> {
        return request("/notifications/unread-count", {}, context);
      },
      /**
       * 标记已读。**不传 `ids` = 全部标已读**;`ids: []` = 一条都不标。
       *
       * 所以「全部」这条路径必须真的不带 body —— 传 `{}` 也好(后端把 `ids` 当 None),
       * 但传 `[]` 是另一件事。
       */
      markRead(ids?: string[]): Promise<{ marked: number; unread: number }> {
        return request(
          "/notifications/read",
          ids === undefined ? { method: "POST" } : { method: "POST", body: JSON.stringify({ ids }) },
          context,
        );
      },
    },
  };
}

const browser = createClient();

export const cloudAccount = browser.account;
export const cloudProfile = browser.profile;
export const cloudShares = browser.shares;
export const cloudNotifications = browser.notifications;

/**
 * 服务端渲染用的客户端。
 *
 * 只给 server component 用:显式带 cookie(而不是浏览器自动带),并直连 `CLOUD_API_URL`
 * 指的内网地址。**不要在客户端组件里调用它** —— 那会把服务端地址带进浏览器包。
 */
export function cloudForServer(options: { baseUrl: string; cookie?: string }): ReturnType<typeof createClient> {
  return createClient(options);
}

// ---------------------------------------------------------------- 管理端

export type AdminOverview = {
  users: number;
  admins: number;
  subscriptions: number;
  models: number;
  providers: number;
  channels: number;
  orders: number;
};

export type AdminUsersPage = {
  users: AdminUser[];
  total: number;
  page: number;
  page_size: number;
};

export type AdminUsersQuery = {
  q: string;
  page: number;
  pageSize: number;
  role: string;
  accountKind: string;
  official: string;
  banned: string;
};

export type AdminUser = {
  id: string;
  email: string | null;
  phone: string | null;
  handle: string | null;
  display_name: string | null;
  role: "member" | "admin";
  official: boolean;
  /** `test` 是审核 / 演示用的专用账号:能登录使用，不能在社区发布、评论，不能下单。 */
  account_kind: "standard" | "test";
  banned: boolean;
  ban_reason: string;
  has_password: boolean;
  mfa_enabled: boolean;
  created_at: string;
  email_verified_at: string | null;
  phone_verified_at: string | null;
  last_login_at?: string | null;
  active_sessions?: number;
  devices?: number;
  orders_paid?: number;
  paid_cents?: number;
  usage_30d?: { calls: number; charged: number };
  credits: number;
  subscription: {
    plan: string | null;
    name: string | null;
    period: "month" | "quarter" | "year" | null;
    ends_at: string | null;
    next_grant_at: string | null;
  } | null;
  groups?: { id: string; name: string; description: string }[];
  credit_batches?: { remaining: number; source: string; expires_at: string }[];
  subscriptions?: { id: string; plan: string | null; status: string; started_at: string; ends_at: string }[];
  orders?: {
    id: string;
    status: string;
    plan: { slug: string; name: string; period: string } | null;
    amount_cents: number;
    currency: string;
    channel: string;
    created_at: string;
  }[];
  identities?: { provider: string; created_at: string }[];
  devices_detail?: { id: string; name: string; created_at: string; last_used_at: string | null }[];
  sessions_detail?: { created_at: string; expires_at: string }[];
};

export type AdminModel = {
  id: string;
  label: string;
  display_label: string;
  interaction: string;
  capability: Record<string, unknown>;
  max_output_tokens: number;
  enabled: boolean;
  sort_order: number;
  current_price: { components: Record<string, number>; effective_from: string } | null;
  channel_count: number;
  active_channel_count: number;
  listed: boolean;
  not_listed_reasons: string[];
};

export type AdminProvider = {
  id: string;
  name: string;
  adapter: string;
  config: Record<string, unknown>;
  base_url: string;
  enabled: boolean;
  note: string;
  has_api_key: boolean;
};

/** 后台编辑 ComfyUI 工作流时的预览(ADR 0116):这张图交出什么,桌面端会看到哪些参数(生成参数描述符)。 */
export type AdminWorkflowPreview = {
  kind: "image" | "video" | "audio";
  node_count: number;
  output: string;
  parameters: Record<string, unknown> & { parameter_keys: string[] };
};

export type AdminChannel = {
  id: string;
  model_id: string;
  model_label: string;
  provider_id: string;
  provider_name: string;
  provider_enabled: boolean;
  base_url: string;
  upstream_model: string;
  priority: number;
  enabled: boolean;
  cooldown_until: string | null;
  created_at: string;
  note: string;
  has_api_key: boolean;
};

export type AdminIpBan = {
  ip: string;
  reason: string;
  created_at: string;
};

export type AdminGroup = {
  id: string;
  name: string;
  description: string;
  member_count: number;
  created_at: string;
  updated_at: string;
};

export type AdminGroupMember = {
  id: string;
  email: string | null;
  phone: string | null;
  display_name: string | null;
  handle: string | null;
};

export type AdminSmsTemplate = {
  id: string;
  name: string;
  template_id: string;
  note: string;
  parameter_count: number;
  enabled: boolean;
  created_at: string;
  updated_at: string;
};

export type AdminSmsTemplates = {
  templates: AdminSmsTemplate[];
  credentials_configured: boolean;
  delivery_callback_url: string | null;
};

export type AdminBroadcast = {
  id: string;
  channel: "email" | "sms";
  subject: string;
  body: string;
  status: "queued" | "running" | "completed" | "partial" | "failed";
  total: number;
  sent: number;
  delivered: number;
  delivery_failed: number;
  failed: number;
  skipped: number;
  note: string;
  audience: { user_ids?: string[]; group_ids?: string[] };
  sms_template_id?: string | null;
  sms_template_name?: string;
  sms_template_external_id?: string;
  sms_template_parameter_count?: number;
  sms_parameters?: string[];
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  recipients?: {
    id: string;
    user_id: string | null;
    target: string;
    status: "pending" | "sent" | "failed" | "skipped";
    error: string;
    sent_at: string | null;
    provider_message_id: string;
    delivery_status: "pending" | "delivered" | "failed" | "unknown";
    delivery_error: string;
    delivered_at: string | null;
  }[];
};

export type AdminPlan = {
  slug: string;
  name: string;
  period: "month" | "quarter" | "year";
  monthly_credits: number;
  credit_ttl_days: number;
  on_sale: boolean;
  price_cents: number | null;
  currency: string;
  active_subscriptions: number;
};

export type AdminOrder = {
  id: string;
  status: string;
  plan: { slug: string; name: string; period: string } | null;
  amount_cents: number;
  currency: string;
  channel: string;
  created_at: string;
  paid_at: string | null;
  user: { email: string | null; handle: string | null } | null;
};

export type AdminUsage = {
  days: number;
  totals: { calls: number; charged: number; input_tokens: number; output_tokens: number };
  by_day: { date: string; calls: number; charged: number }[];
  by_model: { model_id: string; label: string; calls: number; charged: number }[];
  by_user: {
    user_id: string;
    email: string | null;
    handle: string | null;
    calls: number;
    charged: number;
    input_tokens: number;
    output_tokens: number;
  }[];
};

export type AdminUsageCall = {
  id: string;
  created_at: string;
  user_id: string;
  user_email: string | null;
  user_handle: string | null;
  model_id: string;
  model_label: string;
  provider_name: string | null;
  status: "reserved" | "settled" | "released";
  charged: number;
  input_tokens: number;
  output_tokens: number;
  usage_reported: boolean;
  finished_at: string | null;
  duration_seconds: number | null;
  queue: { state: "pending" | "running" | null; position: number | null; length: number | null } | null;
};

export type AdminUsageCallsPage = {
  days: number;
  page: number;
  page_size: number;
  total: number;
  items: AdminUsageCall[];
};

export type AdminAnalytics = {
  days: number;
  from: string;
  to: string;
  totals: { calls: number; charged: number; signups: number; orders: number; revenue_cents: number };
  calls: { date: string; calls: number; charged: number }[];
  signups: { date: string; count: number }[];
  revenue: { date: string; orders: number; amount_cents: number }[];
  models: { model_id: string; label: string; calls: number; charged: number }[];
};

export type AdminAudit = {
  id: string;
  actor_email: string;
  action: string;
  target_type: string;
  target_id: string;
  detail: Record<string, unknown>;
  created_at: string;
};

export type AdminChannelTest = {
  ok: boolean;
  status: number;
  detail?: string;
  retryable?: boolean;
  latency_ms: number;
  upstream_model?: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
  models_count?: number | null;
};

export type AdminUpstreamModel = {
  id: string;
  label: string;
  context_length: number | null;
  max_output_tokens: number | null;
  modalities: Record<string, unknown> | null;
  tool_call: boolean;
  reasoning: boolean;
  pricing: { prompt: string | null; completion: string | null };
  suggested_input: number;
  suggested_output: number;
  imported: boolean;
  model_id: string | null;
  current_input: number | null;
  current_output: number | null;
};

export type AdminImportModel = {
  id: string;
  label: string;
  max_output_tokens?: number | null;
  token_input: number;
  token_output: number;
};

export type AdminModelInput = {
  label: string;
  interaction: "stream" | "job";
  capability: Record<string, unknown>;
  max_output_tokens?: number;
  sort_order: number;
  enabled: boolean;
};

export const cloudAdmin = {
  overview: () => request<AdminOverview>("/admin/overview"),
  audit: () => request<{ events: AdminAudit[] }>("/admin/audit"),
  orders: () => request<{ orders: AdminOrder[] }>("/admin/orders"),
  usage: (days = 7) => request<AdminUsage>(`/admin/usage?days=${days}`),
  usageCalls: (params: {
    days: number;
    page: number;
    pageSize: number;
    query: string;
    status: string;
    providerId: string;
    modelId: string;
  }) => {
    const search = new URLSearchParams({
      days: String(params.days),
      page: String(params.page),
      page_size: String(params.pageSize),
    });
    if (params.query.trim()) search.set("q", params.query.trim());
    if (params.status) search.set("status", params.status);
    if (params.providerId) search.set("provider_id", params.providerId);
    if (params.modelId) search.set("model_id", params.modelId);
    return request<AdminUsageCallsPage>(`/admin/usage/calls?${search.toString()}`);
  },
  analytics: (days = 30) => request<AdminAnalytics>(`/admin/analytics?days=${days}`),
  users: (params: AdminUsersQuery) => {
    const search = new URLSearchParams({
      q: params.q,
      page: String(params.page),
      page_size: String(params.pageSize),
    });
    if (params.role) search.set("role", params.role);
    if (params.accountKind) search.set("account_kind", params.accountKind);
    if (params.official) search.set("official", params.official);
    if (params.banned) search.set("banned", params.banned);
    return request<AdminUsersPage>(`/admin/users?${search.toString()}`);
  },
  user: (id: string) => request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}`),
  setUserGroups: (id: string, groupIds: string[]) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/groups`, {
      method: "PUT",
      body: JSON.stringify({ group_ids: groupIds }),
    }),
  updateUser: (id: string, body: { display_name?: string; handle?: string }) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteUser: (id: string) =>
    request<void>(`/admin/users/${encodeURIComponent(id)}`, { method: "DELETE" }),
  banUser: (id: string, reason: string) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/ban`, {
      method: "POST",
      body: JSON.stringify({ reason }),
    }),
  unbanUser: (id: string) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/unban`, { method: "POST" }),
  resetPassword: (id: string) =>
    request<{ temporary_password: string }>(`/admin/users/${encodeURIComponent(id)}/reset-password`, {
      method: "POST",
    }),
  revokeSessions: (id: string) =>
    request<void>(`/admin/users/${encodeURIComponent(id)}/sessions`, { method: "DELETE" }),
  revokeDevices: (id: string) =>
    request<void>(`/admin/users/${encodeURIComponent(id)}/devices`, { method: "DELETE" }),
  revokeDevice: (id: string, deviceId: string) =>
    request<void>(`/admin/users/${encodeURIComponent(id)}/devices/${encodeURIComponent(deviceId)}`, { method: "DELETE" }),
  setRole: (id: string, role: "member" | "admin") =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/role`, {
      method: "POST",
      body: JSON.stringify({ role }),
    }),
  setAccountKind: (id: string, accountKind: AdminUser["account_kind"]) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/account-kind`, {
      method: "POST",
      body: JSON.stringify({ account_kind: accountKind }),
    }),
  gift: (id: string, credits: number, days: number, note: string) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/credits`, {
      method: "POST",
      body: JSON.stringify({ credits, days, note }),
    }),
  adjustCredits: (id: string, delta: number, days: number, note: string) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/credits/adjust`, {
      method: "POST",
      body: JSON.stringify({ delta, days, note }),
    }),
  subscribe: (id: string, plan: string) =>
    request<{ user: AdminUser }>(`/admin/users/${encodeURIComponent(id)}/subscriptions`, {
      method: "POST",
      body: JSON.stringify({ plan }),
    }),
  cancelSubscription: (id: string) =>
    request<void>(`/admin/users/${encodeURIComponent(id)}/subscriptions`, { method: "DELETE" }),
  models: () => request<{ models: AdminModel[] }>("/admin/models"),
  createModel: (body: AdminModelInput) =>
    request<{ model: AdminModel }>("/admin/models", { method: "POST", body: JSON.stringify(body) }),
  updateModel: (id: string, body: AdminModelInput) =>
    request<{ model: AdminModel }>(`/admin/models/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteModel: (id: string) =>
    request<void>(`/admin/models/${encodeURIComponent(id)}`, { method: "DELETE" }),
  prices: (id: string) =>
    request<{ prices: { components: Record<string, number>; effective_from: string }[] }>(
      `/admin/models/${encodeURIComponent(id)}/prices`,
    ),
  addPrice: (id: string, components: Record<string, number>, effective_from?: string) =>
    request<{ price: { components: Record<string, number>; effective_from: string } }>(
      `/admin/models/${encodeURIComponent(id)}/prices`,
      {
        method: "POST",
        body: JSON.stringify({ components, effective_from: effective_from || null }),
      },
    ),
  providers: () => request<{ providers: AdminProvider[] }>("/admin/providers"),
  createProvider: (body: { name: string; adapter: string; config: Record<string, unknown>; base_url: string; api_key: string; note: string }) =>
    request<{ provider: AdminProvider }>("/admin/providers", { method: "POST", body: JSON.stringify(body) }),
  updateProvider: (id: string, body: { name: string; adapter: string; config: Record<string, unknown>; note: string; enabled: boolean; api_key: string }) =>
    request<{ provider: AdminProvider }>(`/admin/providers/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  previewWorkflow: (name: string, workflow: Record<string, unknown>) =>
    request<{ preview: AdminWorkflowPreview }>("/admin/providers/workflow-preview", {
      method: "POST",
      body: JSON.stringify({ name, workflow }),
    }),
  deleteProvider: (id: string) =>
    request<void>(`/admin/providers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  channels: () => request<{ channels: AdminChannel[] }>("/admin/channels"),
  createChannel: (body: {
    model_id: string;
    provider_id: string;
    upstream_model: string;
    priority: number;
    note: string;
  }) => request<{ channel: AdminChannel }>("/admin/channels", { method: "POST", body: JSON.stringify(body) }),
  updateChannel: (
    id: string,
    body: { upstream_model: string; priority: number; note: string; enabled: boolean },
  ) =>
    request<{ channel: AdminChannel }>(`/admin/channels/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteChannel: (id: string) =>
    request<void>(`/admin/channels/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testChannel: (id: string) =>
    request<{ result: AdminChannelTest }>(`/admin/channels/${encodeURIComponent(id)}/test`, { method: "POST" }),
  testProvider: (id: string) =>
    request<{ result: AdminChannelTest }>(`/admin/providers/${encodeURIComponent(id)}/test`, { method: "POST" }),
  providerModels: (id: string) =>
    request<{ models: AdminUpstreamModel[] }>(`/admin/providers/${encodeURIComponent(id)}/models`),
  importProviderModels: (id: string, models: AdminImportModel[]) =>
    request<{ result: { created: number; reused: number; channels: number; skipped: number } }>(
      `/admin/providers/${encodeURIComponent(id)}/models/import`,
      { method: "POST", body: JSON.stringify({ models }) },
    ),
  updateProviderModelRates: (
    id: string,
    models: { model_id: string; token_input: number; token_output: number }[],
  ) =>
    request<{ result: { updated: number; unchanged: number; skipped: number } }>(
      `/admin/providers/${encodeURIComponent(id)}/models/rates`,
      { method: "POST", body: JSON.stringify({ models }) },
    ),
  groups: () => request<{ groups: AdminGroup[] }>("/admin/groups"),
  createGroup: (body: { name: string; description: string }) =>
    request<{ group: AdminGroup }>("/admin/groups", { method: "POST", body: JSON.stringify(body) }),
  updateGroup: (id: string, body: { name: string; description: string }) =>
    request<{ group: AdminGroup }>(`/admin/groups/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteGroup: (id: string) =>
    request<void>(`/admin/groups/${encodeURIComponent(id)}`, { method: "DELETE" }),
  groupMembers: (id: string) =>
    request<{ group: AdminGroup; users: AdminGroupMember[] }>(`/admin/groups/${encodeURIComponent(id)}/members`),
  setGroupMembers: (id: string, userIds: string[]) =>
    request<{ group: AdminGroup; users: AdminGroupMember[] }>(`/admin/groups/${encodeURIComponent(id)}/members`, {
      method: "PUT",
      body: JSON.stringify({ user_ids: userIds }),
    }),
  smsTemplates: () => request<AdminSmsTemplates>("/admin/sms-templates"),
  createSmsTemplate: (body: { name: string; template_id: string; note: string; parameter_count: number; enabled: boolean }) =>
    request<AdminSmsTemplates>("/admin/sms-templates", { method: "POST", body: JSON.stringify(body) }),
  updateSmsTemplate: (id: string, body: { name: string; template_id: string; note: string; parameter_count: number; enabled: boolean }) =>
    request<AdminSmsTemplates>(`/admin/sms-templates/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteSmsTemplate: (id: string) =>
    request<void>(`/admin/sms-templates/${encodeURIComponent(id)}`, { method: "DELETE" }),
  broadcasts: (limit = 50) => request<{ broadcasts: AdminBroadcast[] }>(`/admin/broadcasts?limit=${limit}`),
  broadcast: (id: string) => request<{ broadcast: AdminBroadcast }>(`/admin/broadcasts/${encodeURIComponent(id)}`),
  createBroadcast: (body: {
    channel: "email" | "sms";
    subject: string;
    body: string;
    user_ids: string[];
    group_ids: string[];
    sms_template_id?: string;
    sms_parameters?: string[];
  }) => request<{ broadcast: AdminBroadcast }>("/admin/broadcasts", { method: "POST", body: JSON.stringify(body) }),
  plans: () => request<{ plans: AdminPlan[] }>("/admin/plans"),
  createPlan: (body: Omit<AdminPlan, "currency" | "active_subscriptions">) =>
    request<{ plan: AdminPlan }>("/admin/plans", { method: "POST", body: JSON.stringify(body) }),
  updatePlan: (slug: string, body: Omit<AdminPlan, "slug" | "currency" | "active_subscriptions">) =>
    request<{ plan: AdminPlan }>(`/admin/plans/${encodeURIComponent(slug)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deletePlan: (slug: string) =>
    request<void>(`/admin/plans/${encodeURIComponent(slug)}`, { method: "DELETE" }),
  ipBans: () => request<{ bans: AdminIpBan[] }>("/admin/ip-bans"),
  banIp: (ip: string, reason: string) =>
    request<{ ban: AdminIpBan }>("/admin/ip-bans", { method: "POST", body: JSON.stringify({ ip, reason }) }),
  unbanIp: (ip: string) =>
    request<void>(`/admin/ip-bans/${encodeURIComponent(ip)}`, { method: "DELETE" }),
};
