import React from "react";
import { Download, FileText, Film, Music } from "lucide-react";

import { assetFileUrl, assetPreviewUrl, assetThumbnailUrl, type Job } from "@/api/client";
import { AudioPlayerBar } from "@/components/app/media-playback";
import { FailureCard } from "@/components/failure/FailureCard";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { FallbackImage } from "@/components/ui/fallback-image";
import { Truncate } from "@/components/ui/truncate";
import { noteHref } from "@/lib/deepLink";
import { useAssetDetails } from "@/lib/assetQueries";
import { useI18n } from "@/app/preferences";
import { useImagePreview, type ImagePreviewItem } from "@/components/app/image-preview";
import { readStockCredits, stockCreditsText } from "@/components/jobs/stockCredits";
import { saveBlobToDisk } from "@/lib/download";

/**
 * 一个任务**交回了什么**。和后端 boards/canvas.outputs_of 同一张表 —— 各种任务的结果本来就长得不一样:
 * 跑节点的交回 `outputs`(素材 / 文字 / JSON / 笔记),生成一次可能出好几张(`asset_ids`),念字、截取出一份
 * (`asset_id`),写字交回一段正文(`text`)。认不出的(工作流整份上下文、导出的内部字段)不摊出来 —— 它们各有
 * 自己的页面,这里只说「做出了什么」。
 */
export type JobOutput =
  | { type: "asset"; asset_id: string }
  | { type: "text"; text: string }
  | { type: "json"; value: unknown }
  | { type: "note"; note_id: string; revision?: number; title?: string };

type SemanticQaIssue = {
  severity?: string;
  code?: string;
  at_seconds?: number | null;
  note?: string;
};

type SemanticQa = {
  status?: string;
  verdict?: string;
  summary?: string;
  error?: string;
  issues?: SemanticQaIssue[];
};

function semanticQaOf(result: Record<string, unknown> | null | undefined): SemanticQa | null {
  const raw = result?.semantic_qa;
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return null;
  const qa = raw as SemanticQa;
  //: `skipped` 是没有配视觉连接的常规情况，不把"没跑质检"当成导出结果的一部分。
  return qa.status === "skipped" ? null : qa;
}

