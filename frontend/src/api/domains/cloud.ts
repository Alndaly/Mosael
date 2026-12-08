import { ApiError, apiAllowingUnauthorized } from "@/api/transport";
import { errorText } from "@/api/errorMessage";

/**
 * 桌面端的 MosaelCloud 账号(云端 `/api/cloud/v1/*`,经**本机后端**转发)。
 *
 * 为什么走本机后端而不是直接打 Cloud:Cloud 只接受官网同源、不开 CORS;而且桌面端在云端的凭据
 * (登录时换来的设备令牌,ADR 0088)由本机后端存着(加密列 `cloud_login`),**渲染层从头到尾看不到它**。
 * 登录成功只回 `{email}`。
 *
 * 这些接口的 401 说的是「MosaelCloud 那边没登录」,**不是**这台机器上的账号退出了 —— 所以统一
 * 走 `apiAllowingUnauthorized`,不触发本地的 401 处理。
 */

export type CloudSession = { email: string; has_password?: boolean };

/** 主认证成功但账号开了双因素:拿 ticket 去换真正的设备令牌。 */
export type CloudMfaChallenge = { mfa_required: true; ticket: string; methods: string[] };

export type CloudLoginResult = CloudSession | CloudMfaChallenge;

export function isMfaChallenge(value: CloudLoginResult): value is CloudMfaChallenge {
  return "mfa_required" in value && value.mfa_required === true;
}

export type CloudMfaStatus = {
  available: boolean;
  enabled: boolean;
  /** 没设过密码的账号(验证码 / 手机号注册)开启时不验当前密码,界面也就不该要它。 */
  has_password: boolean;
  recovery_codes_remaining: number;
};
export type CloudMfaSetup = { secret: string; otpauth_uri: string };

/** 一次云端失败的形状:后端给的人话 + 机器码 + 是不是"这个部署没接 Cloud"。 */
export type CloudFailure = {
  status: number;
  code: string;
  message: string;
  notConfigured: boolean;
};

/** 把一次失败拆成界面要的三样。`message` 就是后端那句人话(409/401/429 各自一句)。 */
export function describeCloudFailure(error: unknown): CloudFailure {
  if (error instanceof ApiError) {
    let code = "";
    try {
      const parsed = JSON.parse(error.body) as { detail?: { code?: unknown } };
      if (typeof parsed.detail?.code === "string") code = parsed.detail.code;
    } catch {
      //: 不是 JSON(网关的 HTML 错误页)—— 保留状态码和那句原文就够了。
    }
    return {
      status: error.status,
      code,
      message: errorText(error),
      notConfigured: error.status === 503 && code === "cloud_not_configured",
    };
  }
  return { status: 0, code: "", message: errorText(error), notConfigured: false };
}

/** 现在登的是谁。没登录是 401 —— 调用方据此显示登录表单。 */
export function getCloudSession(): Promise<CloudSession> {
  return apiAllowingUnauthorized<CloudSession>("/api/cloud/v1/me");
}

