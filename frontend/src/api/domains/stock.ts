/**
 * 网络素材(ADR 0117 §4):平台、搜索、导入与每人每家的钥匙。
 *
 * 搜索结果不带下载地址;导入只交平台 + id,由后端重新解析 —— 前端拿不到一个可以任意下载的
 * 地址入口。
 */
import type { components } from "@/api/generated/schema";
import type { Job } from "@/api/domains/jobs";
import { api } from "@/api/transport";

type Schemas = components["schemas"];

export type StockProvider = Schemas["StockProviderOut"];
export type StockItem = Schemas["StockItemOut"];
export type StockSearchPage = Schemas["StockSearchPageOut"];
export type StockKind = "image" | "video" | "audio";
export type StockOrientation = "" | "landscape" | "portrait" | "square";

const json = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body) });
const segment = (value: string) => encodeURIComponent(value);

/** 每家平台支持哪些素材、这个人配没配钥匙。Openverse 无需钥匙,永远可用。 */
export function listStockProviders(): Promise<StockProvider[]> {
  return api<StockProvider[]>("/api/stock/providers");
}

export function searchStockMedia(params: {
  workspace_id: string;
  query: string;
  kind: StockKind;
  orientation?: StockOrientation;
  provider?: string;
  page?: number;
}): Promise<StockSearchPage> {
  const query = new URLSearchParams({
    workspace_id: params.workspace_id,
    query: params.query,
    kind: params.kind,
    page: String(params.page ?? 1),
  });
  if (params.orientation) query.set("orientation", params.orientation);
  if (params.provider) query.set("provider", params.provider);
  return api<StockSearchPage>(`/api/stock/search?${query.toString()}`);
}

/** 下载一条网络素材进素材库;返回后台任务,完成后素材出现在列表里。 */
export function importStockMedia(params: {
  workspace_id: string;
  project_id?: string | null;
  provider: string;
  item_id: string;
  kind?: StockKind | "";
}): Promise<Job> {
  return api<Job>("/api/stock/import", json("POST", {
    workspace_id: params.workspace_id,
    project_id: params.project_id ?? null,
    provider: params.provider,
    item_id: params.item_id,
    kind: params.kind ?? "",
  }));
}

export function setStockKey(provider: string, key: string): Promise<Schemas["StockKeyOut"]> {
  return api<Schemas["StockKeyOut"]>(`/api/settings/stock/${segment(provider)}`, json("PUT", { key }));
}

export function clearStockKey(provider: string): Promise<void> {
  return api<void>(`/api/settings/stock/${segment(provider)}`, { method: "DELETE" });
}
