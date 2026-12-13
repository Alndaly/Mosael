import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

/**
 * 外部应用(ADR 0125 决定 1):Claude Code、Codex、脚本这类外部宿主调 Mosael 智能体用的钥匙。
 * 一个应用限定一个工作区、几项作用域、能替你确认的几档卡;令牌原文只在建好那一次返回。这几条只认坐在电脑前的人。
 */
export type AgentApp = components["schemas"]["AgentAppOut"];
export type AgentAppCreated = components["schemas"]["AgentAppCreated"];
export type AgentAppInput = components["schemas"]["AgentAppIn"];
export type AgentAppEdit = components["schemas"]["AgentAppEdit"];
export type AgentAppScope = AgentAppInput["scopes"][number];
export type AgentAppTier = NonNullable<AgentAppInput["approves"]>[number];

export function listAgentApps(workspaceId: string): Promise<AgentApp[]> {
  return api<AgentApp[]>(`/api/agent-apps?workspace_id=${encodeURIComponent(workspaceId)}`);
}

export function createAgentApp(body: AgentAppInput): Promise<AgentAppCreated> {
  return api<AgentAppCreated>("/api/agent-apps", { method: "POST", body: JSON.stringify(body) });
}

/** 改名字、作用域、能替你确认的档位。令牌不变,下一次请求就按新的放行;工作区不能改(那是吊销重建)。 */
export function editAgentApp(appId: string, body: AgentAppEdit): Promise<AgentApp> {
  return api<AgentApp>(`/api/agent-apps/${appId}`, { method: "PUT", body: JSON.stringify(body) });
}

/** 吊销:它的令牌下一次请求就是 401。 */
export function revokeAgentApp(appId: string): Promise<void> {
  return api(`/api/agent-apps/${appId}`, { method: "DELETE" });
}
