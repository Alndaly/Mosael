import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Download, Loader2, Plus, RefreshCw, Search, Square } from "lucide-react";

import type { GenerationOption } from "@/api/domains/generation";
import { invokePluginTool, listPluginPackages, type PluginPackage } from "@/api/domains/plugins";
import {
  cancelCreative, getCreativeTask, installCreative, type CreativeTask, type OfflinePlugin,
} from "@/api/domains/studioCreative";
import { capabilityKeys, generationKeys, pluginKeys, studioKeys } from "@/api/queryKeys";
import { useIsDeploymentAdmin } from "@/app/auth";
import { useI18n } from "@/app/preferences";
import { ConfirmDialog } from "@/components/app/modals";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Truncate } from "@/components/ui/truncate";
import { CreativeError, CreativeRow, PersonalDefault } from "./CreativeRow";

const ConnectionCard = React.lazy(() => import("@/features/plugins/PluginsView").then((module) => ({ default: module.ConnectionCard })));
const ModelLibraryDialog = React.lazy(() => import("@/features/plugins/ModelLibrary").then((module) => ({ default: module.ModelLibraryDialog })));
const NewConnectionDialog = React.lazy(() => import("@/features/plugins/PluginsView").then((module) => ({ default: module.NewConnectionDialog })));

const offline = {
  "apple-vision": "creativeVisionHint",
  paddleocr: "creativePaddleHint",
  docling: "creativeDoclingHint",
  mediapipe: "creativeMediaPipeHint",
} as const satisfies Record<OfflinePlugin, string>;

function active(task?: CreativeTask | null) {
  return task?.state === "queued" || task?.state === "running";
}

function OfflineSetup({ plugin, pkg, workspaceId }: { plugin: OfflinePlugin; pkg: PluginPackage; workspaceId: string }) {
  const t = useI18n();
  const admin = useIsDeploymentAdmin();
  const qc = useQueryClient();
  const [confirm, setConfirm] = React.useState(false);
  const [expanded, setExpanded] = React.useState(false);
  const [manual, setManual] = React.useState(false);
  const connection = pkg.instances?.[0];
  const taskKey = studioKeys.creative(plugin);
  const status = useQuery({
    queryKey: taskKey,
    queryFn: () => getCreativeTask(plugin),
    enabled: admin,
    refetchInterval: (query) => active(query.state.data) ? 850 : false,
  });
  const task = status.data;
  const update = useMutation({
    mutationFn: (stop: boolean) => stop ? cancelCreative(plugin) : installCreative(plugin),
    onSuccess: (next) => {
      setConfirm(false);
      qc.setQueryData(taskKey, next);
    },
    onError: () => void qc.invalidateQueries({ queryKey: taskKey }),
  });
  const check = useMutation({
    mutationFn: async (id: string) => {
      const result = await invokePluginTool(id, "check_environment", { workspace_id: workspaceId, input: {} });
      if (!result.output.ready) throw new Error(result.error || t("creativeCheckFailed"));
      return id;
    },
  });
  React.useEffect(() => {
    if (task?.state !== "complete") return;
    void qc.invalidateQueries({ queryKey: pluginKeys.packages() });
    void qc.invalidateQueries({ queryKey: capabilityKeys.choices() });
  }, [task, qc]);
  const blocked = connection && (!connection.enabled || connection.blocked_reason || connection.pending_permissions?.length || connection.missing_config?.length);
  const busy = active(task);
  const checked = connection && !blocked && !check.error &&
    (check.data === connection.id || task?.result?.instance_id === connection.id);
  const stage = task?.stage === "weights" ? t("creativeWeights") : task?.stage === "check" ? t("creativeChecking") : t("creativeWorking");
  return (
    <CreativeRow
      title={pkg.name}
      detail={t(offline[plugin])}
      actions={
        busy ? (
          <Button size="sm" variant="outline" loading={update.isPending || task?.cancelling} onClick={() => update.mutate(true)}>
            <Square size={13} />{t("creativeStop")}
          </Button>
        ) : connection ? (
          <>
            {!blocked && (
              <Button size="sm" variant="outline" loading={check.isPending} onClick={() => check.mutate(connection.id)}>
                <RefreshCw size={14} />{t("creativeCheck")}
              </Button>
            )}
            <Button size="sm" variant="outline" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
              {t("creativeManage")}
            </Button>
          </>
        ) : (
          <>
            <Button variant="ghost" size="sm" onClick={() => setManual(true)}>{t("creativeExisting")}</Button>
            {admin && (
              <Button size="sm" variant="outline" loading={status.isPending} disabled={!pkg.bundled} onClick={() => setConfirm(true)}>
                <Download size={14} />{t("creativeInstall")}
              </Button>
            )}
          </>
        )
      }
    >
      {busy && task && (
        <div role="status" className="grid gap-2">
          <span className="flex items-center gap-2 text-ui-xs text-muted-foreground"><Loader2 className="animate-mosael-spin" size={14} />{stage}</span>
          {task.total > 1 && <Progress value={100 * task.done / task.total} />}
        </div>
      )}
      {blocked && <p className="text-ui-xs text-muted-foreground">{connection.blocked_reason || t("creativeBlocked")}</p>}
      {!busy && checked && (
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 text-ui-xs text-muted-foreground"><Check size={14} />{t("creativeReady")}</span>
          {pkg.provides?.map((capability) => <PersonalDefault key={capability} capability={capability} provider={connection.id} />)}
        </div>
      )}
      {!busy && task?.state === "failed" && !connection && <CreativeError error={new Error(task.error)} />}
      <CreativeError error={status.error ?? check.error ?? (!confirm ? update.error : null)} />
      <ConfirmDialog
        open={confirm}
        title={t("creativeConfirm").replace("{name}", pkg.name)}
        body={t("creativePermission")}
        pending={update.isPending}
        confirmLabel={t("creativeAllow")}
        onCancel={() => { setConfirm(false); update.reset(); }}
        onConfirm={() => update.mutate(false)}
      >
        <CreativeError error={update.error} />
      </ConfirmDialog>
      <React.Suspense fallback={<p role="status">{t("creativeChecking")}</p>}>
        {expanded && connection && <ConnectionCard instance={connection} pkg={pkg} workspaceId={workspaceId} />}
        {manual && <NewConnectionDialog pkg={pkg} open onOpenChange={setManual} onCreated={() => setExpanded(true)} />}
      </React.Suspense>
    </CreativeRow>
  );
}

