import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Webhook } from "lucide-react";
import { toast } from "sonner";

import {
  createAgentHook,
  deleteAgentHook,
  listAgentHooks,
  listWorkflows,
  setAgentHookEnabled,
  type AgentHook,
  type AgentHookAction,
  type AgentHookCreate,
  type AgentHookMoment,
  type Workspace,
} from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { agentHookKeys, workflowKeys } from "@/api/queryKeys";
import { useIsDeploymentAdmin } from "@/app/auth";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { ConfirmDialog, DIALOG_FIELD, ModalShell, ModalSubmit } from "@/components/app/modals";
import { FailureCard } from "@/components/failure/FailureCard";
import { SettingsEmpty, SettingsGroup, SettingsListBlock, SettingsListItem } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Truncate } from "@/components/ui/truncate";
import { PermissionBadge } from "@/features/agent/PermissionBadge";

/** 四个时刻,按一轮里发生的先后(后端 domain/agent/hooks/catalog.MOMENTS)。 */
export const HOOK_MOMENTS: readonly { moment: AgentHookMoment; label: MessageKey; hint: MessageKey }[] = [
  { moment: "turn_start", label: "agentHooksMomentTurnStart", hint: "agentHooksMomentTurnStartHint" },
  { moment: "before_tool", label: "agentHooksMomentBeforeTool", hint: "agentHooksMomentBeforeToolHint" },
  { moment: "after_tool", label: "agentHooksMomentAfterTool", hint: "agentHooksMomentAfterToolHint" },
  { moment: "turn_end", label: "agentHooksMomentTurnEnd", hint: "agentHooksMomentTurnEndHint" },
];

export const HOOK_MOMENT_LABELS = Object.fromEntries(HOOK_MOMENTS.map((one) => [one.moment, one.label])) as Record<
  AgentHookMoment,
  MessageKey
>;

/** 只有这两个时刻绑着一次工具调用,条件里才有「工具名」。 */
const TOOL_MOMENTS: ReadonlySet<AgentHookMoment> = new Set(["before_tool", "after_tool"]);

/** 对话的出处(ADR 0044 的地方种类,后端 domain/agent/places.KINDS)。 */
const PLACES: readonly { kind: string; label: MessageKey }[] = [
  { kind: "studio", label: "agentHooksPlaceStudio" },
  { kind: "project", label: "agentHooksPlaceProject" },
  { kind: "note", label: "agentHooksPlaceNote" },
  { kind: "board", label: "agentHooksPlaceBoard" },
  { kind: "workflow", label: "agentHooksPlaceWorkflow" },
  { kind: "scene", label: "agentHooksPlaceScene" },
  { kind: "comfyui", label: "agentHooksPlaceComfy" },
];

/**
 * 「Hooks」这一页(ADR 0126 决定 4):工作区的规矩 —— 到了一轮里的某个时刻、满足条件,就自动跑一条本机命令或一个工作流。
 * 页头在声明层(`settingsSections`)。
 *
 * - **一行一条规矩**:名字、什么时候(时刻 + 工具 + 出处)、做什么(命令和目录 / 工作流);右边是开关和删除;
 * - **动作建好就不改**:没有「编辑」—— 本机命令是人逐字批过的,改了就不是批过的那一条;要改就新建一条;
 * - 「新建 hook」只在组头一处:空态只用文字指过去(同一个动作一屏只出现一次)。
 */
