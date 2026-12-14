import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

/**
 * hooks(ADR 0126 决定 4):工作区的规矩 —— 到了一轮里的某个时刻、满足条件,就自动跑一条本机命令或一个工作流。
 * 动作建好就不改,能改的只有开 / 关;本机命令那一种,发「新建」就是人批了它(界面先摆出确认)。
 */
export type AgentHook = components["schemas"]["AgentHookOut"];
export type AgentHookCreate = components["schemas"]["AgentHookCreate"];
export type AgentHookMoment = AgentHook["moment"];
export type AgentHookAction = AgentHook["action"];

const hooksPath = (workspaceId: string) => `/api/workspaces/${encodeURIComponent(workspaceId)}/agent-hooks`;
const hookPath = (workspaceId: string, hookId: string) => `${hooksPath(workspaceId)}/${encodeURIComponent(hookId)}`;

export const listAgentHooks = (workspaceId: string) => api<AgentHook[]>(hooksPath(workspaceId));

export const createAgentHook = (workspaceId: string, body: AgentHookCreate) =>
  api<AgentHook>(hooksPath(workspaceId), { method: "POST", body: JSON.stringify(body) });

export const setAgentHookEnabled = (workspaceId: string, hookId: string, enabled: boolean) =>
  api<AgentHook>(`${hookPath(workspaceId, hookId)}/enabled`, { method: "PUT", body: JSON.stringify({ enabled }) });

export const deleteAgentHook = (workspaceId: string, hookId: string) =>
  api<void>(hookPath(workspaceId, hookId), { method: "DELETE" });
