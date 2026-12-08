"use client";

/**
 * 后台的 ComfyUI 工作流编辑(ADR 0116):工作流只在这里管,数据库是唯一来源。
 *
 * 每一行是一张工作流:名字(通道里的「上游模型」)、ComfyUI「导出 (API)」得到的图、把任务输入接到节点上的绑定、可选的生成时长。
 * 改动时把这一张交给 Cloud 预览(`/admin/providers/workflow-preview`):和保存走同一套核对,能存就说它交出什么、
 * 桌面端会看到哪几项参数,不能存就原样给出 Cloud 的原因。**规则只在 Cloud 一处**,这里不重抄。
 */

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { FileJson, Plus, Trash2 } from "lucide-react";

import { AButton, AInput, Field } from "@/components/admin/controls";
import { CodeEditor } from "@/components/ui/code-editor";
import type { Locale } from "@/i18n/config";
import type { Messages } from "@/i18n/messages";
import { cloudAdmin, CloudApiError, type AdminWorkflowPreview } from "@/lib/cloud";

type Copy = Messages["admin"];

/** 编辑中的一行。绑定按文本存,允许写到一半不是合法 JSON。 */
export type WorkflowDraft = {
  key: string;
  name: string;
  prompt: Record<string, unknown> | null;
  bindingsText: string;
  seconds: string;
};

const NEW_BINDINGS = JSON.stringify({ prompt: "" }, null, 2);

export function draftsFromConfig(config: Record<string, unknown>): WorkflowDraft[] {
  const workflows = config.workflows;
  if (!workflows || typeof workflows !== "object") return [];
  return Object.entries(workflows as Record<string, Record<string, unknown>>).map(([name, workflow]) => ({
    key: name,
    name,
    prompt: workflow.prompt && typeof workflow.prompt === "object" ? (workflow.prompt as Record<string, unknown>) : null,
    bindingsText: JSON.stringify(workflow.bindings ?? {}, null, 2),
    seconds: typeof workflow.seconds === "number" ? String(workflow.seconds) : "",
  }));
}

function workflowOf(draft: WorkflowDraft): Record<string, unknown> | null {
  let bindings: unknown;
  try { bindings = JSON.parse(draft.bindingsText || "{}"); } catch { return null; }
  const seconds = draft.seconds.trim() ? Number(draft.seconds) : undefined;
  return { prompt: draft.prompt ?? {}, bindings, ...(seconds !== undefined ? { seconds } : {}) };
}

/** 草稿 → 供应商配置。名字空 / 重复、绑定写坏都在这里拦下,带着能直接给人看的原因。 */
export function configFromDrafts(drafts: WorkflowDraft[], copy: Copy): { config: Record<string, unknown> } | { problem: string } {
  const workflows: Record<string, unknown> = {};
  for (const draft of drafts) {
    const name = draft.name.trim();
    if (!name) return { problem: copy.workflowNameEmpty };
    if (name in workflows) return { problem: copy.workflowNameDuplicate.replace("{name}", name) };
    const workflow = workflowOf(draft);
    if (!workflow) return { problem: `${name}: ${copy.workflowBindingsInvalid}` };
    workflows[name] = workflow;
  }
  return { config: { workflows } };
}