export function AgentHooksSection({ workspace }: { workspace: Workspace }) {
  const t = useI18n();
  const qc = useQueryClient();
  const [creating, setCreating] = React.useState(false);
  const [deleting, setDeleting] = React.useState<AgentHook | null>(null);
  const hooks = useQuery({ queryKey: agentHookKeys.list(workspace.id), queryFn: () => listAgentHooks(workspace.id) });
  const refresh = () => qc.invalidateQueries({ queryKey: agentHookKeys.list(workspace.id) });
  const toggle = useMutation({
    mutationFn: ({ hook, enabled }: { hook: AgentHook; enabled: boolean }) => setAgentHookEnabled(workspace.id, hook.id, enabled),
    onSuccess: () => void refresh(),
    onError: (error) => toast.error(errorText(error)),
  });
  const remove = useMutation({
    mutationFn: (hook: AgentHook) => deleteAgentHook(workspace.id, hook.id),
    onSuccess: () => {
      setDeleting(null);
      void refresh();
    },
    onError: (error) => toast.error(errorText(error)),
  });
  const rows = hooks.data ?? [];

  return (
    <SettingsGroup
      title={t("agentHooksList")}
      actions={
        <Button variant="outline" size="sm" onClick={() => setCreating(true)}>
          <Plus size={13} /> {t("agentHooksAdd")}
        </Button>
      }
    >
      <HookDialog
        open={creating}
        workspaceId={workspace.id}
        onOpenChange={setCreating}
        onSaved={() => {
          setCreating(false);
          void refresh();
        }}
      />
      <ConfirmDialog
        open={deleting !== null}
        title={t("agentHooksDeleteTitle").replace("{name}", deleting?.label ?? "")}
        body={t("agentHooksDeleteBody")}
        confirmLabel={t("agentHooksDelete")}
        pending={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting)}
      />

      {hooks.isError ? (
        <SettingsEmpty
          icon={<Webhook size={20} />}
          title={t("pageLoadError")}
          body={errorText(hooks.error)}
          action={
            <Button variant="secondary" onClick={() => void hooks.refetch()}>
              {t("retry")}
            </Button>
          }
        />
      ) : hooks.data && rows.length === 0 ? (
        <SettingsEmpty icon={<Webhook size={20} />} title={t("agentHooksEmpty")} body={t("agentHooksEmptyHint")} />
      ) : rows.length > 0 ? (
        <SettingsListBlock>
          {rows.map((hook) => (
            <HookRow
              key={hook.id}
              hook={hook}
              onToggle={(enabled) => toggle.mutate({ hook, enabled })}
              onDelete={() => setDeleting(hook)}
            />
          ))}
        </SettingsListBlock>
      ) : null}
    </SettingsGroup>
  );
}

/** 「什么时候」那一句:时刻 · 工具 · 出处。 */
export function hookCondition(
  t: ReturnType<typeof useI18n>,
  hook: { moment: AgentHookMoment; tool_pattern?: string; places?: string[] },
): string {
  const places = hook.places ?? [];
  const parts = [t(HOOK_MOMENT_LABELS[hook.moment])];
  if (TOOL_MOMENTS.has(hook.moment)) parts.push(hook.tool_pattern || t("agentHooksAnyTool"));
  parts.push(
    places.length
      ? PLACES.filter((one) => places.includes(one.kind)).map((one) => t(one.label)).join("、")
      : t("agentHooksAllPlaces"),
  );
  return parts.join(" · ");
}

