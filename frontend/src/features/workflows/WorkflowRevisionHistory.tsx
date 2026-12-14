import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { GitCommitVertical, Loader2, RotateCcw } from "lucide-react";
import { toast } from "sonner";

import {
  listWorkflowRevisions,
  restoreWorkflowRevision,
  type Workflow,
  type WorkflowRevision,
} from "@/api/client";
import { workflowKeys } from "@/api/queryKeys";
import { useAuth } from "@/app/auth";
import { useI18n, usePreferences } from "@/app/preferences";
import { AttestRevisionButton } from "@/features/workflows/AttestRevisionButton";
import type { MessageKey } from "@/app/messages";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { cn } from "@/lib/utils";
import { parseServerTime, relativeTime } from "@/lib/time";

const SOURCE_LABELS: Record<string, MessageKey> = {
  create: "wfRevisionSourceCreate",
  edit: "wfRevisionSourceEdit",
  restore: "wfRevisionSourceRestore",
  import: "wfRevisionSourceImport",
  template: "wfRevisionSourceTemplate",
  agent: "wfRevisionSourceAgent",
  migration: "wfRevisionSourceMigration",
  rename: "wfRevisionSourceRename",
};

function absoluteTime(iso: string, locale: string): string {
  return parseServerTime(iso).toLocaleString(locale);
}

