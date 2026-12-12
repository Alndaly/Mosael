import type { components } from "@/api/generated/schema";
import { api } from "@/api/transport";
import { jobKeys } from "@/api/queryKeys";

export type Job = components["schemas"]["JobOut"];
/** 列表里的一行:除了 `result` 什么都有。做出了什么只在详情里给(`getJob`)—— 工作流的结果一条几百 KB,列表一处都不读它。 */
export type JobSummary = components["schemas"]["JobSummaryOut"];
export type TaskEvent = components["schemas"]["TaskEventOut"];

/**
 * 工作区的**顶层**任务(工作流派生的子任务收在父任务下,不平铺)—— 任务中心和定时任务页读的那一份。
 *
 * **键和取法写在一起,同一个键只有一种取法。** 此前任务中心拿 `jobKeys.of(ws, "all")` 拉顶层,
 * 定时任务页拿同一个键拉**全部**(含子任务):两边轮流覆盖同一份缓存,谁最后拉,缓存里就是谁的
 * 那份。任务中心每换回一次含子任务的那份,就看见一批「新出现、已经完成」的转写、导出 —— 按
 * 「快任务两次轮询之间就做完了」那条规则,把它们当成刚做完的,挨个弹一遍「已完成」。
 */
export function topLevelJobsQuery(workspaceId: string) {
  return {
    queryKey: jobKeys.of(workspaceId, "top-level"),
    queryFn: () => listJobs(workspaceId, { topLevel: true }),
  };
}

/**
 * 工作区里所有**下模型**的任务(工作台「缺失项」、模型库那一列读的这一份)。
 *
 * 下载本身跑在后端任务上,界面只在任务里认「这一行要的那个文件」:认的是任务 `payload` 里的
 * `instance_id + folder + filename`(后端建任务时写进去的,见 domain/model_library.start_download)。
 * 所以刷新、切走再切回都不会把「正在下载」弄丢 —— 状态从这份任务列表派生,不再存在组件 state 里。
 *
 * **键和取法写在一起,同一个键只有一种取法**(理由见 topLevelJobsQuery)。
 */
export function modelDownloadsQuery(workspaceId: string) {
  return {
    queryKey: jobKeys.of(workspaceId, "model-downloads"),
    queryFn: () => listJobs(workspaceId, { kind: "model_download" }),
  };
}

/**
 * 工作区的任务:最近的两百条,**加上全部还在跑的**(后端定的,见 job_center.list_jobs),新的在前。每一行不带 `result`。
 * 此前整表全拉、每行带着结果:578 个顶层任务 2.4 MB,有任务在跑时每 1.5 秒一遍。
 */
export function listJobs(
  workspaceId: string,
  { kind, topLevel = false, recorded = false }: { kind?: string; topLevel?: boolean; recorded?: boolean } = {},
): Promise<JobSummary[]> {
  const query = new URLSearchParams({ workspace_id: workspaceId });
  if (kind) query.set("kind", kind);
  if (topLevel) query.set("top_level", "true");
  //: 只列挂着创作记录的(生成、语音、播客,ADR 0055)。
  if (recorded) query.set("recorded", "true");
  return api<JobSummary[]>(`/api/jobs?${query.toString()}`);
}

export function getJob(jobId: string): Promise<Job> {
  return api<Job>(`/api/jobs/${jobId}`);
}

export function listJobEvents(jobId: string): Promise<TaskEvent[]> {
  return api<TaskEvent[]>(`/api/jobs/${jobId}/events`);
}

/** 中止一个还在跑的任务。**节点粒度** —— 正在执行的那一步跑完,引擎在下一个节点边界看到
 *  已取消就停下(见后端 domain/jobs.cancel_job);派生的子任务一并取消。 */
export function cancelJob(jobId: string): Promise<Job> {
  return api<Job>(`/api/jobs/${jobId}/cancel`, { method: "POST" });
}

/** 工作流 job 派生的子任务(发布/导出/转写/生成/配音),在任务详情里「收纳」展示。 */
export function listJobChildren(jobId: string): Promise<Job[]> {
  return api<Job[]>(`/api/jobs/${jobId}/children`);
}

/** 结束的任务记录保留多久(天);`null` = 永久。 */
export type JobRetention = { days: number | null };
export function getJobRetention(): Promise<JobRetention> {
  return api<JobRetention>("/api/admin/job-retention");
}
export function setJobRetention(days: number | null): Promise<JobRetention> {
  return api<JobRetention>("/api/admin/job-retention", { method: "PUT", body: JSON.stringify({ days }) });
}

export type JobCenter = components["schemas"]["JobCenterOut"];

/**
 * 任务中心面板(ADR 0050):还在跑的全部,加上结束在我的水位线之后的最近那些;`cleared` 是水位线之前结束的(「显示已清掉的」)。
 * `cleared_at` 为空 = 没清过。水位线每人每个工作区一条,和定时任务页读的那份(`topLevelJobsQuery`)不是一回事 —— 那份不看水位线。
 */
export function taskCenterQuery(workspaceId: string, { cleared = false }: { cleared?: boolean } = {}) {
  return {
    queryKey: jobKeys.of(workspaceId, "task-center", cleared ? "cleared" : "shown"),
    queryFn: () =>
      api<JobCenter>(`/api/jobs/center?workspace_id=${encodeURIComponent(workspaceId)}${cleared ? "&cleared=true" : ""}`),
  };
}

/** 「清空已结束」:把我的水位线挪到现在。**什么都不删** —— 别人的面板、工作流历史、统计都不动,要找回来打开「显示已清掉的」。 */
export function clearTaskCenter(workspaceId: string): Promise<{ cleared_at: string }> {
  return api<{ cleared_at: string }>(`/api/jobs/center/clear?workspace_id=${encodeURIComponent(workspaceId)}`, {
    method: "POST",
  });
}

export type JobKind = components["schemas"]["JobKindOut"];
export type JobKindCatalog = components["schemas"]["JobKindCatalogOut"];

/** 任务种类目录:名字(已按语言翻好)、做完要不要说、改动了什么、在哪一页看。 */
export function fetchJobKinds(): Promise<JobKindCatalog> {
  return api<JobKindCatalog>("/api/jobs/kinds");
}
