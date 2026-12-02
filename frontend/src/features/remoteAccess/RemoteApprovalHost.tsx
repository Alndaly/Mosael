import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { decideRemoteApproval, getRemoteAccess } from "@/api/client";
import { remoteAccessKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";

/** 开着远程访问时多久看一次有没有新设备在等:手机那头正等着,两秒以内弹出来。 */
const POLL_MS = 2000;

/**
 * 「新设备想连接这台电脑」(ADR 0115 §3):同账号的手机第一次连进来,在桌面上问一句。挂在应用级 ——
 * 那一刻人可能在任何页面;手机那头等两分钟,过了就当没允许。
 *
 * 配对码是这一问的要点:手机上同时显示同一串六位数,**两边一致再允许** —— 对不上说明公钥在路上被换过。
 */
export function RemoteApprovalHost() {
  const t = useI18n();
  const qc = useQueryClient();
  const state = useQuery({
    queryKey: remoteAccessKeys.state(),
    queryFn: getRemoteAccess,
    refetchInterval: (query) => (query.state.data?.enabled ? POLL_MS : false),
    retry: false,
  });
  const decide = useMutation({
    mutationFn: ({ id, allow }: { id: string; allow: boolean }) => decideRemoteApproval(id, allow),
    onSettled: () => void qc.invalidateQueries({ queryKey: remoteAccessKeys.state() }),
  });
  const request = state.data?.pending[0];
  const answer = (allow: boolean) => request && decide.mutate({ id: request.id, allow });

  return (
    <AlertDialog open={Boolean(request)} onOpenChange={(open) => !open && answer(false)}>
      <AlertDialogContent data-remote-approval="">
        <AlertDialogHeader>
          <AlertDialogTitle>{t("remoteApprovalTitle").replace("{name}", request?.device_name ?? "")}</AlertDialogTitle>
          <AlertDialogDescription>{t("remoteApprovalDesc")}</AlertDialogDescription>
        </AlertDialogHeader>
        <p className="m-0 text-center font-mono text-ui-title font-semibold tracking-[0.12em]" aria-label={t("remoteApprovalCode")}>
          {request?.code}
        </p>
        <AlertDialogFooter>
          <Button variant="outline" onClick={() => answer(false)} loading={decide.isPending && !decide.variables?.allow}>
            {t("remoteApprovalDeny")}
          </Button>
          <Button onClick={() => answer(true)} loading={decide.isPending && decide.variables?.allow}>
            {t("remoteApprovalAllow")}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
