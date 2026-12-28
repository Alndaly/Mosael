import React from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Brain, Check, ChevronRight, CircleAlert, CircleHelp, Clock, ListTree, Loader2, Settings2, Sparkles, X, type LucideIcon } from "lucide-react";

import { getJob, type Confirmation, type Job, type JobSummary } from "@/api/client";
import { agentReplayImageUrl, clearAgentReplay } from "@/api/domains/sessions";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { JobDetailDialog } from "@/components/jobs/JobDetailDialog";
import { JobKindIcon, useJobKinds } from "@/components/jobs/jobKinds";
import { runStatusText } from "@/components/jobs/runStatus";
import { AgentMarkdown } from "@/components/markdown/Markdown";
import { HighlightedCode } from "@/features/agent/HighlightedCode";
import { Button } from "@/components/ui/button";
import { Marker, MarkerContent, MarkerIcon } from "@/components/ui/marker";
import { Truncate } from "@/components/ui/truncate";
import { Hint } from "@/components/ui/tooltip";
import { AGENT_ROW_BODY_CLASS, AGENT_ROW_CLASS, AGENT_ROW_ICON_CLASS, AGENT_ROW_TEXT_CLASS, AGENT_TEXT_BLOCK_CLASS, AGENT_TURN_BLOCKS_CLASS } from "@/features/agent/agentRow";
import { decodeByteFallback } from "@/features/agent/byteFallback";
import { NOISE_KEYS } from "@/features/agent/machineFields";
import { gotoSettings } from "@/lib/deepLink";
import { useJob } from "@/lib/useJob";
import { formatElapsedSeconds } from "@/lib/time";
import { cn } from "@/lib/utils";
import { FailureCard, rawFailureFields } from "@/components/failure/FailureCard";
import { ToolResultCard, detectShape, spilledChars, toolResultData } from "./toolResultShapes";
import { payloadFields } from "@/features/agent/confirmationPayload";
import { FieldList } from "@/features/agent/StructuredFields";
import { CitationContext } from "@/components/markdown/CitationLink";
import { collectCitations } from "@/features/agent/citations";
import { AgentPageViewsContext } from "@/features/agent/pageViews";
import { PendingConfirmationCard } from "@/features/agent/InlineConfirmations";
import { DecisionsContext, useToolCallConfirmation } from "@/features/agent/decisionsContext";
import { MediaPreviewGrid } from "@/components/app/asset-media";
import { widgetOfTool, type AgentWidget } from "@/features/agent/turnOutputs";
import { FoldRow } from "@/features/agent/FoldRow";
import { HookRunRow, ToolHookRuns } from "@/features/agent/HookRuns";
import { ToolHookRunsContext, type HookRun } from "@/features/agent/hookRunsContext";
import { AgentWidgetFrame } from "@/features/agent/AgentWidgetFrame";
import { EXPIRED, expiryLabel } from "@/features/agent/cardExpiry";
import { agentKeys } from "@/api/queryKeys";

/** 工具调用卡的数据形态:后端从 sidecar 事件累积(host.py),流里实时更新、消息 payload 里持久化。 */
export type ToolCall = {
  id: string;
  name: string;
  args?: unknown;
  status: "running" | "done" | "error";
  result?: unknown;
  usage?: {
    started_at?: string;
    finished_at?: string;
    duration_seconds?: number;
  };
};

export type AgentTimelineItem =
  | { type: "text"; text: string }
  | { type: "tool"; tool: ToolCall }
  /** 子智能体内部的一步工具调用。父时间线只是实时运输载体；展示时按 parent_id 归入子会话。 */
  | { type: "subtool"; parent_id?: string; tool: ToolCall }
  /** 思考块。`done=false` 表示正在思考(展开并转圈),结束后默认收起。 */
  | { type: "thinking"; text: string; done?: boolean; duration_seconds?: number }
  /** 一条 hook 的一次执行(ADR 0126 决定 4)。绑着工具调用的画在那一行下面(见 HookRuns.ToolHookRunsContext)。 */
  | { type: "hook"; hook: HookRun };

/** 展开的明细里也把噪音字段拿掉 —— 它们占的行数常常比真正的参数还多。 */
function withoutNoise(value: unknown): unknown {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  const kept = Object.entries(value as Record<string, unknown>).filter(([key]) => !NOISE_KEYS.has(key));
  return kept.length > 0 ? Object.fromEntries(kept) : value;
}

/**
 * Asset ids mentioned anywhere in args/result, for the media preview cards.
 *
 * Only `asset_id`-shaped keys count. A bare `id` is deliberately NOT collected: a list of
 * assets already renders as a card with its own inline players, and treating every `id` as an
 * asset would also drag in workflow, project and confirmation ids, each costing a failed
 * request and a "missing media" tile.
 */
//: 工作流图是一份**计划**,不是这次调用碰过的媒体。图里节点配置上的 asset_id 指的是这条流程
//: 将来要读或要产出的东西 —— 官方模板留的占位、还没跑出来的产物,查过去多半 404,于是
//: `get_workflow` 的结果下面挂出两张「素材不可用」,而用户根本没让谁给他看素材。
//:
//: 判据用结构而不是工具名单:名单要跟着工具表走,而"图里的 id 是计划"这件事不会变。
const PLAN_KEYS = new Set(["graph"]);

export function collectAssetIds(value: unknown, out: Set<string> = new Set()): Set<string> {
  if (Array.isArray(value)) {
    for (const item of value) collectAssetIds(item, out);
  } else if (value && typeof value === "object") {
    for (const [key, val] of Object.entries(value as Record<string, unknown>)) {
      if (PLAN_KEYS.has(key)) continue;
      //: 单数是一个 id,复数是一串 id。**两种都要认** —— 生成任务的产物正是放在
      //: `result.asset_ids` 里(domain/generation/runner),而此前只收字符串值,
      //: 于是数组里那几份刚生成出来的图,恰恰是这块预览最该显示的东西,一张都不显示。
      if (/asset_?id/i.test(key)) {
        if (typeof val === "string" && val.trim()) out.add(val.trim());
        else if (Array.isArray(val)) for (const item of val) if (typeof item === "string" && item.trim()) out.add(item.trim());
        else collectAssetIds(val, out);
      } else collectAssetIds(val, out);
    }
  }
  return out;
}