export type CreativeVisualProps = {
  workspaceId: string;
  visualRepo?: string;
  modelOptions?: readonly (GenerationOption & { value: string })[];
  onSelect?: (value: string, cloneEngine?: string) => void;
};

function ComfySetup({ pkg, workspaceId, modelOptions = [], onSelect, visualRepo }: CreativeVisualProps & { pkg: PluginPackage }) {
  const t = useI18n();
  const admin = useIsDeploymentAdmin();
  const qc = useQueryClient();
  const [open, setOpen] = React.useState(false);
  const [library, setLibrary] = React.useState<{ id: string; focus: { search: string; at: number } } | null>(null);
  const instances = pkg.instances ?? [];
  const enabled = instances.filter((item) => item.enabled && !item.blocked_reason);
  const connected = new Set(enabled.map((item) => item.id));
  const libraries = admin && pkg.provides?.includes("model_library") ? enabled : [];
  const target = libraries.find((item) => item.id === library?.id);
  const local = modelOptions.filter((item) => connected.has(item.plugin_instance_id) && item.adapter_available);
  const refresh = useMutation({
    mutationFn: () => qc.invalidateQueries({ queryKey: generationKeys.options() }),
  });
  return (
    <>
      {visualRepo && (
        <CreativeRow title={visualRepo} detail={t(libraries.length ? "studioModelSearchHint" : "studioModelConnectHint")}
          actions={libraries.map((instance) => (
            <Button key={instance.id} size="sm" variant="outline" className="min-w-0 max-w-full"
              onClick={() => setLibrary({ id: instance.id, focus: { search: visualRepo.slice(visualRepo.lastIndexOf("/") + 1), at: Date.now() } })}>
              <Search /><Truncate>{t("studioModelSearchIn").replace("{name}", instance.name)}</Truncate>
            </Button>
          ))} />
      )}
      {target && library && (
        <React.Suspense fallback={<p role="status">{t("creativeChecking")}</p>}>
          <ModelLibraryDialog open onOpenChange={(next) => { if (!next) setLibrary(null); }}
            instance={target} workspaceId={workspaceId} focus={library.focus} />
        </React.Suspense>
      )}
      <CreativeRow
        title={pkg.name}
        detail={t("creativeComfyHint")}
        actions={
          <>
            {!!instances.length && (
              <Button size="sm" variant="outline" loading={refresh.isPending} onClick={() => refresh.mutate()}>
                <RefreshCw size={14} />{t("creativeRefresh")}
              </Button>
            )}
            <Button size="sm" onClick={() => setOpen(true)}><Plus size={14} />{t("creativeComfyConnect")}</Button>
          </>
        }
      />
      {onSelect && local.map((item) => (
        <CreativeRow
          key={item.value}
          title={item.model_label || item.model}
          detail={item.profile_name}
          actions={<Button size="sm" variant="outline" onClick={() => onSelect(item.value)}>{t("creativeUse")}</Button>}
        />
      ))}
      {onSelect && !local.length && !!instances.length && <p className="text-ui-xs text-muted-foreground">{t("creativeFlowHint")}</p>}
      <React.Suspense fallback={<p role="status">{t("creativeChecking")}</p>}>
        {open && (
          <NewConnectionDialog
            pkg={pkg}
            open
            initialWhere={admin ? "managed" : "server"}
            onOpenChange={setOpen}
            onCreated={() => setOpen(false)}
          />
        )}
        {instances.map((instance) => (
          <ConnectionCard key={instance.id} instance={instance} pkg={pkg} workspaceId={workspaceId} />
        ))}
      </React.Suspense>
    </>
  );
}

export function CreativePlugins({ documents, ...props }: CreativeVisualProps & { documents: boolean }) {
  const t = useI18n();
  const packages = useQuery({ queryKey: pluginKeys.packages(), queryFn: () => listPluginPackages() });
  if (packages.error) return <CreativeError error={packages.error} />;
  if (packages.isPending) return <p role="status">{t("creativeChecking")}</p>;
  const byId = new Map(packages.data.map((pkg) => [pkg.id, pkg]));
  if (!documents) {
    const comfy = byId.get("dev.mosael.comfyui");
    return comfy ? <ComfySetup pkg={comfy} {...props} /> : <p role="alert">{t("creativeMissingPlugin")}</p>;
  }
  const available = (Object.keys(offline) as OfflinePlugin[]).flatMap((plugin) => {
    const pkg = byId.get(`dev.mosael.${plugin}`);
    return pkg ? [<OfflineSetup key={plugin} plugin={plugin} pkg={pkg} workspaceId={props.workspaceId} />] : [];
  });
  return available.length ? <>{available}</> : <p role="alert">{t("creativeMissingPlugin")}</p>;
}
