import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

/** 飞书机器人(设置 → 飞书机器人)。**接口字面量住在这一层**:界面只调函数(design/apiSeam)。 */

export type FeishuBot = components["schemas"]["FeishuBotOut"];
export type FeishuOnboarding = components["schemas"]["FeishuOnboardingOut"];
export type FeishuBindCode = components["schemas"]["FeishuBindCodeOut"];
export type FeishuBinding = components["schemas"]["FeishuBindingOut"];

/** 这个工作区的机器人。 */
export function listFeishuBots(workspaceId: string): Promise<FeishuBot[]> {
  return api<FeishuBot[]>(`/api/feishu/bots?workspace_id=${encodeURIComponent(workspaceId)}`);
}

/** 扫码创建走到哪了(轮询这个;`qr_url` 变了就换二维码)。 */
export function getFeishuOnboarding(workspaceId: string): Promise<FeishuOnboarding> {
  return api<FeishuOnboarding>(`/api/feishu/onboarding/${workspaceId}`);
}

/** 开始一次扫码创建,回的第一步状态里带着二维码地址。 */
export function startFeishuOnboarding(workspaceId: string): Promise<FeishuOnboarding> {
  return api<FeishuOnboarding>(`/api/feishu/onboarding/${workspaceId}`, { method: "POST" });
}

/** 手工填 App ID / App Secret 建一台。 */
export function createFeishuBot(body: {
  workspace_id: string;
  app_id: string;
  app_secret: string;
}): Promise<FeishuBot> {
  return api<FeishuBot>("/api/feishu/bots", { method: "POST", body: JSON.stringify(body) });
}

/** 改名称 / 能力档 / 开关 / 凭据。`app_secret` 不给 = 不修改。 */
export function updateFeishuBot(
  botId: string,
  body: { name?: string; app_id?: string; app_secret?: string; capability?: string; enabled?: boolean },
): Promise<FeishuBot> {
  return api<FeishuBot>(`/api/feishu/bots/${botId}`, { method: "PATCH", body: JSON.stringify(body) });
}

/** 重连长连接(立刻受理,真实状态仍要靠轮询)。 */
export function restartFeishuBot(botId: string): Promise<FeishuBot> {
  return api<FeishuBot>(`/api/feishu/bots/${botId}/restart`, { method: "POST" });
}

export function deleteFeishuBot(botId: string): Promise<unknown> {
  return api(`/api/feishu/bots/${botId}`, { method: "DELETE" });
}

/** 发一张绑定码:成员把它私聊给机器人,机器人就按他的权限说话。 */
export function issueFeishuBindCode(botId: string): Promise<FeishuBindCode> {
  return api<FeishuBindCode>(`/api/feishu/bots/${botId}/bind-code`, { method: "POST" });
}

export function listFeishuBindings(botId: string): Promise<FeishuBinding[]> {
  return api<FeishuBinding[]>(`/api/feishu/bots/${botId}/bindings`);
}

export function deleteFeishuBinding(botId: string, openId: string): Promise<unknown> {
  return api(`/api/feishu/bots/${botId}/bindings/${openId}`, { method: "DELETE" });
}
