import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { KeyRound, Plus } from "lucide-react";
import { toast } from "sonner";

import {
  API_BASE,
  createAgentApp,
  editAgentApp,
  listAgentApps,
  revokeAgentApp,
  type AgentApp,
  type AgentAppCreated,
  type AgentAppScope,
  type AgentAppTier,
  type Workspace,
} from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { agentAppKeys } from "@/api/queryKeys";
import { useI18n, usePreferences } from "@/app/preferences";
import type { MessageKey } from "@/app/messages";
import { ConfirmDialog, DIALOG_FIELD, ModalShell, ModalSubmit } from "@/components/app/modals";
import { FailureCard } from "@/components/failure/FailureCard";
import { SettingsEmpty, SettingsGroup, SettingsListBlock, SettingsListItem } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { PERMISSION_LABEL_KEYS } from "@/features/agent/PermissionBadge";
import { CommandLineRow } from "@/features/settings/CommandLineRow";
import { relativeTime } from "@/lib/time";

/** 三项作用域各自的名字与一句说明,按后端 core/app_scopes 的顺序。 */
const SCOPES: readonly { scope: AgentAppScope; label: MessageKey; hint: MessageKey }[] = [
  { scope: "agent:run", label: "agentAppsScopeRun", hint: "agentAppsScopeRunHint" },
  { scope: "tools:call", label: "agentAppsScopeTools", hint: "agentAppsScopeToolsHint" },
  { scope: "cards:approve", label: "agentAppsScopeApprove", hint: "agentAppsScopeApproveHint" },
];

/** 能勾的五档,和缺省勾上的三档(撤不回的两档 —— 对外生效、永久删除 —— 要人自己勾,见 domain/agent_apps)。 */
const TIERS: readonly AgentAppTier[] = ["edit", "render-cost", "ai-cost", "external", "destroy"];
const DEFAULT_TIERS: readonly AgentAppTier[] = ["edit", "render-cost", "ai-cost"];

/**
 * 「外部应用」这一页(ADR 0125 决定 1):给 Claude Code、Codex、脚本这类外部宿主发钥匙。页头在声明层(`settingsSections`)。
 *
 * - **一个应用一把钥匙,限定在这个工作区**:名字、能做的事(作用域)、能替你确认的档位随时可改(还是只认坐在电脑前的人),
 *   令牌不变、它下一次请求就按新的放行;工作区不能改 —— 令牌就是那个工作区的钥匙,换工作区是吊销重建;
 * - 令牌原文只在建好那一刻给一次(后端只存摘要),所以建好之后直接弹出令牌,关掉就再也拿不到;
 * - 「新建应用」只在页头一处:空态只用文字指过去(同一个动作一屏只出现一次)。
 */
export function AgentAppsSection({ workspace }: { workspace: Workspace }) {
  const t = useI18n();
  const qc = useQueryClient();
  const [creating, setCreating] = React.useState(false);
  const [editing, setEditing] = React.useState<AgentApp | null>(null);
  const [created, setCreated] = React.useState<AgentAppCreated | null>(null);
  const [revoking, setRevoking] = React.useState<AgentApp | null>(null);
  const apps = useQuery({ queryKey: agentAppKeys.list(workspace.id), queryFn: () => listAgentApps(workspace.id) });
  const refresh = () => qc.invalidateQueries({ queryKey: agentAppKeys.list(workspace.id) });
  const revoke = useMutation({
    mutationFn: revokeAgentApp,
    onSuccess: () => {
      setRevoking(null);
      void refresh();
    },
    onError: (error) => toast.error(errorText(error)),
  });
  const rows = apps.data ?? [];

  return (
    <>
      <SettingsGroup
        title={t("agentAppsList")}
        actions={
          <Button variant="outline" size="sm" onClick={() => setCreating(true)}>
            <Plus size={13} /> {t("agentAppsAdd")}
          </Button>
        }
      >
        <AppDialog
          open={creating}
          workspaceId={workspace.id}
          onOpenChange={setCreating}
          onSaved={(next) => {
            setCreating(false);
            if ("token" in next) setCreated(next);
            void refresh();
          }}
        />
        <AppDialog
          open={editing !== null}
          workspaceId={workspace.id}
          editing={editing}
          onOpenChange={(next) => !next && setEditing(null)}
          onSaved={() => {
            setEditing(null);
            void refresh();
          }}
        />
        {created && <TokenDialog app={created} onClose={() => setCreated(null)} />}
        <ConfirmDialog
          open={revoking !== null}
          title={t("agentAppsRevokeTitle").replace("{name}", revoking?.name ?? "")}
          body={t("agentAppsRevokeBody")}
          confirmLabel={t("agentAppsRevoke")}
          pending={revoke.isPending}
          onCancel={() => setRevoking(null)}
          onConfirm={() => revoking && revoke.mutate(revoking.id)}
        />

        {apps.isError ? (
          <SettingsEmpty
            icon={<KeyRound size={20} />}
            title={t("pageLoadError")}
            body={errorText(apps.error)}
            action={
              <Button variant="secondary" onClick={() => void apps.refetch()}>
                {t("retry")}
              </Button>
            }
          />
        ) : apps.data && rows.length === 0 ? (
          <SettingsEmpty icon={<KeyRound size={20} />} title={t("agentAppsEmpty")} body={t("agentAppsEmptyHint")} />
        ) : rows.length > 0 ? (
          <SettingsListBlock>
            {rows.map((app) => (
              <AppRow key={app.id} app={app} onEdit={() => setEditing(app)} onRevoke={() => setRevoking(app)} />
            ))}
          </SettingsListBlock>
        ) : null}
      </SettingsGroup>
      <CommandLineRow />
    </>
  );
}