/** 现在登的是谁;**没登录是 `null`,不是一次失败**(README 那句「401 只是还没登」)。 */
export async function loadCloudSession(): Promise<CloudSession | null> {
  try {
    return await getCloudSession();
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

/** 手机号 + 密码登录。短信账号设置密码后走这条。 */
export function loginWithPhonePassword(phone: string, password: string): Promise<CloudLoginResult> {
  return apiAllowingUnauthorized<CloudLoginResult>("/api/cloud/v1/login/phone", {
    method: "POST",
    body: JSON.stringify({ phone, password }),
  });
}

/** 邮箱 + 密码登录。成功只回登录标识;设备令牌由本机后端落盘。 */
export function loginWithPassword(email: string, password: string): Promise<CloudLoginResult> {
  return apiAllowingUnauthorized<CloudLoginResult>("/api/cloud/v1/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

/** 验证码登录第一步:让云端把 6 位码发到这个邮箱。未注册邮箱也回同一句。 */
export function requestCloudLoginCode(email: string): Promise<{ sent: boolean }> {
  return apiAllowingUnauthorized<{ sent: boolean }>("/api/cloud/v1/login/code", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

/** 验证码登录第二步:码换会话。 */
export function verifyCloudLoginCode(email: string, code: string): Promise<CloudLoginResult> {
  return apiAllowingUnauthorized<CloudLoginResult>("/api/cloud/v1/login/code/verify", {
    method: "POST",
    body: JSON.stringify({ email, code }),
  });
}

/** 短信登录第一步:让 Cloud 发短信验证码到手机。 */
export function requestCloudLoginSmsCode(phone: string): Promise<{ sent: boolean }> {
  return apiAllowingUnauthorized<{ sent: boolean }>("/api/cloud/v1/login/sms/code", {
    method: "POST",
    body: JSON.stringify({ phone }),
  });
}

/** 短信登录第二步:码换会话。手机号首次验证时 Cloud 自动建号。 */
export function verifyCloudLoginSms(phone: string, code: string): Promise<CloudLoginResult> {
  return apiAllowingUnauthorized<CloudLoginResult>("/api/cloud/v1/login/sms/verify", {
    method: "POST",
    body: JSON.stringify({ phone, code }),
  });
}

/** 双因素登录第二步:票据 + TOTP / 恢复码换设备令牌。 */
export function verifyCloudMfa(ticket: string, code: string): Promise<CloudSession> {
  return apiAllowingUnauthorized<CloudSession>("/api/cloud/v1/mfa/verify", {
    method: "POST",
    body: JSON.stringify({ ticket, code }),
  });
}

export function getCloudMfaStatus(): Promise<CloudMfaStatus> {
  return apiAllowingUnauthorized<CloudMfaStatus>("/api/cloud/v1/mfa");
}

export function setupCloudMfa(currentPassword: string): Promise<CloudMfaSetup> {
  return apiAllowingUnauthorized<CloudMfaSetup>("/api/cloud/v1/mfa/setup", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword }),
  });
}

export function enableCloudMfa(code: string): Promise<{ enabled: true; recovery_codes: string[] }> {
  return apiAllowingUnauthorized<{ enabled: true; recovery_codes: string[] }>("/api/cloud/v1/mfa/enable", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function disableCloudMfa(code: string): Promise<{ enabled: false }> {
  return apiAllowingUnauthorized<{ enabled: false }>("/api/cloud/v1/mfa/disable", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export function regenerateCloudMfaRecoveryCodes(code: string): Promise<{ recovery_codes: string[] }> {
  return apiAllowingUnauthorized<{ recovery_codes: string[] }>("/api/cloud/v1/mfa/recovery-codes", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

/** 设置或修改云端密码。已有密码必须带当前密码;新密码由 Cloud 校验长度。 */
export function changeCloudPassword(currentPassword: string, newPassword: string): Promise<CloudSession> {
  return apiAllowingUnauthorized<CloudSession>("/api/cloud/v1/me/password", {
    method: "POST",
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  });
}

/** 退出桌面端的云端登录:本机后端撤掉云端那一份会话,再删本地那一行。 */
export function logoutCloud(): Promise<void> {
  return apiAllowingUnauthorized<void>("/api/cloud/v1/logout", { method: "POST" });
}

/** 「Mosael Cloud」连接用的 vendor(ADR 0088)。这条连接由云端登录建出来,不在「添加供应商」里,供应商列表单独画它。 */
export const MOSAEL_CLOUD_VENDOR = "mosael-cloud";

/** 官方中转上的积分:总数、按批次(先到期在前)、下一批何时发、套餐和它到哪天。照 Cloud 的原样。 */
export type CloudAccount = {
  credits: number;
  batches: { remaining: number; expires_at: string; source: string }[];
  next_grant_at: string | null;
  plan: string | null;
  /** 套餐周期(month / quarter / year):显示「年付」不能只靠套餐名字。 */
  plan_period: CloudPlan["period"] | null;
  /** 套餐到哪天:续费顺延的是它(积分不会当场多),买完之后设置里那一行靠它让人看出生效了。 */
  plan_ends_at: string | null;
};

export function getCloudAccount(): Promise<CloudAccount> {
  return apiAllowingUnauthorized<CloudAccount>("/api/cloud/v1/gateway/account");
}

/** 「刷新」:重新问网关要模型清单和积分单价,对齐进「Mosael Cloud」连接。 */
export function syncCloudConnection(): Promise<{ profile_id: string; models: number }> {
  return apiAllowingUnauthorized<{ profile_id: string; models: number }>("/api/cloud/v1/connection/sync", {
    method: "POST",
  });
}

// ---------------------------------------------------------------- 在线购买(ADR 0088 第 3 步)

export type CloudPlan = {
  slug: string;
  name: string;
  period: "month" | "quarter" | "year";
  monthly_credits: number;
  credit_ttl_days: number;
  price_cents: number;
  currency: string;
};

export type PaymentChannelName = "alipay" | "wechat";

export type CloudOrder = {
  id: string;
  /** `under_review`:渠道报的金额和订单对不上 —— 钱收了、没发放,等人工核对。 */
  status: "pending" | "paid" | "closed" | "under_review";
  plan: { slug: string; name: string; period: CloudPlan["period"] } | null;
  amount_cents: number;
  currency: string;
  channel: PaymentChannelName;
  /** 只在等付款时有:渠道给的二维码内容,界面把它画成码。 */
  code_url: string | null;
  /**
   * 支付宝电脑网站支付要 POST 的表单(提交地址 + 字段);与 code_url 二选一。是数据、不是 HTML:购买框用自己的表单把它
   * 提交进 iframe,iframe 直接加载支付宝的页面(此前 Cloud 交一段自动提交的 HTML 塞进 srcDoc,和应用同源地执行)。
   */
  payment_form: { action: string; fields: Record<string, string> } | null;
  created_at: string;
  expires_at: string;
  paid_at: string | null;
  /** 到账后发放的那个订阅现在到哪天(续费是顺延,不会当场多一批积分)。 */
  subscription_ends_at: string | null;
};

/** 在线能买的套餐,和这个部署开了哪些支付渠道(一个都没开就是还不能在线买)。 */
export function listCloudPlans(): Promise<{ plans: CloudPlan[]; channels: PaymentChannelName[] }> {
  return apiAllowingUnauthorized("/api/cloud/v1/plans");
}

export function createCloudOrder(plan: string, channel: PaymentChannelName): Promise<{ order: CloudOrder }> {
  return apiAllowingUnauthorized("/api/cloud/v1/orders", { method: "POST", body: JSON.stringify({ plan, channel }) });
}

/** 订单状态。还没到账时 Cloud 会顺手问一次支付渠道,所以轮询它就能等到到账(回调丢了也一样)。 */
export function getCloudOrder(orderId: string): Promise<{ order: CloudOrder }> {
  return apiAllowingUnauthorized(`/api/cloud/v1/orders/${encodeURIComponent(orderId)}`);
}