export function WorkflowRevisionHistory({
  workflow,
  open,
  onOpenChange,
  onRestored,
}: {
  workflow: Workflow;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRestored: (workflow: Workflow) => void;
}) {
  const t = useI18n();
  const { locale } = usePreferences();
  const qc = useQueryClient();
  const [pending, setPending] = React.useState<WorkflowRevision | null>(null);
  const me = useAuth().user?.id ?? null;
  const revisions = useQuery({
    // 修订号属于查询身份。只按 workflow.id 缓存时，面板第一次在 v3 打开后会一直复用那三行，
    // 即使后台轮询已经把工作流本身更新到 v7——标题显示 v7，列表却只到 v3。
    queryKey: ["workflow-revisions", workflow.id, workflow.revision],
    queryFn: () => listWorkflowRevisions(workflow.id),
    enabled: open,
    // Dialog 组件常驻，只切 open；每次重开都重新确认服务端窗口，不能把旧缓存当完整历史。
    refetchOnMount: "always",
  });
  const restore = useMutation({
    mutationFn: (revision: number) => restoreWorkflowRevision(workflow.id, revision),
    onSuccess: (saved) => {
      setPending(null);
      onOpenChange(false);
      onRestored(saved);
      void qc.invalidateQueries({ queryKey: ["workflow-revisions", workflow.id] });
      void qc.invalidateQueries({ queryKey: workflowKeys.list(workflow.workspace_id) });
      toast.success(t("wfRevisionRestored").replace("{version}", String(saved.revision)));
    },
    onError: (error: Error) => toast.error(t("wfRevisionRestoreFailed"), { description: error.message }),
  });

  return (
    <>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          if (!restore.isPending) onOpenChange(next);
        }}
      >
        <DialogContent className="max-h-[min(720px,calc(100vh-32px))] w-[min(620px,calc(100vw-32px))] max-w-[calc(100vw-32px)] grid-rows-[auto_minmax(0,1fr)] overflow-hidden p-0">
          <DialogHeader className="border-b border-divider px-6 py-6 pr-14">
            <DialogTitle className="flex items-center gap-2">
              <GitCommitVertical size={17} className="text-primary" />
              {t("wfRevisionHistory")}
              <Badge variant="secondary" className="ml-1 px-1.5 py-0 font-mono text-ui-2xs">
                v{workflow.revision}
              </Badge>
            </DialogTitle>
            <DialogDescription>{t("wfRevisionHistoryDesc")}</DialogDescription>
          </DialogHeader>
          <div className="min-h-0 overflow-y-auto p-3">
            {revisions.isLoading && (
              <div className="grid min-h-40 place-items-center text-muted-foreground">
                <Loader2 size={18} className="animate-mosael-spin" />
              </div>
            )}
            {revisions.isError && (
              <div className="grid min-h-40 place-items-center px-8 text-center text-ui-sm text-destructive">
                {revisions.error.message}
              </div>
            )}
            <ol className="m-0 flex list-none flex-col gap-1.5 p-0">
              {(revisions.data ?? []).map((item) => {
                const current = item.revision === workflow.revision;
                const sameContent = item.graph_hash === workflow.graph_hash;
                const sourceKey = SOURCE_LABELS[item.source];
                const attested = item.attested_by ?? [];
                // 担保人 = 作者 + 认可过它的人(见后端 domain/authority)。别人改的、我还没认可的那一版
                // 才给「认可这一版」:只有它借不到我的私有账号 / 档案 / 本机文件。
                const iVouch = me !== null && (item.created_by === me || attested.includes(me));
                return (
                  <li
                    key={item.id}
                    className={cn(
                      "flex min-w-0 items-center gap-3 rounded-lg border border-border bg-background px-3 py-2.5",
                      current && "border-primary/45 bg-accent/45",
                    )}
                  >
                    <div className="grid h-8 w-8 shrink-0 place-items-center rounded-full border border-border bg-panel font-mono text-ui-xs font-semibold">
                      {item.revision}
                    </div>
                    <div className="min-w-0 flex-1">
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="font-medium">v{item.revision}</span>
                        <Truncate className="text-ui-xs text-muted-foreground">
                          {sourceKey ? t(sourceKey) : item.source}
                        </Truncate>
                        {current && (
                          <Badge variant="outline" className="px-1.5 py-0 text-ui-2xs text-primary">
                            {t("wfRevisionCurrent")}
                          </Badge>
                        )}
                      </div>
                      <div className="mt-0.5 flex min-w-0 items-center gap-2 text-ui-2xs text-muted-foreground">
                        <Hint label={absoluteTime(item.created_at, locale)}>
                          <time>{relativeTime(item.created_at, locale)}</time>
                        </Hint>
                        <span aria-hidden>·</span>
                        <Truncate>
                          {item.created_by_name
                            ? t("wfRevisionAuthor").replace("{name}", item.created_by_name)
                            : t("wfRevisionAuthorUnknown")}
                        </Truncate>
                        {attested.length > 0 && (
                          <>
                            <span aria-hidden>·</span>
                            <Truncate>{t("wfRevisionAttestedCount").replace("{n}", String(attested.length))}</Truncate>
                          </>
                        )}
                        <span aria-hidden>·</span>
                        {/* 只摆前十位;悬停给完整的哈希。十个等宽字符不必再截。 */}
                        <Hint label={item.graph_hash}>
                          <span className="shrink-0 font-mono">{item.graph_hash.slice(0, 10)}</span>
                        </Hint>
                        {item.note && (
                          <>
                            <span aria-hidden>·</span>
                            <Truncate>{item.note}</Truncate>
                          </>
                        )}
                      </div>
                    </div>
                    {current && !iVouch && (
                      <AttestRevisionButton
                        attest={{ workflow_id: workflow.id, workflow_name: "", revision: item.revision }}
                      />
                    )}
                    {current && iVouch && item.created_by !== me && (
                      <Badge variant="secondary" className="shrink-0 px-1.5 py-0 text-ui-2xs">
                        {t("wfRevisionYouVouch")}
                      </Badge>
                    )}
                    <Button
                      size="sm"
                      variant="outline"
                      className="shrink-0"
                      disabled={current || sameContent || restore.isPending}
                      onClick={() => setPending(item)}
                    >
                      <RotateCcw size={13} />
                      {t("wfRevisionRestore")}
                    </Button>
                  </li>
                );
              })}
            </ol>
          </div>
        </DialogContent>
      </Dialog>

      <AlertDialog open={pending !== null} onOpenChange={(next) => !next && !restore.isPending && setPending(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("wfRevisionRestoreConfirmTitle")}</AlertDialogTitle>
            <AlertDialogDescription>
              {t("wfRevisionRestoreConfirmDesc").replace("{version}", String(pending?.revision ?? ""))}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={restore.isPending}>{t("cancel")}</AlertDialogCancel>
            <AlertDialogAction
              disabled={restore.isPending}
              onClick={(event) => {
                event.preventDefault();
                if (pending) restore.mutate(pending.revision);
              }}
            >
              {restore.isPending && <Loader2 size={13} className="animate-mosael-spin" />}
              {t("wfRevisionRestoreAsNew")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
