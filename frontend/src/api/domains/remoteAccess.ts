import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

/** 远程访问(ADR 0115):同一个 MosaelCloud 账号下的手机连到这台电脑。这几条只认坐在电脑前的人。 */
export type RemoteAccessState = components["schemas"]["RemoteAccessOut"];
export type RemoteApproval = components["schemas"]["RemoteApprovalOut"];
export type RemoteDevice = components["schemas"]["RemoteDeviceOut"];

export function getRemoteAccess(): Promise<RemoteAccessState> {
  return api<RemoteAccessState>("/api/remote-access");
}

export function updateRemoteAccess(body: { enabled?: boolean; auto_approve?: boolean }): Promise<RemoteAccessState> {
  return api<RemoteAccessState>("/api/remote-access", { method: "PUT", body: JSON.stringify(body) });
}

export function decideRemoteApproval(requestId: string, allow: boolean): Promise<void> {
  return api(`/api/remote-access/pending/${requestId}/${allow ? "approve" : "deny"}`, { method: "POST" });
}

export function revokeRemoteDevice(deviceId: string): Promise<void> {
  return api(`/api/remote-access/devices/${deviceId}`, { method: "DELETE" });
}
