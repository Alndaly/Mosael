import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

export type CreativeTask = components["schemas"]["StudioInstallTask"];
export type OfflinePlugin = "apple-vision" | "docling" | "paddleocr" | "mediapipe";

export function getCreativeTask(plugin: OfflinePlugin) {
  return api<CreativeTask | null>(`/api/studio/creative/${plugin}`);
}

export function installCreative(plugin: OfflinePlugin) {
  return api<CreativeTask>(`/api/studio/creative/${plugin}`, {
    method: "POST",
    body: JSON.stringify({ confirm_run_code: true }),
  });
}

export function cancelCreative(plugin: OfflinePlugin) {
  return api<CreativeTask>(`/api/studio/creative/${plugin}`, { method: "DELETE" });
}

export function cancelAudioInstall(kind: "denoise" | "separation", engine: string) {
  return api<void>(`/api/${kind}/engines/${encodeURIComponent(engine)}/cancel`, { method: "POST" });
}