/** 把 args/result 渲染成可读文本:字符串原样,其余美化成 JSON。 */
function format(value: unknown): string {
  if (value == null) return "";
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

/**
 * 这次调用开的确认卡走到了哪一步 —— 决定之后它就是工具行里的这一句,不再是一张卡。
 *
 * 「谁放的行」要说清:自动放行(本会话始终允许、自动 / 跳过档)和用户亲手点的不是一回事,
 * 写成同一个「已批准」等于替他认了一个他没做过的决定。按他在上一张卡上给的授权放行(`grant`,
 * ADR 0123 P2)又是第三种:是他给的口子,但不是他对这一张点的头。
 */
function decisionWord(card: Confirmation, t: Translate): string {
  const who = t(DECISION_WORDS[card.decision_mode] ?? "confirmDecisionAuto");
  switch (card.status) {
    case "pending":
      return t("confirmWaiting");
    case "approved":
      return `${who} · ${t("confirmOutcomeRunning")}`;
    case "executed":
      return `${who} · ${t("confirmOutcomeExecuted")}`;
    case "failed":
      return `${who} · ${t("confirmOutcomeFailed")}`;
    case "rejected":
      return t("confirmStatusRejected");
    default:
      //: 作废(这一轮已经结束,见 cardExpiry):按由头说。
      return t(expiryLabel(card.error));
  }
}

const DECISION_WORDS: Record<string, "confirmDecisionManual" | "confirmDecisionGrant" | "confirmDecisionHost"> = {
  manual: "confirmDecisionManual",
  grant: "confirmDecisionGrant",
  host: "confirmDecisionHost",
};

type ReplayImage = { url?: string; width?: number; height?: number; error?: string };
type ReplayEvidence = {
  version?: number;
  session_id?: string;
  replay_id?: string;
  at?: string;
  action?: { kind?: string; button?: string; clickCount?: number; text?: string; dy?: number };
  before?: ReplayImage;
  after?: ReplayImage;
  error?: string;
};

type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;

function replayOf(data: unknown): ReplayEvidence | null {
  if (!data || typeof data !== "object" || Array.isArray(data) || !("replay" in data)) return null;
  const value = data.replay;
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  return value as ReplayEvidence;
}

function replayActionText(replay: ReplayEvidence, t: Translate): string {
  const action = replay.action ?? {};
  if (action.kind === "type") return t("computerReplayType", { text: action.text ?? "" });
  if (action.kind === "scroll") return t("computerReplayScroll", { dy: String(action.dy ?? 0) });
  const button = action.button === "right" ? t("computerReplayRight") : t("computerReplayLeft");
  return t("computerReplayClick", { button, count: String(action.clickCount ?? 1) });
}

function DesktopReplay({ replay }: { replay: ReplayEvidence }) {
  const t = useI18n();
  const qc = useQueryClient();
  const [broken, setBroken] = React.useState<Record<string, boolean>>({});
  const clear = useMutation({
    mutationFn: () => clearAgentReplay(String(replay.session_id)),
    onSuccess: () => qc.invalidateQueries({ queryKey: agentKeys.messages(replay.session_id) }),
  });
  const image = (which: "before" | "after") => {
    const evidence = replay[which];
    if (!evidence?.url || broken[which]) {
      return (
        <div className="grid min-h-[88px] place-items-center rounded-md border border-border bg-secondary/40 px-2 text-center text-ui-xs text-muted-foreground">
          {t("computerReplayCleared")}
        </div>
      );
    }
    return (
      <img
        src={agentReplayImageUrl(String(replay.session_id), String(replay.replay_id), which)}
        alt={which === "before" ? t("computerReplayBefore") : t("computerReplayAfter")}
        className="max-h-[240px] w-full rounded-md border border-border object-contain"
        onError={() => setBroken((current) => ({ ...current, [which]: true }))}
      />
    );
  };
  return (
    <div className="flex min-w-0 flex-col gap-2" data-computer-replay={replay.replay_id}>
      <div className="flex min-w-0 items-center justify-between gap-2">
        <span className="text-ui-2xs uppercase tracking-[0.04em] text-muted-foreground">{t("computerReplayTitle")}</span>
        {replay.session_id && replay.replay_id ? (
          <Hint label={clear.isError ? t("computerReplayClearFailed") : undefined}>
            <Button
              variant="inline"
              className="shrink-0"
              loading={clear.isPending}
              onClick={() => clear.mutate()}
            >
              {clear.isPending ? t("computerReplayClearing") : t("computerReplayClear")}
            </Button>
          </Hint>
        ) : null}
      </div>
      <div className="grid min-w-0 grid-cols-2 gap-2">
        <div className="flex min-w-0 flex-col gap-1">
          <span className="text-ui-2xs text-muted-foreground">{t("computerReplayBefore")}</span>
          {image("before")}
        </div>
        <div className="flex min-w-0 flex-col gap-1">
          <span className="text-ui-2xs text-muted-foreground">{t("computerReplayAfter")}</span>
          {image("after")}
        </div>
      </div>
      <span className="text-ui-xs text-muted-foreground">
        {replayActionText(replay, t)}
        {replay.at ? ` · ${new Date(replay.at).toLocaleTimeString()}` : ""}
      </span>
      {replay.error ? (
        <FailureCard
          size="inline"
          status="failed"
          title={t("computerReplayFailed")}
          summary={replay.error}
        />
      ) : null}
    </div>
  );
}

/**
 * 行首那个图标。有确认卡、而卡已经有了结论时**以卡为准**:卡作废(这一轮结束 / 后端重启)时工具那边
 * 永远等不到结束事件,`tool.status` 会一直停在 running —— 按它画就是一个永远转着的圈,
 * 右边却写着「这一轮已经结束,卡已作废」。还没结论(没卡 / 等决定 / 批了在跑)才看工具自己的状态。
 */
function toolMarker(
  tool: ToolCall,
  decision: Confirmation | null | undefined,
  job: Job | null | undefined,
  resultFailed: boolean,
): { icon: LucideIcon; className?: string } {
  if (resultFailed) return { icon: CircleAlert, className: "text-destructive" };
  switch (decision?.status) {
    case "rejected":
    case EXPIRED:
      return { icon: X };
    case "failed":
      return { icon: CircleAlert, className: "text-destructive" };
    case "unknown":
      return { icon: CircleHelp, className: "text-warning" };
    case "executed":
      // 卡的 executed 只说明「卡执行完了」。异步工具在这一步只是把任务交给后台：
      // 任务 failed / 还在跑时画绿色勾，等于替一个还没跑完（或已经失败）的活宣布成功。
      if (job?.status === "failed") return { icon: CircleAlert, className: "text-destructive" };
      if (job?.status === "cancelled") return { icon: X };
      if (job?.status === "queued" || job?.status === "running") return { icon: Loader2 };
      if (job?.status === "succeeded") return { icon: Check, className: "text-success" };
      if (job === null) return { icon: Clock };
      return { icon: Check, className: "text-success" };
  }
  if (job?.status === "failed") return { icon: CircleAlert, className: "text-destructive" };
  if (job?.status === "cancelled") return { icon: X };
  if (job?.status === "queued") return { icon: Clock };
  if (tool.status === "running" || job?.status === "running") return { icon: Loader2 };
  if (tool.status === "error") return { icon: CircleAlert, className: "text-destructive" };
  if (job === null) return { icon: Clock };
  return { icon: Check, className: "text-success" };
}

const JOB_STATUSES = new Set(["queued", "running", "succeeded", "failed", "cancelled"]);

/**
 * 异步工具的结果通常是 `{ job_id }`；有些工具（例如 `transcribe_asset`）直接把完整的 job 记录
 * 交回来，只有 `id`，没有 `job_id`。两者都是「任务已提交」，不是「任务成功」：必须拿 id 去轮询，
 * 否则一个 `status: queued` 的结果会被画成绿色勾。
 *
 * 只认带 job 形状的 `id`：有 `kind`、有 job 状态，并且带 `progress` / `created_at` / `updated_at`
 * 之一。普通的 `{id, kind}` 实体不会被误当成 job。
 */
function jobIdOf(value: unknown): string | null {
  if (!value || typeof value !== "object") return null;
  const record = value as Record<string, unknown>;
  const one = typeof record.job_id === "string" ? record.job_id.trim() : "";
  if (one) return one;
  const many = Array.isArray(record.job_ids) ? record.job_ids.find((id) => typeof id === "string" && id.trim()) : null;
  if (typeof many === "string") return many.trim();
  const id = typeof record.id === "string" ? record.id.trim() : "";
  const shaped =
    Boolean(id)
    && typeof record.kind === "string"
    && typeof record.status === "string"
    && JOB_STATUSES.has(record.status)
    && ("progress" in record || "created_at" in record || "updated_at" in record);
  return shaped ? id : null;
}

/** 工具明细里的一个区:标题一行,内容一组。输入和输出因此有同一套层级,而不是一串无名块。 */
function ToolSection({ label, name, children }: { label: string; name: string; children: React.ReactNode }) {
  return (
    <section className="grid min-w-0 gap-2" data-tool-section={name}>
      {/* 横线夹着区名:输入 / 输出是两段,不是两个贴在内容左上角的小标签。 */}
      <div className="flex min-w-0 items-center gap-2" data-tool-section-heading={name}>
        <span aria-hidden className="h-px flex-1 bg-border" />
        <span className="shrink-0 text-ui-sm font-semibold uppercase tracking-[0.08em] text-foreground">{label}</span>
        <span aria-hidden className="h-px flex-1 bg-border" />
      </div>
      {children}
    </section>
  );
}

/** 原始 JSON 是兜底,不是主界面:默认收起,需要排查时再展开。 */
function RawJsonDetails({ label, code, defaultOpen = false }: { label: string; code: string; defaultOpen?: boolean }) {
  return (
    <details className="group min-w-0 text-ui-xs" open={defaultOpen || undefined}>
      <summary className="w-fit cursor-pointer select-none text-muted-foreground hover:text-foreground">{label}</summary>
      <HighlightedCode
        code={code}
        className="mt-1.5 max-h-[220px] rounded-md border border-border bg-panel px-2 py-1.5 text-ui-xs text-foreground"
      />
    </details>
  );
}

function ToolCallCard({ tool }: { tool: ToolCall }) {
  const t = useI18n();
  //: 这次调用开的确认卡(没有就是 null)。等决定时卡就摆在这一行下面;有了结论只剩行里那一句状态。
  const decision = useToolCallConfirmation(tool.id);
  // Structure first: the runtimes hand us the result pre-stringified, so without unwrapping
  // there is nothing to render but the string.
  const data = React.useMemo(() => toolResultData(tool.result), [tool.result]);
  //: 异步工具只把任务 id 交回来;任务本身的成败要另外看。没有 job_id 的工具不查。
  const jobId = React.useMemo(() => jobIdOf(data), [data]);
  const job = useJob(jobId, { interval: 1500, enabled: Boolean(jobId) });
  const jobStatus = job.data?.status;
  const jobAssetIds = React.useMemo(
    () => (job.data?.result ? [...collectAssetIds(job.data.result)] : []),
    [job.data],
  );
  const jobFailed = jobStatus === "failed";
  const jobCancelled = jobStatus === "cancelled";
  const jobActive = jobStatus === "queued" || jobStatus === "running";
  //: 有些工具把失败作为**结果**交回来(HTTP 200 + `{error}`),sidecar 那边不是异常。
  //: 这时只看 tool.status 会画成成功;结果里的 error 才是事实。
  const resultError =
    data && typeof data === "object" && !Array.isArray(data) && typeof (data as Record<string, unknown>).error === "string"
      ? String((data as Record<string, unknown>).error).trim()
      : "";
  //: 用户拒了 / 卡作废了:工具那边是「失败」(sidecar 抛的是「用户拒绝了该操作」),但这不是出了错 ——
  //: 是他做的决定。不标红、不自动摊开那句错误。
  const declined = decision?.status === "rejected" || decision?.status === EXPIRED;
  const resultFailed = Boolean(resultError) && !declined;
  const failed = (tool.status === "error" && !declined) || resultFailed;
  const marker = toolMarker(tool, decision, jobId ? (job.data ?? null) : undefined, resultFailed);
  //: 默认折叠:失败的原因不在明细里,在这一行下面那张失败展示里(不跟着折叠)。
  const [open, setOpen] = React.useState(false);
  // 明细里也去噪:workspace_id 那几个占的行常常比真正的参数还多,而它们对读的人没有任何意义。
  const cleanArgs = React.useMemo(() => withoutNoise(tool.args), [tool.args]);
  const argText = format(cleanArgs);
  //: 输入不是一块 JSON:按确认卡同一套规则摊成可读字段。原始 JSON 留在折叠里兜底。
  const inputFields = React.useMemo(() => payloadFields(cleanArgs), [cleanArgs]);
  const replay = React.useMemo(() => replayOf(data), [data]);
  const spilled = spilledChars(tool.result);
  //: 这一页认得这次的结果(工作台「助手」的诊断、新标签页):画这一页给的,但仍属于这次工具调用的明细。
  const pageViews = React.useContext(AgentPageViewsContext);
  const pageCard = tool.status === "error" || !pageViews ? null : pageViews.toolResult(tool.name, data);
  const hasPageCard = pageCard !== null;
  //: 失败已经在输出区用一行说清楚;再摆一张摘要卡会把 status/message/error 说第二遍。
  const card = tool.status === "error" || replay || failed ? null : <ToolResultCard value={data} />;
  // 富卡认得出这份数据的形状时,**下面那块裸 JSON 就是同一份东西再摆一遍**。
  // 判据用 detectShape 而不是 card:card 是 JSX 元素,恒为真。
  const richShape = !replay && tool.status !== "error" && detectShape(data) !== null;
  const resultText = richShape || failed || Boolean(replay) ? null : format(data ?? tool.result);
  const rawResult = data == null && tool.result == null ? null : format(data ?? tool.result);
  // 富卡也算"有内容" —— 少了它这一项,一个「参数就是摘要 + 结果是富卡」的调用会算成没内容,
  // 整行不可展开,而那张富卡就永远看不到了。原注释警告过的正是这个陷阱(card 恒为真不能当判据),
  // 现在有了 richShape 这个真正的布尔值。
  const elapsed =
    typeof tool.usage?.duration_seconds === "number" ? formatElapsedSeconds(tool.usage.duration_seconds) : null;
  //: 输入素材(引用、原图)和输出素材分开摆:前者属于「输入」,后者才是这一步做出来的东西。
  const inputAssetIds = React.useMemo(
    () => (tool.status === "error" ? [] : [...collectAssetIds(tool.args)]),
    [tool.args, tool.status],
  );
  const outputAssetIds = React.useMemo(() => {
    if (tool.status === "error") return [];
    const input = new Set(inputAssetIds);
    return [...new Set([...collectAssetIds(data), ...jobAssetIds])].filter((id) => !input.has(id));
  }, [data, inputAssetIds, jobAssetIds, tool.status]);

  // **成功时不写「已完成」** —— 那个 ✓ 已经说过一遍了,再写一次只是在占地方。
  // 运行中和失败时保留:那两个词带的信息,图标传达不了全部(尤其失败,它要把视线拉过去)。
  // 开了确认卡的调用改说卡走到了哪一步:「已批准 · 已执行」比一个 ✓ 多说了一件事 —— 这一步是问过人的。
  // **异步任务不能沿用这句话**:卡的 executed 只代表「任务已提交」,任务本身可能还在跑或已经失败。
  const decisionFailed = decision?.status === "failed";
  const jobFailure = jobFailed && job.data
    ? {
        summary: job.data.error_summary || job.data.error || job.data.message || t("toolFailed"),
        detail: job.data.error_detail ?? null,
        fix: job.data.error_hint ?? null,
        copyText: job.data.error ?? "",
      }
    : null;
  const jobStatusText = jobId && !resultFailed
    ? jobFailed
      ? null
      : jobCancelled
        ? t("toolJobCancelled")
        : jobStatus === "queued"
          ? t("toolQueued")
          : jobStatus === "running"
            ? t("toolRunning")
            : job.data
              ? null
              : t("toolJobSubmitted")
    : null;
  const statusWord = jobId
    ? jobStatusText
    : resultFailed || decisionFailed
      ? null
      : decision
        ? null
        : tool.status === "running"
          ? t("toolRunning")
          : null;
  const statusText = jobId
    ? jobStatusText
    : decision && !decisionFailed
      ? <span data-decision={decision.status}>{decisionWord(decision, t)}</span>
      : statusWord;
  //: 出了什么事:批准后执行失败的看确认卡(后端摘好的那一句和原文),工具自己挂了看它交回的那段话;
  //: 异步任务的话,看任务本身的状态。
  const failure = decisionFailed && decision.error
    ? { summary: decision.error_summary || decision.error, detail: decision.error_detail ?? null, fix: decision.error_hint ?? null,
        copyText: decision.error }
    : resultFailed
      ? rawFailureFields(resultError, t("toolFailed"))
      : failed
        ? rawFailureFields(format(data ?? tool.result) ?? "", t("toolFailed"))
        : jobFailure;
  const hasInput = Boolean(argText || inputAssetIds.length > 0);
  const hasOutput = Boolean(resultText || richShape || hasPageCard || failure || outputAssetIds.length > 0 || replay);
  const hasBody = Boolean(hasInput || hasOutput);
  // 页面专用结果和失败原因原先作为工具行的兄弟卡一直摊开,看起来像第二条消息。
  // 现在它们进这次调用的明细,**只有失败 / 这一页认得的可操作结果**自动展开 —— 不藏住需要处理的东西。
  //: 做出来的素材不自动摊开这一行(也不进答案区,见 resultDocument):一条长对话里每一步的
  //: 产出都自动展开,历史就会被一墙成品卡填满;碰过的素材点开明细照样看得到,
  //: `show_widget` 的小界面同理,在明细里,不抢正文的位置。
  const revealResult = hasPageCard || Boolean(failure);
  React.useEffect(() => {
    if (revealResult) setOpen(true);
  }, [revealResult]);

  return (
    // 一次工具调用是对话里的**一条行内标记**,不是一张与正文并列的卡片 —— 所以用 Marker:
    // 折叠态就是安静的一行(没有填充、没有整圈边框),不再和旁边的正文抢分量;展开的明细挂在
    // 一条左竖线下面,读起来是"这一步的细节",而不是又一个内容块。
    <div
      className="w-full min-w-0"
      data-tool-call={tool.id}
      data-tool-status={
        resultFailed || jobFailed ? "error" : jobCancelled ? "cancelled" : jobActive ? "running" : jobId ? "submitted" : tool.status
      }
    >
      <Marker
        asChild
        className={cn(
          AGENT_ROW_CLASS,
          "transition-colors duration-100",
          hasBody && "enabled:cursor-pointer enabled:hover:bg-muted",
        )}
      >
        <button
          type="button"
          onClick={() => hasBody && setOpen((value) => !value)}
          aria-expanded={hasBody ? open : undefined}
          disabled={!hasBody}
        >
          <MarkerIcon className={cn("inline-flex items-center justify-center", marker.className)}>
            <marker.icon className={cn(AGENT_ROW_ICON_CLASS, marker.icon === Loader2 && "animate-mosael-spin")} />
          </MarkerIcon>
          <MarkerContent className="flex min-w-0 flex-1 items-baseline gap-1.5">
            <Truncate className="min-w-0 shrink font-mono text-foreground">{tool.name}</Truncate>
            {/* 折叠态只读工具名。参数摘要是展开后的「输入」区该说的事 ——
                把模型名、项目名、UUID 挂在名字右边,让一行工具标记看起来像两列数据。 */}
            <span className="min-w-0 flex-1" aria-hidden />
            <span className="flex-none pl-1.5 text-ui-xs">
              {statusText}
              {statusText && elapsed && " · "}
              {elapsed && <span className="tabular-nums">{elapsed}</span>}
            </span>
          </MarkerContent>
          {/* 右侧只留展开箭头。状态词和耗时此前排在这儿,和左边的名字之间隔着一整片空白 ——
              一行里两组字各自贴边,中间那段空是最先被看见的东西,而它什么都不是。 */}
          {hasBody && (
            <ChevronRight
              className={cn("size-3 flex-none transition-transform duration-100", open && "rotate-90")}
              aria-hidden
            />
          )}
        </button>
      </Marker>
      {/* 这次调用前后跑过的 hook(ADR 0126 决定 4):拦下的那句原因就在这一行下面。 */}
      <ToolHookRuns toolCallId={tool.id} />
      {/* 等人拍板的卡就摆在发起它的这一行下面 —— 不是统一堆在对话末尾。 */}
      {decision?.status === "pending" ? (
        <div className="mt-1.5 min-w-0">
          <PendingConfirmationCard item={decision} />
        </div>
      ) : null}
      {/* 明细挂在左竖线下。富结果卡**跟着折叠走** —— 它此前在 open 之外,于是折叠只收得起
          原始 JSON,而真正占版面的那几十行结果一直摊着:头上明明有个收拢箭头,点了却不动。
          结果可能几十条 → 封顶高度、内部滚动,别把一步撑到几屏高。 */}
      {open && hasBody && (
        <div
          className={cn(AGENT_ROW_BODY_CLASS, "mt-1 flex min-w-0 flex-col gap-2")}
          data-tool-details=""
        >
          {/* 输入、输出各占一个区,顺序固定;原始数据只作为兜底折叠在区内。 */}
          {hasInput && (
            <ToolSection label={t("toolInput")} name="input">
              {inputFields.length > 0 ? <FieldList fields={inputFields} /> : null}
              {inputAssetIds.length > 0 && <MediaPreviewGrid assetIds={inputAssetIds} />}
              {argText && (
                inputFields.length > 0 ? (
                  <RawJsonDetails label={t("toolRawInput")} code={argText} />
                ) : (
                  <HighlightedCode
                    code={argText}
                    className="max-h-[220px] rounded-md border border-border bg-panel px-2 py-1.5 text-ui-xs text-foreground"
                  />
                )
              )}
            </ToolSection>
          )}
          {hasOutput && (
            <ToolSection label={t("toolOutput")} name="output">
              {failure ? (
                <FailureCard
                  size="inline"
                  lines={2}
                  title={decisionFailed ? decisionWord(decision, t) : t("toolFailed")}
                  {...failure}
                  data-tool-failure={tool.id}
                />
              ) : null}
              {hasPageCard ? pageCard : card && <div className="max-h-[360px] min-w-0 overflow-y-auto overflow-x-hidden">{card}</div>}
              {outputAssetIds.length > 0 && (
                //: `reveal`:每张卡带一颗「在素材库中打开」—— 做出来的东西的出口要跟着过来。
                <MediaPreviewGrid assetIds={outputAssetIds} reveal />
              )}
              {spilled !== null && (
                <p className="text-ui-xs text-muted-foreground" data-tool-spilled="">
                  {t("toolResultSpilled").replace("{chars}", spilled.toLocaleString())}
                </p>
              )}
              {rawResult && (
                <RawJsonDetails label={t("toolRawResult")} code={rawResult} defaultOpen={Boolean(resultText)} />
              )}
              {replay ? <DesktopReplay replay={replay} /> : null}
            </ToolSection>
          )}
        </div>
      )}
    </div>
  );
}

/** 一轮里的工具调用序列,竖排成「任务步骤」(带左侧连接轨)。 */
export function ToolCalls({ tools }: { tools: ToolCall[] | undefined }) {
  if (!tools || tools.length === 0) return null;
  return (
    // 字号挂在容器上:行的根是 <button>,而全局那条 `button { font: inherit }` 会把根上的
    // 字号吃掉(同一段坑见 agentRow.ts 里 AGENT_ROW_TEXT_CLASS 的说明)。
    <div className={cn("flex w-full min-w-0 flex-col gap-1 self-stretch", AGENT_ROW_TEXT_CLASS)}>
      {tools.map((tool) =>
        // 读技能那一步不是一行原始 JSON:说「用了技能:X」,点开是它的做法(ADR 0040 §4)。失败的照普通工具行画,原因看得见。
        tool.name === "use_skill" && tool.status !== "error" ? (
          <SkillUseRow key={tool.id} tool={tool} />
        ) : (
          <ToolCallCard key={tool.id} tool={tool} />
        ),
      )}
    </div>
  );
}

/** `use_skill` 的回包里界面要的那几样(见后端 domain/agent/skills/runtime.use_skill)。 */
type SkillUse = { name?: string; title?: string; source?: string; instructions?: string; files?: { path: string }[] };

/**
 * 「用了技能:做带货短视频」。折叠时就这一句,点开看智能体读到的那份做法 —— 来源、正文、带的文件。
 *
 * 和工具行同一套形状(Marker):它也是「这一步做了什么」,只是这一步值得用人话说出来 —— 一个 `use_skill`
 * 加一串 JSON 对用户没有意义,「它照着哪份做法在做」才有。
 */
function SkillUseRow({ tool }: { tool: ToolCall }) {
  const t = useI18n();
  const [open, setOpen] = React.useState(false);
  const data = React.useMemo(() => toolResultData(tool.result), [tool.result]) as SkillUse | null;
  const requested = (tool.args as { name?: string } | undefined)?.name ?? "";
  const title = data?.title || data?.name || requested;
  const running = tool.status === "running";
  const body = data?.instructions ?? "";
  return (
    <div className="w-full min-w-0" data-tool-call={tool.id} data-skill-use={data?.name ?? requested}>
      <Marker
        asChild
        className={cn(AGENT_ROW_CLASS, "transition-colors duration-100", body && "enabled:cursor-pointer enabled:hover:bg-muted")}
      >
        <button type="button" onClick={() => body && setOpen((value) => !value)} aria-expanded={body ? open : undefined} disabled={!body}>
          <MarkerIcon className="inline-flex items-center justify-center text-primary">
            {running ? <Loader2 className={cn(AGENT_ROW_ICON_CLASS, "animate-mosael-spin")} /> : <Sparkles className={AGENT_ROW_ICON_CLASS} />}
          </MarkerIcon>
          <MarkerContent className="flex min-w-0 flex-1 items-baseline gap-1.5">
            <Truncate className="min-w-0 flex-1 text-foreground">
              {(running ? t("skillUsing") : t("skillUsed")).replace("{name}", title)}
            </Truncate>
            {data?.source && <span className="flex-none pl-1.5 text-ui-xs">{data.source}</span>}
          </MarkerContent>
          {body && (
            <ChevronRight className={cn("size-3 flex-none transition-transform duration-100", open && "rotate-90")} aria-hidden />
          )}
        </button>
      </Marker>
      {open && body && (
        <div className={cn(AGENT_ROW_BODY_CLASS, "mt-1 grid min-w-0 gap-2")} data-slot="skill-body">
          <div className="max-h-[360px] min-w-0 overflow-y-auto overflow-x-hidden text-ui-sm">
            <AgentMarkdown>{body}</AgentMarkdown>
          </div>
          {(data?.files?.length ?? 0) > 0 && (
            <p className="m-0 text-ui-xs text-muted-foreground">
              {t("skillUsedFiles").replace("{files}", (data?.files ?? []).map((file) => file.path).join("、"))}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** 父会话里实际画出来的工具调用 id。子智能体的步骤只在子会话里画,不能把确认卡挂回父会话。 */
export function toolCallIds(timelines: Iterable<AgentTimelineItem[] | undefined>): Set<string> {
  const ids = new Set<string>();
  for (const timeline of timelines) {
    for (const item of timeline ?? []) {
      if (item.type === "tool" && item.tool?.id) ids.add(item.tool.id);
    }
  }
  return ids;
}

export function agentTurnParts(
  timeline: AgentTimelineItem[] | undefined,
): AgentTimelineItem[] {
  if (!timeline?.length) return [];
  const parts: AgentTimelineItem[] = [];
  for (const item of timeline) {
    if (item.type === "text") {
      parts.push({ type: "text", text: item.text });
    } else if (item.type === "thinking") {
      parts.push({ type: "thinking", text: item.text, done: item.done, duration_seconds: item.duration_seconds });
    } else if (item.type === "subtool") {
      parts.push({ type: "subtool", parent_id: item.parent_id, tool: item.tool });
    } else if (item.type === "hook") {
      parts.push({ type: "hook", hook: item.hook });
    } else {
      parts.push({ type: "tool", tool: item.tool });
    }
  }
  return parts;
}


/**
 * 后台任务回执的**结构化事实**(后端 receipts.receipt_payload)。收进步骤里只需要这几格;
 * 界面按当前语言重排,不读给模型读的那句 `content`。
 */
export type FoldedReceipt = { id: string; payload?: unknown };

type TurnBlock =
  | { type: "tools"; tools: ToolCall[] }
  | { type: "thinking"; text: string; done?: boolean; duration_seconds?: number }
  | { type: "text"; text: string }
  /** 被智能体接住的后台任务回执:它不在对话里单独占一条,而是这一轮的第一步(见 receiptWasCaught)。 */
  | { type: "receipts"; receipts: readonly FoldedReceipt[] }
  /** 不绑工具调用的 hook(一轮开始、答完),时间线上单独一行。 */
  | { type: "hook"; hook: HookRun };

/**
 * 把一轮的时间线切成**渲染块**,并且把**连着的工具调用并成一块**。
 *
 * 之前每个工具各自成块,于是三步连着调用时,它们之间用的是外层那个「块与块」的 gap-2
 * —— 和"一段正文之后跟一张卡"同一个间距。结果是三个本该读成一串步骤的东西,被摊成三条
 * 互不相干的行:ToolCalls 里那句"竖排成任务步骤"的设计从来没生效过,它内部的 gap-1 也
 * 一直是死代码(每次只传一个工具进去)。
 *
 * subtool 属于子智能体自己的会话。它仍保存在父时间线中作为流式传输与诊断载体,但不能在
 * 父对话里画成任务卡；子会话由 SubagentPanel 按 parent_id 接走。
 */
export function turnBlocks(timeline: AgentTimelineItem[] | undefined): TurnBlock[] {
  const blocks: TurnBlock[] = [];
  const attached = toolHookRuns(timeline);
  for (const item of agentTurnParts(timeline)) {
    if (item.type === "hook") {
      // 绑着这一轮里某次工具调用的,由那一行自己画(见 toolHookRuns);别的单独一行。
      if (!attached.has(item.hook.tool_call_id ?? "")) blocks.push({ type: "hook", hook: item.hook });
      continue;
    }
    if (item.type === "tool" && item.tool) {
      const last = blocks[blocks.length - 1];
      if (last?.type === "tools") last.tools.push(item.tool);
      else blocks.push({ type: "tools", tools: [item.tool] });
    } else if (item.type === "thinking") {
      blocks.push({ type: "thinking", text: item.text, done: item.done, duration_seconds: item.duration_seconds });
    } else if (item.type === "text" && item.text.trim()) {
      blocks.push({ type: "text", text: item.text });
    }
  }
  return blocks;
}

/**
 * 思考块。
 *
 * **进行中展开、结束后收起** —— Claude / Codex 都是这个形态:思考在发生时是有用的进度感,
 * 结束后它就是噪音,把答案挤到屏幕外。折叠标题保留下来是因为"它想过"本身是信息,
 * 而且用户随时可以翻回去看。
 *
 * 思考不进正文:它不是回答,复制按钮不该把它一起复制走,落库也不该混进消息内容。
 */
function ThinkingBlock({ text, done, durationSeconds }: { text: string; done?: boolean; durationSeconds?: number }) {
  const t = useI18n();
  const [open, setOpen] = React.useState(!done);
  // 从"思考中"变成"已结束"时自动收起;用户手动展开过的不再强行改动。
  const wasDone = React.useRef(done);
  React.useEffect(() => {
    if (!wasDone.current && done) setOpen(false);
    wasDone.current = done;
  }, [done]);

  return (
    // **和工具调用同一套形状**(Marker):折叠态就是安静的一行,展开的正文挂在一条左竖线下。
    //
    // 此前它是一个虚线框 + 背景 + 内边距的块 —— 而折叠着的「已思考」什么都没说,却比旁边
    // 真正有内容的工具行重得多。同一段对话里两种同级的东西用两套形状,读的人会以为它们
    // 是两类不同的事,而它们都只是"这一步做了什么"。
    <div className="w-full min-w-0">
      <FoldRow
        icon={done ? <Brain className={AGENT_ROW_ICON_CLASS} /> : <Loader2 className={cn(AGENT_ROW_ICON_CLASS, "animate-mosael-spin")} />}
        label={done ? t("agentThought") : t("agentThinking")}
        /* 用时:后端在这段思考收起时记下(domain/agent/stream._close_open_thinking);还在想的时候没有,不显示。 */
        elapsed={done && typeof durationSeconds === "number" ? formatElapsedSeconds(durationSeconds) : null}
        open={open}
        onToggle={text ? () => setOpen((value) => !value) : null}
      />
      {open && text && (
        <div className={cn(AGENT_ROW_BODY_CLASS, "mt-1")}>
          <p className="m-0 whitespace-pre-wrap text-ui-sm leading-[1.6] text-muted-foreground">{text}</p>
        </div>
      )}
    </div>
  );
}

/**
 * 一轮回答里「过程」和「结果」的分界:**末尾连着的正文是结果,前面的全是过程**。
 *
 * 过程是智能体怎么做到的 —— 思考、工具调用、中途说的「我先查一下素材」;结果是它最后交给你的那段话。
 * 判据只看形状:最后一个非正文块之后的正文。中途那几句话夹在工具中间,读起来是旁白,不是答案;
 * 还在跑的时候也照这个切 —— 正在流出来的那段正文先当结果画,接着又调了工具,它就落回过程里。
 */
export function splitTurn(blocks: TurnBlock[]): { process: TurnBlock[]; result: TurnBlock[] } {
  let cut = blocks.length;
  //: 答完之后跑的 hook(`turn_end`)在时间线上排在最后那段正文后面,但它是过程,不是结果 ——
  //: 越过它往前找,它自己归进过程那一侧,最后那段正文照旧是答案。
  while (cut > 0 && (blocks[cut - 1].type === "text" || isTurnEndHook(blocks[cut - 1]))) cut -= 1;
  const tail = blocks.slice(cut);
  return {
    process: [...blocks.slice(0, cut), ...tail.filter(isTurnEndHook)],
    result: tail.filter((block) => !isTurnEndHook(block)),
  };
}

function isTurnEndHook(block: TurnBlock): boolean {
  return block.type === "hook" && block.hook.moment === "turn_end";
}

/** 这一轮里绑着工具调用的 hook,按调用 id 分好。只认时间线里真有那张工具卡的 —— 子智能体那几步的 hook 没有父卡可挂,单独成行。 */
export function toolHookRuns(timeline: AgentTimelineItem[] | undefined): Map<string, HookRun[]> {
  const toolIds = new Set((timeline ?? []).flatMap((item) => (item.type === "tool" && item.tool?.id ? [item.tool.id] : [])));
  const runs = new Map<string, HookRun[]>();
  for (const item of timeline ?? []) {
    if (item.type !== "hook" || !item.hook.tool_call_id || !toolIds.has(item.hook.tool_call_id)) continue;
    runs.set(item.hook.tool_call_id, [...(runs.get(item.hook.tool_call_id) ?? []), item.hook]);
  }
  return runs;
}

export type ResultDocItem =
  | { kind: "text"; text: string }
  | { kind: "widget"; widget: AgentWidget };

/**
 * **答案文档 = 智能体最后那段正文 + 它主动要展示的小界面**(维护者 2026-10-22)。
 *
 * 「答案区显示什么」是**智能体自己的决定**,不是渲染器的固定规则:
 *
 * - 要放图:在正文里写 `![说明](mosael-asset:<asset_id>)`,渲染前换成本地可取的地址;
 * - 要放一小块交互界面:调 `show_widget` —— 那个工具的契约就是「把这个拿给用户看」,所以它画在
 *   **答案里**(按时间线顺序和正文交织),不是埋进折叠的「已处理 · N 步」里;
 * - 工具**碰过 / 跑出来**的素材(生成任务的产物、回执带来的图)不自动摆进答案:要不要给人看,
 *   由它在正文里写引用决定。把「工具一产出就挂到答案下面」当固定规则是错的。
 */
export function resultDocument(blocks: TurnBlock[]): ResultDocItem[] {
  const { result } = splitTurn(blocks);
  const doc: ResultDocItem[] = [];
  for (const block of blocks) {
    if (block.type === "text") {
      if (result.includes(block) && block.text.trim()) doc.push({ kind: "text", text: block.text });
    } else if (block.type === "tools") {
      for (const tool of block.tools) {
        const widget = widgetOfTool(tool);
        if (widget) doc.push({ kind: "widget", widget });
      }
    }
  }
  return doc;
}

/**
 * 被智能体接住的后台任务回执 —— 折叠在「已处理 · N 步」里的一行,点开是任务详情。
 *
 * 为什么在这里:回执是那一轮的**由头**(后端把回执交给智能体,它随后说的那句话就是结论),
 * 所以它属于那一轮的步骤,而不是对话里另一条消息。**失败卡不在这一档**:带「查看任务 / 前往结果 /
 * 重新取回」的那张卡只留给**没被接住**的回执(见 ChatBubble.receiptWasCaught)。
 *
 * 行上不读 `content`(那是给模型读的、落库时冻结语言的一句),而是拿 payload 里的事实按当前语言重排。
 */
function ReceiptSteps({ receipts }: { receipts: readonly FoldedReceipt[] }) {
  return (
    <div className="grid gap-1" data-turn-receipts="">
      {receipts.map((receipt) => (
        <ReceiptStep key={receipt.id} receipt={receipt} />
      ))}
    </div>
  );
}

function ReceiptStep({ receipt }: { receipt: FoldedReceipt }) {
  const t = useI18n();
  const { kindOf } = useJobKinds();
  const payload = (receipt.payload ?? {}) as {
    job_id?: unknown;
    kind?: unknown;
    status?: unknown;
    subject?: unknown;
  };
  const kind = kindOf(typeof payload.kind === "string" ? payload.kind : "");
  const status = typeof payload.status === "string" ? payload.status : "";
  const subject = typeof payload.subject === "string" ? payload.subject.trim() : "";
  const jobId = typeof payload.job_id === "string" ? payload.job_id : "";
  const [detailJob, setDetailJob] = React.useState<JobSummary | null>(null);
  //: 详情现取(回执只带 job id);取不到由全局 mutation 兜底说一声,不是点了一下什么都没发生。
  const openTask = useMutation({
    mutationFn: () => getJob(jobId),
    onSuccess: (job) => setDetailJob(job),
  });

  return (
    <div className="w-full min-w-0">
      {/* 一行安静的步骤(ghost 档),点开是任务详情。不用原生 <button>:那是按钮,就该是 Button
          (档位、转圈、焦点圈、悬停说明都由它给 —— 见 design/nativeButtons.test.ts)。 */}
      <Button
        variant="ghost"
        size="xs"
        className="w-full min-w-0 justify-start gap-1.5 font-normal"
        loading={openTask.isPending}
        disabled={!jobId}
        onClick={() => jobId && openTask.mutate()}
        data-receipt-step={jobId}
      >
        <JobKindIcon meta={kind} size={12} />
        {/* 整句左组吃满剩余、内部截断:「后台任务 · 工作流 · 新工作流……」。主题是短语的
            末尾从句,不独立成栏 —— 单独占一栏读起来就是个来路不明的中间元素(维护者截图)。
            状态不吃 flex,永远钉在右缘。 */}
        <span className="flex min-w-0 flex-1 items-center gap-1.5">
          <span className="flex-none">{t("chatJobsTitle")}</span>
          {kind.label ? (
            <>
              <span className="flex-none text-muted-foreground" aria-hidden>·</span>
              <span className="flex-none">{kind.label}</span>
            </>
          ) : null}
          {subject ? (
            <>
              <span className="flex-none text-muted-foreground" aria-hidden>·</span>
              <Truncate className="text-muted-foreground">{subject}</Truncate>
            </>
          ) : null}
        </span>
        {status ? (
          <span className="flex-none text-ui-xs text-muted-foreground">{runStatusText(t, status)}</span>
        ) : null}
      </Button>
      <JobDetailDialog job={detailJob} onClose={() => setDetailJob(null)} />
    </div>
  );
}

function TurnBlockView({ block, index }: { block: TurnBlock; index: number }) {
  if (block.type === "tools") {
    // 连成一串的工具步骤共用**一个** ToolCalls,于是它们之间是块内的 gap-1,
    // 而不是外层这个"块与块之间"的 gap —— 见 turnBlocks 的说明。
    return <ToolCalls key={`tools-${block.tools[0].id}-${index}`} tools={block.tools} />;
  }
  if (block.type === "receipts") {
    return <ReceiptSteps key={`receipts-${index}`} receipts={block.receipts} />;
  }
  if (block.type === "thinking") {
    return <ThinkingBlock text={block.text} done={block.done} durationSeconds={block.duration_seconds} />;
  }
  if (block.type === "hook") {
    return <HookRunRow run={block.hook} />;
  }
  // 补上和标记行同一份上下内缩(见 AGENT_TEXT_BLOCK_CLASS):不然"一个空行"会有三种宽度。
  const text = decodeByteFallback(block.text);
  return text.trim() ? (
    <div className={AGENT_TEXT_BLOCK_CLASS}>
      <AgentMarkdown>{text}</AgentMarkdown>
    </div>
  ) : null;
}

const NO_RECEIPTS: readonly FoldedReceipt[] = [];

/** 一段连续工具最多几张卡一折。33 步不折就是一墙；8 步一折还能看出这一段在做什么。 */
const STEP_GROUP_SIZE = 8;

/**
 * 一段连续工具。**折叠的是卡片明细，不是旁白**：旁白由外层按时间线直接摊开，
 * 这个组件只负责把一串工具收成「已处理 · N 步」。单张工具不折，保持一行直达。
 */
function ToolStepGroup({
  tools,
  active,
  failed,
  pending,
  last,
}: {
  tools: ToolCall[];
  /**
   * **这一组**还在进行:整轮在跑,且它仍是时间线的最后一块(后面没有思考、正文或别的工具块)。
   * 不能拿整轮的 `running` 代替 —— 那样一组早就做完、后面已经接上思考和正文了,标题还转圈写「处理中」。
   */
  active: boolean;
  failed: boolean;
  /** 组里有确认卡在等人拍板:照旧算进行中。 */
  pending: boolean;
  /** 整轮最后一个工具块的最后一组(失败时它摊着,看得见断在哪一步)。 */
  last: boolean;
}) {
  const t = useI18n();
  const [chosenOpen, setChosenOpen] = React.useState<boolean | null>(null);
  const busy = active || pending;
  const open = chosenOpen ?? (busy || (failed && last));
  if (tools.length === 1 && !busy && !(failed && last)) {
    return <ToolCalls tools={tools} />;
  }
  const total = tools.reduce((sum, tool) => sum + (typeof tool.usage?.duration_seconds === "number" ? tool.usage.duration_seconds : 0), 0);
  const label = (busy ? t("agentProcessRunning") : t("agentProcessDone")).replace("{n}", String(tools.length));
  const elapsed = !busy && total > 0 ? formatElapsedSeconds(total) : null;
  return (
    // **和思考、工具行同一套形状**(Marker 行):同一个字号、图标栏,耗时靠右、箭头在最右。此前它是通用的
    // Disclosure —— 箭头在左、耗时拼在标签里、字号大一档,夹在「已思考」和工具行之间像另一类东西。
    <div className="w-full min-w-0">
      <FoldRow
        icon={busy
          ? <Loader2 className={cn(AGENT_ROW_ICON_CLASS, "animate-mosael-spin")} />
          : <ListTree className={AGENT_ROW_ICON_CLASS} />}
        label={label}
        elapsed={elapsed}
        open={open}
        onToggle={() => setChosenOpen(!open)}
      />
      {open && (
        <div className={cn(AGENT_TURN_BLOCKS_CLASS, "ml-[13px] mt-1 border-l border-divider pl-1.5")} data-turn-process="">
          <ToolCalls tools={tools} />
        </div>
      )}
    </div>
  );
}

/**
 * 一轮回答：**旁白始终摊着，步骤按段折叠，结果留在最后**。
 *
 * 此前过程和结果是同一串块:一次调了十来个工具的回答,答案被挤在一屏工具行下面,要往下翻才找得到;
 * 生成的图挂在 `get_job` 那一行的明细里,和「查了一下任务」混在一起。
 *
 * - **过程**收成一行摘要「已处理 · 6 步 · 32 秒」,点开是原样的那串步骤。还在跑的时候它摊着、实时在长
 *   (「处理中 · 3 步」),这一轮有了结果它自己收起;用户手动开合过的就照他的来。
 * - 三种时候**不收**:跑失败了(要看得见断在哪一步)、没有结果(这一轮就停在过程里,收起来什么都不剩)、
 *   有确认卡在等人拍板(卡就挂在发起它的那一行下面,见 ToolCallCard;PendingDecisions 也按「那一行看得见」
 *   决定要不要在对话末尾再摆一张)。
 * - **结果就是那段正文**(维护者 2026-10-22):答案区显示什么由智能体自己决定 —— 它把要展示的图写成
 *   `![说明](mosael-asset:<asset_id>)`、要的小界面写成内嵌 HTML,这些都是流式正文的一部分,边流边画。
 *   `show_widget` 的小界面是**智能体主动要展示**的东西,画在答案里(和正文按时间线交织);
 *   工具碰过 / 跑出来的素材留在过程里,要不要给人看由它在正文里写引用决定。
 *
 * 过程只有一段思考时不套摘要:「已处理 · 1 步」包着「已思考」是同一件事说两遍,思考块自己会收起。
 */
export function AgentTurnContent({
  timeline,
  running = false,
  failed = false,
  foldedReceipts = NO_RECEIPTS,
}: {
  timeline?: AgentTimelineItem[];
  /** 这一轮还在跑(流式那一份)。 */
  running?: boolean;
  /** 这一轮以失败收场(消息带 error)。 */
  failed?: boolean;
  /** 被智能体接住的后台任务回执(见 ChatBubble.receiptWasCaught)。它们收进过程摘要里,不单独占一条消息。
   *  调用方要给稳定的数组:气泡是 memo 的。 */
  foldedReceipts?: readonly FoldedReceipt[];
}) {
  const citations = React.useMemo(() => collectCitations(timeline), [timeline]);
  const hookRuns = React.useMemo(() => toolHookRuns(timeline), [timeline]);
  const ordered = React.useMemo(
    () =>
      foldedReceipts.length > 0
        ? [{ type: "receipts" as const, receipts: foldedReceipts } as TurnBlock, ...turnBlocks(timeline)]
        : turnBlocks(timeline),
    [timeline, foldedReceipts],
  );
  const { process } = React.useMemo(() => splitTurn(ordered), [ordered]);
  /** 答案文档:正文和「做出来的素材」按时间线顺序交织 —— 结果在产出它的位置,不在末尾另起一块(见 resultDocument)。 */
  const doc = React.useMemo(() => resultDocument(ordered), [ordered]);
  const decisions = React.useContext(DecisionsContext);
  const hasResult = doc.length > 0;
  const toolGroups = React.useMemo(
    () => process.map((block, index) => ({
      block,
      index,
      groups: block.type === "tools"
        ? Array.from({ length: Math.ceil(block.tools.length / STEP_GROUP_SIZE) }, (_, start) =>
            block.tools.slice(start * STEP_GROUP_SIZE, (start + 1) * STEP_GROUP_SIZE))
        : [],
    })),
    [process],
  );
  const lastToolBlock = [...toolGroups].reverse().find((entry) => entry.groups.length > 0);

  return (
    // **间距由容器统一给**。此前每种块自带下外边距(思考 10px、工具卡 8px),而正文的
    // 末段被 `last-child:mb-0` 清零 —— 于是三种块之间的缝隙各不相同,正文后面紧跟一张卡时
    // 干脆贴在一起。grid + gap 一处说了算,也符合仓库里"纵向堆叠一律 grid/flex + gap"的约定。
    //
    // gap 之外还有一层:标记行自带 `py-1` 的热区,正文块没有,于是同一个 gap 在不同的邻居之间
    // 看着是三个值。正文块补上同一份内缩(AGENT_TEXT_BLOCK_CLASS),gap 相应收到 1.5 —— 加起来
    // 仍是原先最常见的那一档,只把"标记行挨着标记行"那 22px 收回来。
    // `grid-cols-[minmax(0,1fr)]` 不是装饰:单列 grid 的隐式列是 `auto`,也就是 **max-content**
    // —— 一个长 URL 或 32 位 session id 会把这一列撑到内容宽度,冲破外面那层 780px,而**同一个
    // grid 里的其它块(思考、正文)跟着一起变宽**,看起来像"整条消息比别的宽"。子项自己的
    // truncate 救不了:truncate 要父级先有确定宽度,而这里父级宽度正是由它的内容定的。
    <CitationContext.Provider value={citations}><ToolHookRunsContext.Provider value={hookRuns}><div className={AGENT_TURN_BLOCKS_CLASS}>
      {toolGroups.map(({ block, index, groups }) => {
        if (block.type !== "tools") return <TurnBlockView key={`${block.type}-${index}`} block={block} index={index} />;
        const lastBlock = lastToolBlock?.index === index;
        return groups.map((tools, groupIndex) => {
          const pending = tools.some((tool) => decisions?.byToolCall.get(tool.id)?.status === "pending");
          const lastGroup = groupIndex === groups.length - 1;
          // 过程是 ordered 的前缀(splitTurn),下标一致:最后一块的最后一组才是时间线的末尾。
          const atTail = lastGroup && index === ordered.length - 1;
          return (
            <ToolStepGroup
              key={`tools-${tools[0]?.id ?? index}-${groupIndex}`}
              tools={tools}
              active={running && atTail}
              failed={failed}
              pending={pending}
              last={lastBlock && lastGroup}
            />
          );
        });
      })}
      {hasResult && (
        <div className={AGENT_TURN_BLOCKS_CLASS} data-turn-result="">
          {doc.map((item, index) =>
            item.kind === "text" ? (
              <TurnBlockView key={`result-${index}`} block={{ type: "text", text: item.text }} index={index} />
            ) : (
              <AgentWidgetFrame key={`result-${index}`} widget={item.widget} />
            ),
          )}
        </div>
      )}
    </div></ToolHookRunsContext.Provider></CitationContext.Provider>
  );
}

/** 失败轮的错误卡:标题 + 可展开的原始错误,而不是把「执行失败」当正常回答铺开。 */
/** 后端在失败的那一轮上记的机器原因(`payload.error_code`):这几种在气泡上给一个能点的去处。 */
const ERROR_FIXES: Record<string, { label: "agentConfigureModel" | "agentReauthorize"; go: () => void }> = {
  //: 没有可用的对话模型:去设置里配一个(和模型选择器空着时那颗按钮同一个去处)。
  no_chat_model: { label: "agentConfigureModel", go: () => gotoSettings("providers:chat") },
  //: 订阅连接的授权过期了(对方拒绝刷新):去模型供应商那一页,那条连接上就是「授权过期 · 重新授权」。
  oauth_expired: { label: "agentReauthorize", go: () => gotoSettings("providers:chat") },
};

/**
 * 一轮没跑完:和别处同一份失败展示 —— 标题「智能体执行失败」,那一句是这一轮记下的说法(后端写好的人话),原文(上游的原话)收进
 * 「详情」;认得出的原因给一颗能点的去处(没有对话模型 → 去配一个)。
 */
export function AgentErrorCard({ content, error, code }: { content: string; error?: string | null; code?: string | null }) {
  const t = useI18n();
  const fix = code ? ERROR_FIXES[code] : undefined;
  const summary = content.trim() || t("agentFailedTitle");
  return (
    <FailureCard
      title={t("agentFailedTitle")}
      summary={summary}
      detail={error && error.trim() !== summary ? error : null}
      copyText={error || summary}
      actions={fix ? (
        <Button variant="outline" size="xs" className="gap-1" onClick={fix.go}>
          <Settings2 size={13} />
          {t(fix.label)}
        </Button>
      ) : undefined}
      data-agent-turn-failed=""
    />
  );
}