function AppRow({ app, onEdit, onRevoke }: { app: AgentApp; onEdit: () => void; onRevoke: () => void }) {
  const t = useI18n();
  const { locale } = usePreferences();
  const scopes = SCOPES.filter((one) => app.scopes.includes(one.scope)).map((one) => t(one.label));
  const tiers = app.approves.map((tier) => t(PERMISSION_LABEL_KEYS[tier]));
  const usage = !app.expires_at
    ? t("agentAppsExpired")
    : app.last_used_at
      ? t("agentAppsLastUsed").replace("{time}", relativeTime(app.last_used_at, locale))
      : t("agentAppsNeverUsed");
  return (
    <SettingsListItem data-slot="agent-app-row" className="flex items-center justify-between gap-3">
      <div className="grid min-w-0 gap-1">
        <strong className="text-ui-md font-medium">{app.name}</strong>
        <span className="text-ui-sm text-muted-foreground">{scopes.join(" · ")}</span>
        {tiers.length > 0 && (
          <span className="text-ui-sm text-muted-foreground">{t("agentAppsApproves").replace("{tiers}", tiers.join("、"))}</span>
        )}
        <span className="text-ui-xs text-muted-foreground">{usage}</span>
      </div>
      <div className="flex shrink-0 items-center gap-2">
        <Button variant="outline" size="sm" onClick={onEdit}>
          {t("agentAppsEdit")}
        </Button>
        <Button variant="outline" size="sm" onClick={onRevoke}>
          {t("agentAppsRevoke")}
        </Button>
      </div>
    </SettingsListItem>
  );
}

/**
 * 建 / 改一个应用,同一张表。`editing` 给了就是改:表里预填它现在的样子,存的时候令牌不变;没给就是建,建好弹令牌。
 * 打开时按 `editing` 填,关掉清空 —— 两种用法不会互相带着上一次的输入。
 */
function AppDialog({
  open,
  workspaceId,
  editing = null,
  onOpenChange,
  onSaved,
}: {
  open: boolean;
  workspaceId: string;
  editing?: AgentApp | null;
  onOpenChange: (open: boolean) => void;
  onSaved: (app: AgentApp | AgentAppCreated) => void;
}) {
  const t = useI18n();
  const [name, setName] = React.useState("");
  const [scopes, setScopes] = React.useState<AgentAppScope[]>(["agent:run"]);
  const [tiers, setTiers] = React.useState<AgentAppTier[]>([...DEFAULT_TIERS]);
  const save = useMutation({
    mutationFn: (body: { name: string; scopes: AgentAppScope[]; approves: AgentAppTier[] }) =>
      editing ? editAgentApp(editing.id, body) : createAgentApp({ ...body, workspace_id: workspaceId }),
    onSuccess: onSaved,
  });
  const { reset } = save;

  React.useEffect(() => {
    reset();
    if (!open) return;
    setName(editing?.name ?? "");
    setScopes(editing ? [...editing.scopes] : ["agent:run"]);
    // 没勾过「替我确认」的应用,档位从缺省三档起 —— 勾上它时和新建一样。
    setTiers(editing?.approves.length ? [...editing.approves] : [...DEFAULT_TIERS]);
  }, [open, editing, reset]);

  const approving = scopes.includes("cards:approve");
  const ready = name.trim().length > 0 && scopes.length > 0 && (!approving || tiers.length > 0);
  const title = editing ? t("agentAppsEditTitle").replace("{name}", editing.name) : t("agentAppsAddTitle");
  const submit = () => ready && save.mutate({ name: name.trim(), scopes, approves: approving ? tiers : [] });

  return (
    <ModalShell
      open={open}
      onOpenChange={onOpenChange}
      title={title}
      onSubmit={submit}
      footer={
        <>
          <Button variant="outline" size="sm" onClick={() => onOpenChange(false)}>
            {t("cancel")}
          </Button>
          <ModalSubmit size="sm" disabled={!ready} loading={save.isPending}>
            {editing ? t("agentAppsSave") : t("agentAppsCreate")}
          </ModalSubmit>
        </>
      }
    >
      <div className="grid gap-3">
        {editing && <p className="m-0 text-ui-sm leading-[1.5] text-muted-foreground">{t("agentAppsEditHint")}</p>}
        <label className={DIALOG_FIELD}>
          <span>{t("agentAppsName")}</span>
          <Input value={name} maxLength={80} autoFocus placeholder={t("agentAppsNamePlaceholder")} onChange={(e) => setName(e.target.value)} />
        </label>
        <fieldset className="m-0 grid gap-2 border-0 p-0" data-slot="agent-app-scopes">
          <legend className="mb-2 text-ui-sm font-medium">{t("agentAppsScopes")}</legend>
          {SCOPES.map((one) => (
            <label key={one.scope} className="flex cursor-pointer items-start gap-2">
              <Checkbox
                className="mt-0.5"
                checked={scopes.includes(one.scope)}
                onCheckedChange={(value) => setScopes((prev) => toggled(prev, one.scope, value === true, SCOPES.map((s) => s.scope)))}
              />
              <span className="grid gap-1">
                <span className="text-ui-sm">{t(one.label)}</span>
                <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t(one.hint)}</small>
              </span>
            </label>
          ))}
        </fieldset>
        {approving && (
          <fieldset className="m-0 grid gap-2 border-0 border-l-2 border-border-strong py-0 pl-3 pr-0" data-slot="agent-app-tiers">
            <legend className="mb-2 text-ui-sm font-medium">{t("agentAppsTiers")}</legend>
            <div className="flex flex-wrap gap-x-3 gap-y-2">
              {TIERS.map((tier) => (
                <label key={tier} className="flex cursor-pointer items-center gap-2 text-ui-sm">
                  <Checkbox
                    checked={tiers.includes(tier)}
                    onCheckedChange={(value) => setTiers((prev) => toggled(prev, tier, value === true, TIERS))}
                  />
                  {t(PERMISSION_LABEL_KEYS[tier])}
                </label>
              ))}
            </div>
            <small className="text-ui-xs leading-[1.5] text-muted-foreground">{t("agentAppsTiersHint")}</small>
          </fieldset>
        )}
        {save.error && (
          <FailureCard size="inline" status="failed" title={title} summary={errorText(save.error)} copyText={errorText(save.error)} />
        )}
      </div>
    </ModalShell>
  );
}