/** 渲染完成后的自动语义质检：结论和问题直接摆在任务详情里，不只藏在 job.result 里。 */
function SemanticQaNotice({ qa }: { qa: SemanticQa }) {
  const t = useI18n();
  const verdict = qa.status === "ok" ? qa.verdict ?? "" : "";
  const label =
    qa.status === "error"
      ? t("jobDetailSemanticQaError")
      : verdict === "pass"
        ? t("jobDetailSemanticQaPassed")
        : verdict === "warn"
          ? t("jobDetailSemanticQaWarn")
          : verdict === "fail"
            ? t("jobDetailSemanticQaFail")
            : t("jobDetailSemanticQaError");
  const rawDetail = qa.status === "error" ? qa.error : qa.summary;
  const detail = typeof rawDetail === "string" ? rawDetail.trim() : "";
  const issues = Array.isArray(qa.issues)
    ? qa.issues.filter((issue) => Boolean(issue?.note?.trim() || issue?.code?.trim()))
    : [];
  return (
    <div className="grid min-w-0 gap-1 text-ui-xs text-muted-foreground" data-job-semantic-qa={verdict || qa.status || ""}>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5">
        <span className="font-medium text-foreground">{t("jobDetailSemanticQa")}</span>
        <span className={qa.status === "error" || verdict === "fail" ? "text-destructive" : verdict === "warn" ? "text-warning" : undefined}>
          {label}
        </span>
        {detail ? <span className="min-w-0 [overflow-wrap:anywhere]">{detail}</span> : null}
      </div>
      {issues.length > 0 && (
        <ul className="m-0 grid list-disc gap-0.5 pl-4 text-ui-2xs">
          {issues.map((issue, index) => (
            <li key={`${issue.at_seconds ?? "na"}-${issue.code ?? "issue"}-${index}`} className="min-w-0 [overflow-wrap:anywhere]">
              {typeof issue.at_seconds === "number" && <span className="timecode mr-1.5">{issue.at_seconds}s</span>}
              {issue.note?.trim() || issue.code}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function jobOutputs(job: Pick<Job, "status" | "result">): JobOutput[] {
  if (job.status !== "succeeded") return [];
  const result = job.result as Record<string, unknown> | null | undefined;
  if (!result || typeof result !== "object") return [];
  if (Array.isArray(result.outputs)) {
    return result.outputs.filter((one): one is JobOutput => {
      const entry = one as Record<string, unknown> | null;
      if (!entry || typeof entry !== "object") return false;
      if (entry.type === "asset") return typeof entry.asset_id === "string" && Boolean(entry.asset_id);
      if (entry.type === "text") return typeof entry.text === "string";
      if (entry.type === "json") return "value" in entry;
      if (entry.type === "note") return typeof entry.note_id === "string" && Boolean(entry.note_id);
      return false;
    });
  }
  const ids = Array.isArray(result.asset_ids)
    ? result.asset_ids.filter((one): one is string => typeof one === "string" && Boolean(one))
    : [];
  if (!ids.length && typeof result.asset_id === "string" && result.asset_id) ids.push(result.asset_id);
  const outputs: JobOutput[] = ids.map((asset_id) => ({ type: "asset", asset_id }));
  if (typeof result.text === "string" && result.text.trim()) outputs.push({ type: "text", text: result.text });
  return outputs;
}

/** 任务详情里的「结果」一段:图 / 视频点开大图,音频就地播,文字和 JSON 摊开(能滚),笔记给一条链接。 */
export function JobResult({ job }: { job: Job }) {
  const t = useI18n();
  const { openImagePreview } = useImagePreview();
  const outputs = jobOutputs(job);
  const result = job.result as Record<string, unknown> | null | undefined;
  const check = result?.check && typeof result.check === "object" ? result.check as {
    decode_ok?: boolean; black_spans?: unknown[]; error?: string;
  } : null;
  const semanticQa = semanticQaOf(result);
  const credits = readStockCredits(result);
  const assetIds = outputs.flatMap((one) => (one.type === "asset" ? [one.asset_id] : []));
  //: 只取这次任务交出来的那几份(按 id 走详情缓存),不为了认出三张图把整个素材库拉回来。
  const { byId } = useAssetDetails(assetIds);
  if (!outputs.length) return null;
  const visual = assetIds.filter((id) => byId.get(id)?.kind !== "audio");
  const gallery: ImagePreviewItem[] = visual.map((id) => {
    const asset = byId.get(id);
    //: assetId:灯箱顶上的「保存到本地」按它取原始文件(见 imagePreviewContext)。
    return asset?.kind === "video"
      ? { src: assetFileUrl(id), title: asset.name, video: true, assetId: id }
      : { src: assetPreviewUrl(id), title: asset?.name, assetId: id };
  });

  return (
    <div className="grid min-w-0 gap-1.5 border-t border-border pt-2" data-job-result="">
      <span className="text-ui-xs font-semibold text-muted-foreground">{t("jobDetailResult")}</span>
      {check && (check.decode_ok === false ? (
        //: 导出检查失败是「一次失败」,走全应用同一张卡;别再单写一行红字和原因(棘轮)。
        <FailureCard
          size="inline"
          lines={2}
          title={t("jobDetailExportFailed")}
          summary={check.error?.trim() || undefined}
          data-job-check=""
        />
      ) : (
        <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-ui-xs text-muted-foreground" data-job-check="">
          <span className="font-medium text-foreground">{t("jobDetailExportCheck")}</span>
          <span>
            {(check.black_spans?.length ?? 0) > 0
              ? t("jobDetailExportBlackSpans").replace("{count}", String(check.black_spans!.length))
              : t("jobDetailExportCheckPassed")}
          </span>
        </div>
      ))}
      {semanticQa && <SemanticQaNotice qa={semanticQa} />}
      {credits.length > 0 && (
        <div className="grid gap-1 rounded-md bg-secondary/40 px-2.5 py-2 text-ui-xs" data-job-credits="">
          <div className="flex items-center justify-between gap-2">
            <span className="font-medium text-foreground">{t("jobDetailCredits")}</span>
            {/* 单独一份文件:发布时贴进视频简介(ADR 0117 §6)。 */}
            <Button
              variant="inline"
              onClick={() => saveBlobToDisk(
                new Blob([stockCreditsText(credits, t("jobDetailCredits"))], { type: "text/plain;charset=utf-8" }),
                t("jobDetailCreditsFile"),
              )}
            >
              <Download />
              {t("jobDetailCreditsDownload")}
            </Button>
          </div>
          {credits.map((one, index) => {
            const title = one.title || one.provider;
            const { creator, license, page_url: href } = one;
            return (
              <div key={`${one.provider}-${one.page_url}-${index}`} className="flex min-w-0 flex-wrap gap-x-1.5 text-muted-foreground">
                {href ? (
                  <a href={href} target="_blank" rel="noreferrer" className="min-w-0 text-primary hover:underline">
                    <Truncate>{title}</Truncate>
                  </a>
                ) : (
                  <Truncate>{title}</Truncate>
                )}
                {creator && <span>· {creator}</span>}
                {license && <span>· {license}</span>}
              </div>
            );
          })}
        </div>
      )}
      {visual.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(88px,1fr))] gap-1.5">
          {visual.map((id, index) => {
            const asset = byId.get(id);
            return (
              <IconButton
                unstyled
                key={id}
                label={asset?.name || t("imagePreviewTitle")}
                onClick={() => openImagePreview({ ...gallery[index], gallery })}
                className="relative aspect-square cursor-zoom-in overflow-hidden rounded-md border border-border bg-panel-inset p-0 hover:border-border-strong"
              >
                <FallbackImage src={assetThumbnailUrl(id)} alt="" loading="lazy" className="absolute inset-0 h-full w-full object-cover" />
                {asset?.kind === "video" && (
                  <Film size={12} className="absolute bottom-1 right-1 text-[#e8eaed] drop-shadow" aria-hidden />
                )}
              </IconButton>
            );
          })}
        </div>
      )}
      {assetIds
        .filter((id) => byId.get(id)?.kind === "audio")
        .map((id) => (
          <div key={id} className="flex min-w-0 items-center gap-2 rounded-md bg-secondary/40 px-2 py-1.5">
            <Music size={14} className="shrink-0 text-muted-foreground" />
            <Truncate className="max-w-[40%] text-ui-xs">{byId.get(id)?.name}</Truncate>
            <AudioPlayerBar src={assetFileUrl(id)} preload="none" showIcon={false} className="h-7 min-w-0 flex-1 px-0" />
          </div>
        ))}
      {outputs.map((one, index) =>
        one.type === "text" ? (
          <div
            key={`text-${index}`}
            className="max-h-56 overflow-auto whitespace-pre-wrap rounded-md bg-secondary/40 px-2.5 py-2 text-ui-xs leading-relaxed text-foreground [overflow-wrap:anywhere]"
          >
            {one.text}
          </div>
        ) : one.type === "json" ? (
          <pre
            key={`json-${index}`}
            className="m-0 max-h-56 overflow-auto rounded-md bg-secondary/40 px-2.5 py-2 font-mono text-ui-2xs leading-snug text-foreground"
          >
            {JSON.stringify(one.value, null, 2)}
          </pre>
        ) : one.type === "note" ? (
          <a
            key={`note-${one.note_id}`}
            href={noteHref(one.note_id, one.revision)}
            className="inline-flex min-w-0 items-center gap-1.5 text-ui-xs text-primary hover:underline"
          >
            <FileText size={13} className="shrink-0" />
            <Truncate>{one.title || t("documentUntitled")}</Truncate>
          </a>
        ) : null,
      )}
    </div>
  );
}
