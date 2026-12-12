import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

/**
 * 部署级 / 引擎级设置(管理页的「部署设置」「引擎」)。
 *
 * 和 providers.ts 分开:那里是模型连接的增删改查,这里是这台机器怎么运行 —— 出站代理、
 * AI 调用的重试、ffmpeg 走哪一条、数据恢复。读写都只给部署管理员(见后端 routes/settings)。
 */

export type AiRuntimeConfig = components["schemas"]["AiRuntimeConfigOut"];
export type NetworkConfig = components["schemas"]["NetworkConfigOut"];
export type FfmpegSettings = components["schemas"]["FfmpegSettingsOut"];

/** 供应商瞬断时的最大重试次数(0..10),对所有 AI 出站调用生效。 */
export function getAiRuntimeConfig(): Promise<AiRuntimeConfig> {
  return api<AiRuntimeConfig>("/api/settings/ai-runtime");
}

export function setAiMaxRetries(maxRetries: number): Promise<AiRuntimeConfig> {
  return api<AiRuntimeConfig>("/api/settings/ai-runtime", {
    method: "PUT",
    body: JSON.stringify({ max_retries: maxRetries }),
  });
}

/** 出站代理。空串 = 直连。 */
export function getNetworkConfig(): Promise<NetworkConfig> {
  return api<NetworkConfig>("/api/settings/network");
}

export function setNetworkConfig(config: { proxy_url: string; no_proxy: string }): Promise<NetworkConfig> {
  return api<NetworkConfig>("/api/settings/network", { method: "PUT", body: JSON.stringify(config) });
}

/** 正在用的 ffmpeg 探出来是什么样,和填路径的那一格。 */
export function getFfmpegSettings(): Promise<FfmpegSettings> {
  return api<FfmpegSettings>("/api/settings/ffmpeg");
}

export function setFfmpegPath(path: string): Promise<FfmpegSettings> {
  return api<FfmpegSettings>("/api/settings/ffmpeg", { method: "PUT", body: JSON.stringify({ path }) });
}

/** 再探一次(填了新路径、或在环境里装了新版本之后)。 */
export function recheckFfmpeg(): Promise<FfmpegSettings> {
  return api<FfmpegSettings>("/api/settings/ffmpeg/recheck", { method: "POST" });
}

/** 让 Mosael 自己装一个完整版 ffmpeg:返回背后的任务 id(进度、取消都在任务中心)。 */
export function installFfmpeg(workspaceId: string): Promise<{ id: string }> {
  return api<{ id: string }>("/api/settings/ffmpeg/install", {
    method: "POST",
    body: JSON.stringify({ workspace_id: workspaceId }),
  });
}

/** 恢复备份的第一步:把文件暂存起来,拿回一个 `stage_id` 再交给真正的恢复流程。 */
export function stageDataRestore(file: File): Promise<{ stage_id: string }> {
  const form = new FormData();
  form.append("file", file);
  return api<{ stage_id: string }>("/api/settings/data/restore/stage", { method: "POST", body: form });
}
