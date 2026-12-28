import React from "react";

import { FailureCard, rawFailureFields } from "@/components/failure/FailureCard";
import { Maximize2, Play } from "lucide-react";

import { assetThumbnailUrl } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { AssetPreviewModalById } from "@/features/media/AssetPreviewModalById";
import { gotoJob, gotoRecord, OPEN_PLUGIN_IN_MARKET } from "@/lib/deepLink";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { AnsweredChoiceStatus } from "@/features/agent/AnsweredChoice";
import { ListeningResult, isListening, type ListeningValue } from "@/features/agent/ListeningResult";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";

/**
 * Renders a tool result as something you can read, falling back to JSON only when nothing
 * else fits.
 *
 * Dispatch is on the SHAPE of the value, not on the tool's name. The same tool returns
 * different shapes depending on which runtime executed it — the pi sidecar's `list_assets`
 * returns full asset records while the MCP one returns a four-key projection — so a
 * name→renderer table would render correctly under one runtime and fall back under the other.
 * A shape test is true of both.
 *
 * Every recogniser is deliberately strict: it must find the keys that make the card
 * meaningful. A loose test that matches "an array of objects" could render an unrelated result
 * as a broken asset list, which is worse than the JSON it replaced.
 */

/** Unwrap what actually reaches the UI, whatever the runtime wrapped it in. */
/**
 * 这次结果太长、已经落盘(ADR 0126 决定 6,见 agent-sidecar/src/spill.ts):模型只看了开头和结尾。
 * 界面拿到的 `details.data` 仍是完整的一份;这里只取「原本多长」,好在卡上说清模型看到的不是全部。
 */
export function spilledChars(result: unknown): number | null {
  if (!result || typeof result !== "object") return null;
  const details = (result as Record<string, unknown>).details;
  if (!details || typeof details !== "object") return null;
  const spilled = (details as Record<string, unknown>).spilled;
  if (!spilled || typeof spilled !== "object") return null;
  const chars = (spilled as Record<string, unknown>).chars;
  return typeof chars === "number" && chars > 0 ? chars : null;
}

export function toolResultData(result: unknown): unknown {
  if (result == null) return null;
  // pi's AgentToolResult: `details.data` is the structured copy, `content` the model's text.
  if (typeof result === "object") {
    const asRecord = result as Record<string, unknown>;
    const details = asRecord.details as Record<string, unknown> | undefined;
    if (details && "data" in details) return details.data;
    // The MCP path wraps everything as {result: ...}.
    if ("result" in asRecord && Object.keys(asRecord).length === 1) return asRecord.result;
    const content = asRecord.content;
    if (Array.isArray(content)) {
      const text = content.find(
        (part) => (part as Record<string, unknown>)?.type === "text",
      ) as { text?: string } | undefined;
      if (typeof text?.text === "string") return parseMaybeJson(text.text);
    }
  }
  if (typeof result === "string") return parseMaybeJson(result);
  return result;
}

function parseMaybeJson(text: string): unknown {
  const trimmed = text.trim();
  if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return text;
  try {
    return JSON.parse(trimmed);
  } catch {
    return text;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === "object" && !Array.isArray(value);
}

function everyRecordHas(value: unknown, ...keys: string[]): value is Record<string, unknown>[] {
  return Array.isArray(value) && value.length > 0 && value.every((item) => isRecord(item) && keys.every((key) => key in item));
}

function seconds(value: unknown): string {
  const total = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(total)) return "";
  const mins = Math.floor(total / 60);
  const secs = Math.round(total % 60);
  return `${mins}:${String(secs).padStart(2, "0")}`;
}

/* ---------- cards ---------- */

const PLAYABLE = new Set(["video", "audio", "image"]);

