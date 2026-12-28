import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";

type Schemas = components["schemas"];
export type StudioChoice = Schemas["StudioChatChoice"];
export type StudioOverview = Schemas["StudioModelOverview"];
export type StudioEntry = Schemas["StudioModelEntry"];
export type StudioPlan = Schemas["StudioModelPlan"];
export type StudioSource = Schemas["StudioModelSource"];
export type StudioService = Schemas["StudioLocalService"];
export type StudioRepository = Schemas["StudioRepository"];
export type StudioTask = Schemas["StudioInstallTask"];
export type Market = Schemas["StudioSearchHit"]["source"];

const root = "/api/studio/models";
const post = (body: object = {}) => ({ method: "POST", body: JSON.stringify(body) });
const slot = (key: string) => `${root}/${encodeURIComponent(key)}`;

export const studioModels = {
  overview: () => api<StudioOverview>(root),
  discover: () => api<StudioService[]>(`${root}/discover`),
  startService: (vendor: "ollama" | "lmstudio") =>
    api<StudioService>(`${root}/services/${vendor}/start`, { method: "POST" }),
  probe: (selection: Schemas["StudioLocalTarget"]) => api<Schemas["StudioModelTiming"]>(`${root}/probe`, post(selection)),
  connect: (selection: Schemas["StudioServiceSelection"]) => api<StudioChoice>(`${root}/connect`, post(selection)),
  search: (source: Market, query: string) =>
    api<Schemas["StudioSearchHit"][]>(`${root}/search?${new URLSearchParams({ source, query })}`),
  details: (source: Market, repo: string) =>
    api<Schemas["StudioRepository"]>(`${root}/details?${new URLSearchParams({ source, repo })}`),
  plan: (selection: StudioSource) => api<StudioPlan>(`${root}/plan`, post(selection)),
  install: (selection: Schemas["StudioModelInstall"]) => api<StudioTask>(`${root}/install`, post(selection)),
  pull: (model: string) => api<StudioTask>(`${root}/pull`, post({ model })),
  select: (key: string) => api<StudioChoice>(`${root}/select`, post({ key })),
  start: (key: string) => api<StudioTask>(`${slot(key)}/start`, post()),
  stop: (key: string) => api<void>(`${slot(key)}/stop`, post()),
  cancel: (key: string) => api<StudioTask>(`${slot(key)}/cancel`, post()),
  remove: (key: string) => api<void>(slot(key), { method: "DELETE" }),
};