/** MCP 服务端挂在后端的哪儿(backend/app/mcp/transport_http.MCP_PATH)。 */
const MCP_PATH = "/mcp";

/** 接入 Claude Code 的那一行:HTTP 传输、地址就是这台后端的 `/mcp`、令牌放请求头(ADR 0125 决定 4)。 */
export function claudeCodeCommand(token: string, apiBase: string = API_BASE): string {
  return `claude mcp add --transport http mosael ${apiBase}${MCP_PATH} --header "Authorization: Bearer ${token}"`;
}

/** 建好之后的令牌:只这一次。关掉就再也拿不到 —— 弄丢了吊销重建。顺带给出接入 Claude Code 的整行命令,令牌已经填好。 */
function TokenDialog({ app, onClose }: { app: AgentAppCreated; onClose: () => void }) {
  const t = useI18n();
  const command = claudeCodeCommand(app.token);
  const copy = (text: string, copied: MessageKey) =>
    void navigator.clipboard
      .writeText(text)
      .then(() => toast.success(t(copied)))
      .catch(() => undefined);
  return (
    <ModalShell
      open
      onOpenChange={(next) => !next && onClose()}
      title={t("agentAppsTokenTitle").replace("{name}", app.name)}
      footer={
        <>
          <Button variant="outline" size="sm" onClick={() => copy(app.token, "agentAppsTokenCopied")}>
            {t("agentAppsTokenCopy")}
          </Button>
          <Button size="sm" onClick={onClose}>
            {t("agentAppsTokenDone")}
          </Button>
        </>
      }
    >
      <div className="grid gap-3">
        <div className="grid gap-2">
          <p className="m-0 text-ui-sm leading-[1.5] text-muted-foreground">{t("agentAppsTokenHint")}</p>
          <code data-slot="agent-app-token" className="rounded-md bg-muted px-3 py-2 font-mono text-ui-sm [overflow-wrap:anywhere]">
            {app.token}
          </code>
        </div>
        <div data-slot="agent-app-mcp" className="grid gap-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-ui-sm font-medium">{t("agentAppsMcpTitle")}</span>
            <Button variant="inline" size="sm" onClick={() => copy(command, "agentAppsMcpCopied")}>
              {t("agentAppsMcpCopy")}
            </Button>
          </div>
          <code className="rounded-md bg-muted px-3 py-2 font-mono text-ui-xs [overflow-wrap:anywhere]">{command}</code>
          <small className="text-ui-xs leading-[1.5] text-muted-foreground">
            {t("agentAppsMcpHint").replace("{url}", `${API_BASE}${MCP_PATH}`)}
          </small>
        </div>
      </div>
    </ModalShell>
  );
}

/** 勾 / 取消一项,结果按 `order` 排 —— 发给后端的顺序和界面上一致,测试与留痕读起来都稳定。 */
function toggled<T extends string>(current: readonly T[], item: T, on: boolean, order: readonly T[]): T[] {
  const next = new Set(current);
  if (on) next.add(item);
  else next.delete(item);
  return order.filter((one) => next.has(one));
}