function AssetRow({ row, onOpen }: { row: Record<string, unknown>; onOpen: (id: string) => void }) {
  const [thumbFailed, setThumbFailed] = React.useState(false);
  const id = String(row.id ?? "");
  const kind = String(row.kind ?? "");
  const name = String(row.name ?? id);
  // media_info is present on the full record and absent from the projection; the thumbnail
  // is a bonus, never a requirement for the row to render.
  const info = isRecord(row.media_info) ? row.media_info : undefined;
  // An image has no duration; showing "0:00" for one is noise that reads like a broken value.
  const duration = kind === "image" ? null : row.duration_seconds ?? info?.duration;
  // 任何有 id 的素材都可点开详情弹窗(与素材页一致);playable 只决定悬停角标是播放还是放大。
  const clickable = Boolean(id);
  const playable = clickable && PLAYABLE.has(kind);
  const isImage = kind === "image";
  const shouldTryThumb = Boolean(id) && !thumbFailed && (kind === "image" || kind === "video");

  const body = (
    <>
      <span className="relative inline-flex shrink-0">
        {info?.has_thumbnail || shouldTryThumb ? (
          <img
            className="h-[22px] w-[34px] shrink-0 rounded-md border border-border bg-muted object-cover"
            src={assetThumbnailUrl(id)}
            alt=""
            loading="lazy"
            onError={() => setThumbFailed(true)}
          />
        ) : (
          <span className="h-[22px] w-[34px] shrink-0 rounded-md border border-border bg-muted object-cover" data-kind={kind} />
        )}
        {playable && (
          <span className="absolute inset-0 flex items-center justify-center rounded-md bg-[color-mix(in_srgb,var(--background)_45%,transparent)] text-foreground opacity-0 transition-opacity duration-100 group-hover/play:opacity-100 group-focus-visible/play:opacity-100 group-aria-expanded/play:opacity-100" aria-hidden>
            {/* An image is opened, not played. */}
            {isImage ? <Maximize2 size={10} /> : <Play size={10} />}
          </span>
        )}
      </span>
      <Truncate className="flex-1 text-foreground">{name}</Truncate>
      <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">
        {kind}
        {duration != null && seconds(duration) ? ` · ${seconds(duration)}` : ""}
      </span>
    </>
  );

  return (
    <li className="grid gap-1">
      {clickable ? (
        <button
          type="button"
          className="group/play flex w-full min-w-0 cursor-pointer items-center gap-2 rounded-md border-0 bg-transparent p-0 text-left hover:bg-muted focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring"
          onClick={() => onOpen(id)}
        >
          {body}
        </button>
      ) : (
        <div className="flex w-full min-w-0 items-center gap-2 border-0 bg-transparent p-0 text-left">{body}</div>
      )}
    </li>
  );
}

function AssetList({ rows }: { rows: Record<string, unknown>[] }) {
  const [previewId, setPreviewId] = React.useState<string | null>(null);
  return (
    <>
      <ul className="m-0 grid list-none gap-1 p-0">
        {rows.map((row, index) => (
          <AssetRow key={String(row.id ?? row.name ?? index)} row={row} onOpen={setPreviewId} />
        ))}
      </ul>
      <AssetPreviewModalById id={previewId} onClose={() => setPreviewId(null)} />
    </>
  );
}

function EmptyResult() {
  const t = useI18n();
  return <div className="text-xs text-muted-foreground">{t("agentResultEmpty")}</div>;
}

function ProjectList({ rows }: { rows: Record<string, unknown>[] }) {
  const t = useI18n();
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {rows.map((row) => (
        <li className="flex w-full min-w-0 items-center gap-2 border-0 bg-transparent p-0 text-left" key={String(row.id)}>
          <Truncate className="flex-1 text-foreground">{String(row.name ?? row.id)}</Truncate>
          {row.active_sequence_id ? <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultActiveSequence")}</span> : null}
        </li>
      ))}
    </ul>
  );
}

function GenericRecordList({ rows }: { rows: Record<string, unknown>[] }) {
  const t = useI18n();
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {rows.map((row, index) => {
        const title = String(row.name ?? row.title ?? row.label ?? row.tool_name ?? row.id ?? t("agentResultItem").replace("{n}", String(index + 1)));
        const meta = String(row.kind ?? row.type ?? row.status ?? row.plugin_id ?? "");
        const snippet = String(row.description ?? row.snippet ?? row.summary ?? row.content ?? "");
        return (
          // key 里不能有 title:标题天然会重复(比如好几个会话都叫「你是？」)。这是静态的
          // 工具结果列表,不重排,兜底用 index 是安全的。
          <li className="grid gap-0.5 text-xs" key={String(row.id ?? row.session_id ?? row.tool_name ?? index)}>
            <span className="flex w-full min-w-0 items-center gap-2 border-0 bg-transparent p-0 text-left">
              <Truncate className="flex-1 text-foreground">{title}</Truncate>
              {meta && <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{meta}</span>}
            </span>
            {snippet && <Truncate lines={2} className="text-ui-xs leading-[1.45] text-muted-foreground">{snippet}</Truncate>}
          </li>
        );
      })}
    </ul>
  );
}