export function ComfyWorkflowsEditor({ copy, locale, drafts, onChange }: {
  copy: Copy; locale: Locale; drafts: WorkflowDraft[]; onChange: (drafts: WorkflowDraft[]) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const update = (key: string, patch: Partial<WorkflowDraft>) =>
    onChange(drafts.map((draft) => (draft.key === key ? { ...draft, ...patch } : draft)));
  const add = () => {
    const key = `new-${Date.now()}`;
    onChange([...drafts, { key, name: `workflow-${drafts.length + 1}`, prompt: null, bindingsText: NEW_BINDINGS, seconds: "" }]);
    setOpen(key);
  };
  return (
    <Field label={copy.comfyuiWorkflows}>
      <p className="m-0 text-xs leading-5 text-muted-foreground">{copy.comfyuiWorkflowsHint}</p>
      {drafts.length === 0 ? (
        <p className="m-0 rounded-md border border-dashed border-border px-3 py-3 text-center text-sm text-muted-foreground">{copy.workflowEmpty}</p>
      ) : (
        <ul className="m-0 grid list-none rounded-md border border-border p-0 [&>li+li]:border-t [&>li+li]:border-border">
          {drafts.map((draft) => (
            <WorkflowRow
              key={draft.key}
              copy={copy}
              locale={locale}
              draft={draft}
              expanded={open === draft.key}
              onToggle={() => setOpen(open === draft.key ? null : draft.key)}
              onChange={(patch) => update(draft.key, patch)}
              onDelete={() => onChange(drafts.filter((one) => one.key !== draft.key))}
            />
          ))}
        </ul>
      )}
      <div>
        <AButton type="button" variant="outline" onClick={add}><Plus className="size-4" aria-hidden />{copy.workflowAdd}</AButton>
      </div>
    </Field>
  );
}

type Preview = { state: "checking" } | { state: "ok"; preview: AdminWorkflowPreview } | { state: "bad"; reason: string };

/**
 * 这一张交给 Cloud 预览;改动停 400ms 再问,免得每敲一个字一个请求。
 * 绑定写坏在渲染时就判(不必问 Cloud);结果按「问的是哪一版」对上号,旧的回包不会盖住新的。
 */
function usePreview(draft: WorkflowDraft, copy: Copy, locale: Locale): Preview {
  const workflow = useMemo(() => workflowOf(draft), [draft]);
  const asked = workflow ? JSON.stringify([draft.name.trim(), workflow]) : "";
  const [answer, setAnswer] = useState<{ asked: string; preview: Preview } | null>(null);
  useEffect(() => {
    if (!asked) return;
    const [name, body] = JSON.parse(asked) as [string, Record<string, unknown>];
    let alive = true;
    const timer = setTimeout(() => {
      cloudAdmin.previewWorkflow(name || "?", body).then(
        ({ preview }) => { if (alive) setAnswer({ asked, preview: { state: "ok", preview } }); },
        (failure: unknown) => {
          if (!alive) return;
          const reason = failure instanceof CloudApiError ? failure.text(locale) : String(failure);
          setAnswer({ asked, preview: { state: "bad", reason } });
        },
      );
    }, 400);
    return () => { alive = false; clearTimeout(timer); };
  }, [asked, locale]);
  if (!workflow) return { state: "bad", reason: copy.workflowBindingsInvalid };
  return answer?.asked === asked ? answer.preview : { state: "checking" };
}

function WorkflowRow({ copy, locale, draft, expanded, onToggle, onChange, onDelete }: {
  copy: Copy; locale: Locale; draft: WorkflowDraft; expanded: boolean;
  onToggle: () => void; onChange: (patch: Partial<WorkflowDraft>) => void; onDelete: () => void;
}) {
  const preview = usePreview(draft, copy, locale);
  return (
    <li className="grid gap-2 px-3 py-3">
      <div className="flex items-center gap-2">
        <div className="grid min-w-0 flex-1 gap-1">
          <span className="truncate font-mono text-sm font-medium">{draft.name || "—"}</span>
          <PreviewLine copy={copy} preview={preview} />
        </div>
        <AButton type="button" variant="ghost" size="sm" onClick={onToggle} aria-expanded={expanded}>
          {expanded ? copy.workflowCollapse : copy.workflowEdit}
        </AButton>
        <AButton type="button" variant="ghost" size="sm" onClick={onDelete} aria-label={`${copy.workflowDelete}: ${draft.name}`}>
          <Trash2 className="size-4" aria-hidden />
        </AButton>
      </div>
      {expanded && <WorkflowForm copy={copy} draft={draft} onChange={onChange} />}
    </li>
  );
}

function PreviewLine({ copy, preview }: { copy: Copy; preview: Preview }) {
  if (preview.state === "checking") return <span className="text-xs text-muted-foreground">{copy.workflowChecking}</span>;
  if (preview.state === "bad") return <span className="text-xs leading-5 text-destructive">{preview.reason}</span>;
  const { kind, node_count: nodes, parameters } = preview.preview;
  const kindLabel = { image: copy.workflowKindImage, video: copy.workflowKindVideo, audio: copy.workflowKindAudio }[kind];
  const items = parameterLabels(parameters, copy);
  return (
    <span className="text-xs leading-5 text-muted-foreground">
      {[kindLabel, copy.workflowNodes.replace("{count}", String(nodes)), items.length ? items.join(" · ") : copy.workflowOnlyPrompt].join(" · ")}
    </span>
  );
}

/** 描述符 → 一行人话:桌面端会摆出来的那几项。 */
function parameterLabels(parameters: AdminWorkflowPreview["parameters"], copy: Copy): string[] {
  const keys = new Set(parameters.parameter_keys);
  const limits = (parameters.source_limits ?? {}) as Record<string, number>;
  const required = new Set(((parameters.requires_source ?? []) as string[][]).flat());
  const labels: string[] = [];
  if (keys.has("num_images") && typeof parameters.max_num_images === "number") {
    labels.push(copy.workflowParamCount.replace("{max}", String(parameters.max_num_images)));
  }
  if (Array.isArray(parameters.aspect_ratios)) {
    labels.push(copy.workflowParamRatios.replace("{count}", String(parameters.aspect_ratios.length)));
  }
  if (keys.has("duration_seconds") && typeof parameters.max_duration_seconds === "number") {
    labels.push(copy.workflowParamDuration
      .replace("{min}", String(parameters.min_duration_seconds ?? 1))
      .replace("{max}", String(parameters.max_duration_seconds)));
  }
  if (keys.has("negative_prompt")) labels.push(copy.workflowParamNegative);
  if (keys.has("reference_image")) {
    const template = required.has("reference_image") ? copy.workflowParamReferenceRequired : copy.workflowParamReference;
    labels.push(template.replace("{count}", String(limits.reference_image ?? 1)));
  }
  if (keys.has("first_frame")) labels.push(copy.workflowParamFirstFrame);
  if (keys.has("last_frame")) labels.push(copy.workflowParamLastFrame);
  return labels;
}

function WorkflowForm({ copy, draft, onChange }: {
  copy: Copy; draft: WorkflowDraft; onChange: (patch: Partial<WorkflowDraft>) => void;
}) {
  const fileInput = useRef<HTMLInputElement>(null);
  const [fileError, setFileError] = useState("");
  const fileErrorId = useId();
  const nodes = draft.prompt ? Object.keys(draft.prompt).length : 0;
  const pick = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text()) as unknown;
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not an object");
      setFileError("");
      onChange({ prompt: parsed as Record<string, unknown> });
    } catch {
      setFileError(copy.workflowFileInvalid);
    }
  };
  return (
    <div className="grid gap-3 pt-1">
      <Field label={copy.workflowName}>
        <AInput value={draft.name} onChange={(event) => onChange({ name: event.target.value })} className="font-mono" />
      </Field>
      <Field label={copy.workflowGraph}>
        {/* 原生文件框留着做能力(键盘、读屏、系统对话框),外观交给下面那颗按钮 —— 和社区上传同一个做法。 */}
        <input
          ref={fileInput}
          type="file"
          accept=".json,application/json"
          onChange={(event) => void pick(event)}
          className="sr-only"
          aria-label={draft.prompt ? copy.workflowReplace : copy.workflowUpload}
          aria-invalid={Boolean(fileError)}
          aria-describedby={fileError ? fileErrorId : undefined}
        />
        <div className="flex flex-wrap items-center gap-2">
          <AButton type="button" variant="outline" onClick={() => fileInput.current?.click()}>
            <FileJson className="size-4" aria-hidden />{draft.prompt ? copy.workflowReplace : copy.workflowUpload}
          </AButton>
          <span className="text-xs text-muted-foreground">
            {draft.prompt ? copy.workflowNodes.replace("{count}", String(nodes)) : copy.workflowNoGraph}
          </span>
        </div>
        {fileError && <span id={fileErrorId} className="text-xs text-destructive">{fileError}</span>}
      </Field>
      <Field label={copy.workflowBindings}>
        <CodeEditor value={draft.bindingsText} onChange={(bindingsText) => onChange({ bindingsText })} minHeight={160} />
      </Field>
      <Field label={copy.workflowSeconds}>
        <AInput
          type="number"
          min={1}
          max={3600}
          inputMode="numeric"
          value={draft.seconds}
          onChange={(event) => onChange({ seconds: event.target.value })}
          className="max-w-40"
        />
        <span className="text-xs text-muted-foreground">{copy.workflowSecondsHint}</span>
      </Field>
    </div>
  );
}