function HookRow({ hook, onToggle, onDelete }: { hook: AgentHook; onToggle: (enabled: boolean) => void; onDelete: () => void }) {
  const t = useI18n();
  return (
    <SettingsListItem data-slot="agent-hook-row" className="flex items-center justify-between gap-3">
      <div className="grid min-w-0 gap-1">
        <strong className="text-ui-md font-medium">{hook.label}</strong>
        <span className="text-ui-sm text-muted-foreground">{hookCondition(t, hook)}</span>
        {hook.action === "command" ? (
          <span className="grid min-w-0 gap-1">
            <Truncate as="code" className="font-mono text-ui-sm">
              {hook.command}
            </Truncate>
            <Truncate className="text-ui-xs text-muted-foreground">{t("agentHooksRunsIn").replace("{cwd}", hook.cwd)}</Truncate>
          </span>
        ) : (
          <span className="text-ui-sm">{t("agentHooksRunsWorkflow").replace("{name}", hook.workflow_name)}</span>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Switch
          checked={hook.enabled}
          aria-label={t("agentHooksEnabledLabel").replace("{name}", hook.label)}
          onCheckedChange={onToggle}
        />
        <Button variant="outline" size="sm" onClick={onDelete}>
          {t("agentHooksDelete")}
        </Button>
      </div>
    </SettingsListItem>
  );
}

type Draft = {
  label: string;
  moment: AgentHookMoment;
  toolPattern: string;
  places: string[];
  action: AgentHookAction;
  command: string;
  cwd: string;
  workflowId: string;
};

const EMPTY_DRAFT: Draft = {
  label: "",
  moment: "before_tool",
  toolPattern: "",
  places: [],
  action: "command",
  command: "",
  cwd: "",
  workflowId: "",
};

function bodyOf(draft: Draft): AgentHookCreate {
  const common = {
    label: draft.label.trim(),
    moment: draft.moment,
    tool_pattern: TOOL_MOMENTS.has(draft.moment) ? draft.toolPattern.trim() : "",
    places: draft.places,
    action: draft.action,
  };
  return draft.action === "command"
    ? { ...common, command: draft.command.trim(), cwd: draft.cwd.trim() }
    : { ...common, command: "", cwd: "", workflow_id: draft.workflowId };
}

/**
 * 新建一条 hook。**本机命令要过两步**:填好之后是一页「批准」—— 命令、目录、什么时候跑、「以后每次自动跑、不再问」
 * 摆在人面前,带着 `external` 档的标记(和确认卡上同一个),按「批准并保存」才发请求。这一页就是 ADR 0126 决定 4 里
 * 「建这一行时过一张 external 档的卡」:hook 只由人在这里建,卡就是这一步。工作流动作没有这一步 —— 它的节点照常各自开卡。
 */
function HookDialog({
  open,
  workspaceId,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  workspaceId: string;
  onOpenChange: (open: boolean) => void;
  onSaved: (hook: AgentHook) => void;
}) {
  const t = useI18n();
  const isAdmin = useIsDeploymentAdmin();
  const [draft, setDraft] = React.useState<Draft>(EMPTY_DRAFT);
  const [approving, setApproving] = React.useState(false);
  const workflows = useQuery({
    queryKey: workflowKeys.list(workspaceId),
    queryFn: () => listWorkflows(workspaceId),
    enabled: open && draft.action === "workflow",
  });
  const save = useMutation({ mutationFn: (body: AgentHookCreate) => createAgentHook(workspaceId, body), onSuccess: onSaved });
  const { reset } = save;

  React.useEffect(() => {
    reset();
    if (!open) return;
    setDraft({ ...EMPTY_DRAFT, action: isAdmin ? "command" : "workflow" });
    setApproving(false);
  }, [open, isAdmin, reset]);

  const patch = (next: Partial<Draft>) => setDraft((prev) => ({ ...prev, ...next }));
  const ready =
    draft.label.trim().length > 0 &&
    (draft.action === "command" ? draft.command.trim().length > 0 && draft.cwd.trim().length > 0 : draft.workflowId.length > 0);
  const title = approving ? t("agentHooksApproveTitle") : t("agentHooksAddTitle");
  const submit = () => {
    if (!ready) return;
    if (draft.action === "command" && !approving) setApproving(true);
    else save.mutate(bodyOf(draft));
  };

  return (
    <ModalShell
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      onSubmit={submit}
      footer={
        approving ? (
          <>
            <Button variant="outline" size="sm" onClick={() => setApproving(false)}>
              {t("agentHooksBack")}
            </Button>
            <ModalSubmit size="sm" loading={save.isPending}>
              {t("agentHooksApprove")}
            </ModalSubmit>
          </>
        ) : (
          <>
            <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
              {t("cancel")}
            </Button>
            <ModalSubmit size="sm" disabled={!ready} loading={save.isPending}>
              {draft.action === "command" ? t("agentHooksContinue") : t("agentHooksCreate")}
            </ModalSubmit>
          </>
        )
      }
    >
      {approving ? (
        <HookApproval draft={draft} />
      ) : (
        <HookForm draft={draft} patch={patch} isAdmin={isAdmin} workflows={workflows.data ?? []} />
      )}
      {save.error && (
        <FailureCard size="inline" status="failed" title={title} summary={errorText(save.error)} copyText={errorText(save.error)} />
      )}
    </ModalShell>
  );
}

function HookForm({
  draft,
  patch,
  isAdmin,
  workflows,
}: {
  draft: Draft;
  patch: (next: Partial<Draft>) => void;
  isAdmin: boolean;
  workflows: readonly { id: string; name: string }[];
}) {
  const t = useI18n();
  const moment = HOOK_MOMENTS.find((one) => one.moment === draft.moment);
  return (
    <div className="grid gap-3" data-slot="agent-hook-form">
      <label className={DIALOG_FIELD}>
        <span>{t("agentHooksName")}</span>
        <Input value={draft.label} maxLength={120} autoFocus placeholder={t("agentHooksNamePlaceholder")} onChange={(e) => patch({ label: e.target.value })} />
      </label>
      <label className={DIALOG_FIELD}>
        <span>{t("agentHooksMoment")}</span>
        <Select value={draft.moment} onValueChange={(value) => patch({ moment: value as AgentHookMoment })}>
          <SelectTrigger aria-label={t("agentHooksMoment")}>
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {HOOK_MOMENTS.map((one) => (
              <SelectItem key={one.moment} value={one.moment}>
                {t(one.label)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {moment && <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t(moment.hint)}</small>}
      </label>
      {TOOL_MOMENTS.has(draft.moment) && (
        <label className={DIALOG_FIELD}>
          <span>{t("agentHooksTools")}</span>
          <Input
            value={draft.toolPattern}
            maxLength={200}
            className="font-mono"
            placeholder={t("agentHooksToolsPlaceholder")}
            onChange={(e) => patch({ toolPattern: e.target.value })}
          />
        </label>
      )}
      <fieldset className="m-0 grid gap-2 border-0 p-0" data-slot="agent-hook-places">
        <legend className="mb-2 text-ui-sm font-medium">{t("agentHooksPlaces")}</legend>
        <div className="flex flex-wrap gap-x-3 gap-y-2">
          {PLACES.map((one) => (
            <label key={one.kind} className="flex cursor-pointer items-center gap-2 text-ui-sm">
              <Checkbox
                checked={draft.places.includes(one.kind)}
                onCheckedChange={(value) =>
                  patch({
                    places: value === true
                      ? PLACES.map((p) => p.kind).filter((kind) => kind === one.kind || draft.places.includes(kind))
                      : draft.places.filter((kind) => kind !== one.kind),
                  })
                }
              />
              {t(one.label)}
            </label>
          ))}
        </div>
        <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t("agentHooksPlacesHint")}</small>
      </fieldset>
      <div className={DIALOG_FIELD}>
        <span>{t("agentHooksAction")}</span>
        <Segmented
          aria-label={t("agentHooksAction")}
          fill
          value={draft.action}
          onValueChange={(action) => patch({ action })}
          options={[
            { value: "command", label: t("agentHooksActionCommand"), disabled: !isAdmin },
            { value: "workflow", label: t("agentHooksActionWorkflow") },
          ]}
        />
        {!isAdmin && <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t("agentHooksCommandAdminOnly")}</small>}
      </div>
      {draft.action === "command" ? (
        <>
          <label className={DIALOG_FIELD}>
            <span>{t("agentHooksCommand")}</span>
            <Input
              value={draft.command}
              maxLength={2000}
              className="font-mono"
              placeholder={t("agentHooksCommandPlaceholder")}
              onChange={(e) => patch({ command: e.target.value })}
            />
            <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t("agentHooksCommandHelp")}</small>
          </label>
          <label className={DIALOG_FIELD}>
            <span>{t("agentHooksCwd")}</span>
            <Input
              value={draft.cwd}
              maxLength={4096}
              className="font-mono"
              placeholder={t("agentHooksCwdPlaceholder")}
              onChange={(e) => patch({ cwd: e.target.value })}
            />
            <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t("agentHooksCwdHelp")}</small>
          </label>
        </>
      ) : (
        <label className={DIALOG_FIELD}>
          <span>{t("agentHooksWorkflow")}</span>
          <Select value={draft.workflowId} onValueChange={(workflowId) => patch({ workflowId })}>
            <SelectTrigger aria-label={t("agentHooksWorkflow")}>
              <SelectValue placeholder={t("agentHooksWorkflowPlaceholder")} />
            </SelectTrigger>
            <SelectContent>
              {workflows.map((one) => (
                <SelectItem key={one.id} value={one.id}>
                  {one.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t("agentHooksWorkflowHelp")}</small>
        </label>
      )}
    </div>
  );
}

/** 批准那一页:和确认卡同一个 `external` 档标记;命令和目录逐字摆出来,批的就是这几个字。 */
function HookApproval({ draft }: { draft: Draft }) {
  const t = useI18n();
  const body = bodyOf(draft);
  return (
    <div className="grid gap-3" data-slot="agent-hook-approval">
      <div className="flex items-center gap-2">
        <PermissionBadge permission="external" />
        <span className="text-ui-sm text-muted-foreground">{hookCondition(t, body)}</span>
      </div>
      <div className="grid gap-1 border-l-2 border-border-strong pl-3">
        <code className="whitespace-pre-wrap break-all font-mono text-ui-sm">{body.command}</code>
        <span className="break-all text-ui-xs text-muted-foreground">{t("agentHooksRunsIn").replace("{cwd}", body.cwd ?? "")}</span>
      </div>
      <p className="m-0 text-ui-sm leading-[1.5]">
        {t("agentHooksApproveBody").replace("{moment}", t(HOOK_MOMENT_LABELS[draft.moment]))}
      </p>
    </div>
  );
}