function SequenceTree({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const tracks = Array.isArray(value.tracks) ? (value.tracks as Record<string, unknown>[]) : [];
  return (
    <div className="grid gap-1.5 text-xs">
      <div className="flex items-baseline justify-between gap-2">
        <strong>{String(value.name ?? "")}</strong>
        <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">
          {String(value.format ?? "")}
          {value.duration_seconds != null ? ` · ${seconds(value.duration_seconds)}` : ""}
        </span>
      </div>
      {tracks.map((track, index) => {
        const clips = Array.isArray(track.clips) ? (track.clips as Record<string, unknown>[]) : [];
        return (
          <div className="flex min-w-0 items-center gap-2" key={String(track.id ?? track.name ?? index)}>
            <Truncate className="w-[76px] shrink-0 grow-0 basis-[76px] text-ui-xs text-muted-foreground">
              {String(track.name ?? track.kind ?? t("agentResultTrack").replace("{n}", String(index + 1)))}
            </Truncate>
            <div className="flex min-w-0 flex-1 gap-1 overflow-x-auto">
              {clips.map((clip, clipIndex) => (
                <Truncate className="max-w-[140px] shrink-0 rounded-md border border-border bg-muted px-[7px] py-0.5 text-ui-xs" key={String(clip.clip_id ?? clip.id ?? clipIndex)}>
                  {String(clip.asset ?? clip.asset_id ?? t("agentResultClip"))}
                </Truncate>
              ))}
              {clips.length === 0 && <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultTrackEmpty")}</span>}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ConfirmationCard({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const status = String(value.status ?? "");
  return (
    <div className="flex items-center justify-between gap-2 text-xs" data-status={status}>
      <Truncate className="flex-1 text-foreground">{String(value.summary ?? value.permission ?? "")}</Truncate>
      <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">
        {status === "pending" ? t("agentResultAwaitingConfirm") : status}
      </span>
    </div>
  );
}

function SearchResults({ rows }: { rows: Record<string, unknown>[] }) {
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {rows.map((row, index) => (
        <li className="grid gap-0.5 text-xs" key={String(row.url ?? index)}>
          <a href={String(row.url)} target="_blank" rel="noreferrer noopener" className="min-w-0 flex-1 text-foreground">
            <Truncate>{String(row.title ?? row.url)}</Truncate>
          </a>
          <Truncate lines={2} className="text-ui-xs leading-[1.45] text-muted-foreground">{String(row.snippet ?? "")}</Truncate>
        </li>
      ))}
    </ul>
  );
}


function NamedList({ rows }: { rows: Record<string, unknown>[] }) {
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {rows.map((row, index) => (
        <li className="flex w-full min-w-0 items-center gap-2 border-0 bg-transparent p-0 text-left" key={String(row.id ?? row.type ?? index)}>
          {/* 名字**不参与抢宽度**。此前它是 `flex-1 min-w-0`(basis 0、可以缩到零),而右边的说明
              没有 min-w-0 —— 说明的自动最小尺寸是 min-content,于是长说明把名字挤成 **0 宽**,
              truncate 连省略号都画不出:节点目录里说明长的那几行左边整个是空的,说明短的那几行
              名字又好好的,看着像随机丢字。现在反过来:名字按内容宽、最多占四成,说明拿剩下的。 */}
          <Truncate className="max-w-[45%] shrink-0 text-foreground">{String(row.name ?? row.label ?? row.type)}</Truncate>
          <Truncate className="flex-1 text-right text-ui-xs leading-[1.45] text-muted-foreground">{String(row.description ?? "")}</Truncate>
        </li>
      ))}
    </ul>
  );
}

/** 生成引擎列表(list_generation_models)。
 *
 * 它的每一行是 {provider, model, model_label, kind, profile, available}。模型名才是这里的身份,
 * 供应商和档案是它的限定语:给人看 `model_label`(Mosael Cloud 的 model 是 UUID),
 * 没有它才退回 model。原始 id 放进悬停说明,方便排查。
 */
function GenerationModelList({ rows }: { rows: Record<string, unknown>[] }) {
  const t = useI18n();
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {rows.map((row, index) => (
        <li
          className="flex w-full min-w-0 items-center gap-2 text-xs"
          key={`${String(row.provider ?? "")}:${String(row.model ?? index)}`}
        >
          <Hint label={String(row.model ?? "") || undefined}>
            <Truncate className="flex-1 text-foreground">{String(row.model_label ?? row.model ?? "")}</Truncate>
          </Hint>
          {/* 供应商后面的档案名(哪一套凭据)放进悬停说明:它是限定语,不值得占一列。 */}
          <Hint label={String(row.profile ?? "") || undefined}>
            <span className="shrink-0 whitespace-nowrap text-ui-xs text-muted-foreground">{String(row.provider ?? "")}</span>
          </Hint>
          {/* 配置了但连不上的要看得出来 —— 否则模型会挑一个用不了的引擎去生成。 */}
          {row.available === false && (
            <span className="shrink-0 rounded-full bg-[color-mix(in_srgb,var(--destructive)_12%,transparent)] px-1.5 text-ui-2xs text-destructive">
              {t("agentResultUnavailable")}
            </span>
          )}
          <span className="shrink-0 text-ui-2xs text-muted-foreground">{String(row.kind ?? "")}</span>
        </li>
      ))}
    </ul>
  );
}

function WorkflowCard({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const graph = value.graph as { nodes: Record<string, unknown>[]; edges: unknown[] };
  const nodes = graph.nodes ?? [];
  const chips = nodes.slice(0, 8).map((node, index) => String(node.name ?? node.type ?? index));
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <Truncate className="flex-1 text-foreground">{String(value.name ?? t("agentResultWorkflow"))}</Truncate>
      <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">
        {t("agentResultWorkflowStats").replace("{nodes}", String(nodes.length)).replace("{edges}", String((graph.edges ?? []).length))}
      </span>
      {chips.length > 0 && (
        <span className="flex min-w-0 flex-wrap gap-1">
          {chips.map((chip, index) => (
            <Truncate className="max-w-[140px] rounded-md border border-border bg-muted px-1.5 py-px text-ui-xs text-muted-foreground" key={`${chip}-${index}`}>{chip}</Truncate>
          ))}
          {nodes.length > 8 && <span className="rounded-md border border-border bg-muted px-1.5 py-px text-ui-xs text-muted-foreground">+{nodes.length - 8}</span>}
        </span>
      )}
    </div>
  );
}

function TaggedAsset({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const tags = (value.tags as unknown[]).map(String);
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <Truncate className="flex-1 text-foreground">{String(value.name ?? value.asset_id)}</Truncate>
      <span className="flex min-w-0 flex-wrap gap-1">
        {tags.length === 0 && <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultTagsCleared")}</span>}
        {tags.map((tag) => (
          <Truncate className="max-w-[140px] rounded-md border border-border bg-muted px-1.5 py-px text-ui-xs text-muted-foreground" key={tag}>{tag}</Truncate>
        ))}
      </span>
    </div>
  );
}

function UpdatedList({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const rows = (value.updated as Record<string, unknown>[]).filter(isRecord);
  return (
    <div className="grid min-w-0 gap-1.5">
      <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultUpdatedCount").replace("{n}", String(value.count ?? rows.length))}</span>
      <ul className="m-0 grid list-none gap-1 p-0">
        {rows.map((row, index) => (
          <li className="flex w-full min-w-0 items-center gap-2 border-0 bg-transparent p-0 text-left" key={String(row.id ?? index)}>
            <Truncate className="flex-1 text-foreground">
              {String(row.name ?? row.id ?? t("agentResultItem").replace("{n}", String(index + 1)))}
            </Truncate>
            {Array.isArray(row.tags) && (
              <span className="flex min-w-0 flex-wrap gap-1">
                {row.tags.map((tag) => (
                  <Truncate className="max-w-[140px] rounded-md border border-border bg-muted px-1.5 py-px text-ui-xs text-muted-foreground" key={String(tag)}>{String(tag)}</Truncate>
                ))}
              </span>
            )}
            {typeof row.project_id === "string" && row.project_id && (
              <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultRefProject")} {row.project_id.slice(0, 8)}</span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function AssetBundle({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const rows = Array.isArray(value.assets) ? (value.assets as Record<string, unknown>[]).filter(isRecord) : [];
  if (rows.length > 0 && rows.every((row) => "id" in row && "name" in row && "kind" in row)) {
    return <AssetList rows={rows} />;
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <Truncate className="flex-1 text-foreground">{t("agentResultAssetBundle")}</Truncate>
      <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultCount").replace("{n}", String(value.count ?? rows.length))}</span>
    </div>
  );
}

function AssetRef({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const id = String(value.asset_id ?? "");
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <Truncate className="flex-1 text-foreground">{String(value.name ?? value.title ?? t("agentResultAsset"))}</Truncate>
      {/* 只摆前 12 位认个脸,完整 id 在悬停说明里。 */}
      {id && (
        <Hint label={id}>
          <span className="rounded-md border border-border bg-muted px-1.5 py-px text-ui-xs text-muted-foreground">{id.slice(0, 12)}</span>
        </Hint>
      )}
      {typeof value.generation_id === "string" && value.generation_id.trim() && (
        <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultGenerationTask")} {value.generation_id.slice(0, 8)}</span>
      )}
    </div>
  );
}

/** 每种引用点下去落到哪儿。**没有落点的就不给点** —— 一个跳到"大概相关的那一页"的
 *  标签比一个静态标签更糟:用户以为自己会看到那条记录,结果落在一个列表上自己找。
 *
 *  此前这些标签一律是静态的:智能体跑完一个工作流,你拿到的是 `任务 c5d80984cd05` ——
 *  一串截断的 UUID,点不了、也拼不回完整 id,想看它跑得怎么样只能自己去任务中心翻。 */
const REF_TARGETS: Record<string, (id: string) => void> = {
  workflow_id: (id) => gotoRecord("/workflows", "mosael:open-workflow", id),
  // 任务不换页:任务中心是覆盖层,跟进进度多半发生在你正干着别的事的时候。
  job_id: (id) => gotoJob(id),
  project_id: (id) => gotoRecord(`/editor?p=${encodeURIComponent(id)}`),
};

function RefSummary({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const refs = ([
    ["workflow_id", "agentResultWorkflow"],
    ["project_id", "agentResultRefProject"],
    ["sequence_id", "agentResultRefSequence"],
    ["job_id", "agentResultRefJob"],
    ["generation_id", "agentResultRefGeneration"],
  ] as const)
    .filter(([key]) => typeof value[key] === "string" && String(value[key]).trim())
    .map(([key, label]) => [key, t(label)] as const);
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      <Truncate className="flex-1 text-foreground">{String(value.name ?? value.title ?? t("agentResultCreated"))}</Truncate>
      {refs.map(([key, label]) => {
        const id = String(value[key]);
        const go = REF_TARGETS[key];
        // 只摆前 12 位认个脸,完整的「类型 + id」在悬停说明里。
        const chip = "max-w-[140px] min-w-0 rounded-md border border-border bg-muted px-1.5 py-px text-ui-xs text-muted-foreground";
        if (!go) {
          return (
            <Hint label={`${label} ${id}`} key={key}>
              <span className={chip}>
                <Truncate>{label} {id.slice(0, 12)}</Truncate>
              </span>
            </Hint>
          );
        }
        return (
          <Hint label={`${label} ${id}`} key={key}>
            <button
              type="button"
              className={cn(chip, "cursor-pointer transition-colors hover:border-border-strong hover:text-foreground")}
              onClick={() => go(id)}
            >
              <Truncate>{label} {id.slice(0, 12)}</Truncate>
            </button>
          </Hint>
        );
      })}
      {value.nodes != null && <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{t("agentResultNodes").replace("{n}", String(value.nodes))}</span>}
    </div>
  );
}

function PluginOutput({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  const output = value.output;
  const error = value.error;
  return (
    <div className="grid min-w-0 gap-1.5">
      <div className="flex items-center justify-between gap-2 text-xs" data-status={String(value.status ?? "")}>
        <Truncate className="flex-1 text-foreground">{t("agentResultPluginTool")}</Truncate>
        <span className="shrink-0 text-ui-xs tabular-nums text-muted-foreground">{String(value.status ?? "done")}</span>
      </div>
      {/* 插件说它没做成:和别处同一份失败展示(那一句 + 原文进详情),不是一段和正常结果一样的灰字 */}
      {error ? <FailureCard title={t("toolFailed")} {...rawFailureFields(errorText(error), t("toolFailed"))} data-plugin-output-failed="" />
        : <ToolResultCard value={output} />}
    </div>
  );
}

function NestedResults({ value }: { value: Record<string, unknown> }) {
  return (
    <div className="grid min-w-0 gap-1.5">
      {typeof value.text === "string" && value.text.trim() && <LongText text={value.text} />}
      <ToolResultCard value={value.results} />
    </div>
  );
}

function LongText({ text }: { text: string }) {
  return <div className="max-h-[260px] overflow-y-auto whitespace-pre-wrap text-xs leading-[1.6] text-foreground">{text}</div>;
}

/** 一组简单值(tag、文件夹名、id……):没有可点的详情，但也不该只剩「N 个字段」。 */
function ValueList({ rows }: { rows: unknown[] }) {
  return (
    <ul className="m-0 grid list-none gap-1 p-0">
      {rows.map((row, index) => (
        <li className="flex min-w-0 items-center gap-2 text-xs" key={index}>
          <Truncate className="min-w-0 flex-1 text-foreground">{String(row ?? "")}</Truncate>
        </li>
      ))}
    </ul>
  );
}

/** 一个对象里最常见的「一组东西」：host 文件夹、搜索结果、项目下的时间线…… */
const COLLECTION_KEYS = ["entries", "folders", "files", "items", "tools", "models", "voices", "jobs", "sequences"] as const;

function CollectionCard({ value }: { value: Record<string, unknown> }) {
  const key = COLLECTION_KEYS.find((name) => Array.isArray(value[name]) && (value[name] as unknown[]).length > 0);
  if (!key) return <SummaryCard value={value} />;
  const rows = value[key] as unknown[];
  const heading = [value.name, value.title, value.path, value.workspace_id]
    .find((one): one is string => typeof one === "string" && one.trim().length > 0);
  return (
    <div className="grid min-w-0 gap-1.5">
      {heading && <Truncate className="text-ui-xs text-muted-foreground">{heading}</Truncate>}
      {rows.every(isRecord) ? <GenericRecordList rows={rows} /> : <ValueList rows={rows} />}
    </div>
  );
}

function valueLabel(value: unknown, t: (key: MessageKey) => string): string {
  if (value == null) return "—";
  if (typeof value === "boolean") return t(value ? "agentResultYes" : "agentResultNo");
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "—";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.length === 0 ? t("agentResultEmptyList") : t("agentResultCount").replace("{n}", String(value.length));
  if (isRecord(value)) return Object.keys(value).length === 0 ? t("agentResultEmptyObject") : t("agentResultFieldCount").replace("{n}", String(Object.keys(value).length));
  return String(value);
}

const KEY_LABELS: Record<string, MessageKey> = {
  answer: "agentResultFieldAnswer",
  asset_id: "agentResultAsset",
  count: "agentResultFieldCountLabel",
  error: "agentResultFieldError",
  frames: "agentResultFieldFrames",
  length: "agentResultFieldLength",
  message: "agentResultFieldMessage",
  model: "agentResultFieldModel",
  output: "agentResultFieldOutput",
  provider: "agentResultFieldProvider",
  result: "agentResultFieldResult",
  sent: "agentResultFieldSent",
  status: "agentResultFieldStatus",
  text: "agentResultFieldText",
  waited: "agentResultFieldWaited",
};

function keyLabel(key: string, t: (key: MessageKey) => string): string {
  if (key === "json") return "JSON";
  const label = KEY_LABELS[key];
  return label ? t(label) : key.replaceAll("_", " ");
}

function SummaryCard({ value }: { value: Record<string, unknown> }) {
  const t = useI18n();
  //: 只摊开标量。对象/数组在摘要里只剩「N 个字段」「N 项」——有的展开、有的不展开,
  //: 读的人分不清这条判断从哪来。结构化的二级内容统一去「原始输出」看。
  const entries = Object.entries(value)
    .filter(([, item]) => item != null && item !== "" && typeof item !== "object")
    .slice(0, 8);
  if (entries.length === 0) return <EmptyResult />;
  return (
    <dl className="m-0 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-2 gap-y-1 text-ui-xs [&_dd]:m-0 [&_dd]:text-foreground [&_dt]:text-muted-foreground">
      {entries.map(([key, item]) => (
        <React.Fragment key={key}>
          <dt>{keyLabel(key, t)}</dt>
          <Truncate as="dd">{valueLabel(item, t)}</Truncate>
        </React.Fragment>
      ))}
    </dl>
  );
}

/**
 * The card for this result, or null when no shape matches and JSON is the honest answer.
 *
 * Order matters: the more specific tests come first, because several shapes are arrays of
 * objects and the first match wins.
 */
export type ResultShape =
  | "answer"
  | "listening"
  | "assets"
  | "search"
  | "projects"
  | "named"
  | "sequence"
  | "confirmation"
  | "workflow"
  | "tagged"
  | "assetBundle"
  | "assetRef"
  | "updated"
  | "refs"
  | "pluginOutput"
  | "pluginSettings"
  | "nestedResults"
  | "genModels"
  | "records"
  | "collection"
  | "empty"
  | "summary"
  | "text"
  | null;

/**
 * Which card fits this value, or null when JSON is the honest answer.
 *
 * Separated from the rendering so the decision itself is testable: it is the part that can
 * quietly regress into showing an unrelated result as a broken asset list. Order matters — several
 * shapes are arrays of objects, and the first match wins, so the specific tests come first.
 */
/**
 * `ask_user` 的结果:这一步拿回了答案。
 *
 * 此前它掉进通用的键值摘要,卡片上是「状态 answered / answers 2 个字段」—— 而这次调用的全部
 * 意义就是那个选择。要看它得去展开原始 JSON,翻过一整段选项定义才找得到答案。
 *
 * 但它**不是那次选择的记录**。记录在用户那条消息里(`payload.answers`,见交付说明
 * `questions.deliver_to_session`),这里是助手那一步的回包:只说明这次调用拿到了答案,顺带把
 * 选中的值摆成状态。此前这里画的是用户侧那张记录卡,于是用户的选择被画进助手那条消息、还带着
 * 「你在选择卡上选了…」的第一人称口吻 —— 位置和口吻都错了(维护者截图)。
 */
function AskUserAnswer({ value }: { value: Record<string, unknown> }) {
  const answers = isRecord(value.answers) ? value.answers : null;
  if (!answers || Object.keys(answers).length === 0) return <AnsweredChoiceStatus answers={{ dismissed: true }} />;
  return (
    <AnsweredChoiceStatus
      answers={{
        picked: Object.entries(answers).map(([question, picked]) => ({
          question,
          choices: (Array.isArray(picked) ? picked : [picked]).map((one) => String(one)),
        })),
      }}
    />
  );
}

export function detectShape(value: unknown): ResultShape {
  if (value == null) return null;
  if (typeof value === "string") return value.trim() ? "text" : "empty";
  if (typeof value === "number" || typeof value === "boolean") return "summary";

  if (Array.isArray(value) && value.length === 0) return "empty";
  if (everyRecordHas(value, "id", "name", "kind")) return "assets";
  if (everyRecordHas(value, "url", "title")) return "search";
  if (everyRecordHas(value, "id", "name", "active_sequence_id")) return "projects";
  if (everyRecordHas(value, "provider", "model", "kind")) return "genModels";
  if (everyRecordHas(value, "id", "name") || everyRecordHas(value, "type", "label")) return "named";
  if (Array.isArray(value) && value.every(isRecord)) return "records";

  if (isRecord(value)) {
    // ask_user 的回包:{status, answers} 或 {status: "dismissed", skipped}。
    // **它此前掉进了通用的键值摘要**,于是卡片上写的是「状态 answered / answers 2 个字段」——
    // 唯独没有用户到底选了什么。而这次调用的**全部意义**就是那个选择。
    if (isRecord(value.answers) || value.skipped === true || value.status === "dismissed") {
      if ("status" in value || "skipped" in value) return "answer";
    }
    if (isListening(value)) return "listening";
    if (
      value.requires_user_action === true &&
      typeof value.plugin_settings === "string" &&
      /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,159}$/.test(value.plugin_settings)
    ) return "pluginSettings";
    if (Array.isArray(value.assets) && "count" in value) return "assetBundle";
    if (Array.isArray(value.updated) && "count" in value) return "updated";
    if ("status" in value && "output" in value && "error" in value) return "pluginOutput";
    if (Array.isArray(value.results)) return "nestedResults";
    if ("tracks" in value && Array.isArray(value.tracks)) return "sequence";
    if ("confirmation_id" in value && "status" in value) return "confirmation";
    // get_workflow(以及确认卡执行后的 workflow 结果):graph 里有 nodes/edges 就是一张图。
    if (isRecord(value.graph) && Array.isArray(value.graph.nodes) && Array.isArray(value.graph.edges)) {
      return "workflow";
    }
    // update_asset_tags:单素材 + 新标签集。
    if ("asset_id" in value && Array.isArray(value.tags) && "name" in value) return "tagged";
    if (typeof value.asset_id === "string" && value.asset_id.trim()) return "assetRef";
    if (["workflow_id", "project_id", "sequence_id", "job_id", "generation_id"].some((key) => typeof value[key] === "string" && String(value[key]).trim())) {
      return "refs";
    }
    // analyze_asset / fetch_url / LLM nodes: prose, not raw data.
    for (const key of ["answer", "text", "content", "body"]) {
      const text = value[key];
      if (typeof text === "string" && text.trim()) return "text";
    }
    // 一组东西比「N 个字段」有用:host 文件夹、搜索结果、项目下的时间线、工具目录……
    // 放在 text 之后:read_note 同时带正文和 references 时,正文才是这张卡的主体。
    if (COLLECTION_KEYS.some((key) => Array.isArray(value[key]) && (value[key] as unknown[]).length > 0)) {
      return "collection";
    }
    return "summary";
  }
  return null;
}

function longTextOf(value: Record<string, unknown> | string): string {
  if (typeof value === "string") return value;
  for (const key of ["answer", "text", "content", "body"]) {
    const text = value[key];
    if (typeof text === "string" && text.trim()) return text;
  }
  return "";
}

function PluginSettingsLink({ id }: { id: string }) {
  const t = useI18n();
  return (
    <Button
      type="button"
      variant="link"
      size="sm"
      className="max-w-full"
      onClick={() => gotoRecord("/plugins", OPEN_PLUGIN_IN_MARKET, id)}
    >
      <Truncate>{t("pluginsTitle")} · {id} · {t("pluginManage")}</Truncate>
    </Button>
  );
}

export function ToolResultCard({ value }: { value: unknown }): React.ReactElement | null {
  switch (detectShape(value)) {
    case "pluginSettings":
      return <PluginSettingsLink id={(value as { plugin_settings: string }).plugin_settings} />;
    case "answer":
      return <AskUserAnswer value={value as Record<string, unknown>} />;
    case "listening":
      return <ListeningResult value={value as ListeningValue} />;
    case "assets":
      return <AssetList rows={value as Record<string, unknown>[]} />;
    case "search":
      return <SearchResults rows={value as Record<string, unknown>[]} />;
    case "projects":
      return <ProjectList rows={value as Record<string, unknown>[]} />;
    case "named":
      return <NamedList rows={value as Record<string, unknown>[]} />;
    case "sequence":
      return <SequenceTree value={value as Record<string, unknown>} />;
    case "confirmation":
      return <ConfirmationCard value={value as Record<string, unknown>} />;
    case "workflow":
      return <WorkflowCard value={value as Record<string, unknown>} />;
    case "tagged":
      return <TaggedAsset value={value as Record<string, unknown>} />;
    case "assetBundle":
      return <AssetBundle value={value as Record<string, unknown>} />;
    case "assetRef":
      return <AssetRef value={value as Record<string, unknown>} />;
    case "updated":
      return <UpdatedList value={value as Record<string, unknown>} />;
    case "refs":
      return <RefSummary value={value as Record<string, unknown>} />;
    case "pluginOutput":
      return <PluginOutput value={value as Record<string, unknown>} />;
    case "nestedResults":
      return <NestedResults value={value as Record<string, unknown>} />;
    case "genModels":
      return <GenerationModelList rows={value as Record<string, unknown>[]} />;
    case "records":
      return <GenericRecordList rows={value as Record<string, unknown>[]} />;
    case "collection":
      return <CollectionCard value={value as Record<string, unknown>} />;
    case "empty":
      return <EmptyResult />;
    case "summary":
      return isRecord(value) ? <SummaryCard value={value} /> : <SummaryCard value={{ value }} />;
    case "text":
      return <LongText text={longTextOf(value as Record<string, unknown> | string)} />;
    default:
      return null;
  }
}
