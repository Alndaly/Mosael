import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getRemoteAccess, revokeRemoteDevice, updateRemoteAccess, type RemoteAccessState } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { remoteAccessKeys } from "@/api/queryKeys";
import { useI18n, usePreferences } from "@/app/preferences";
import { FailureCard } from "@/components/failure/FailureCard";
import { SettingsRow } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { relativeTime } from "@/lib/time";

/**
 * 「允许我的其他设备连接」(ADR 0115):挂在 MosaelCloud 账号卡片里 —— 手机正是靠同一个 Cloud 账号找到这台电脑的。
 *
 * 一行开关、一行「同账号自动允许」、已允许的设备各一行(带「撤销」)。新设备连进来时的「允许吗」不在这里问,
 * 在应用级的 `RemoteApprovalHost` —— 那一刻人可能在任何页面。
 */
export function RemoteAccessSection() {
  const t = useI18n();
  const { locale } = usePreferences();
  const qc = useQueryClient();
  const state = useQuery({ queryKey: remoteAccessKeys.state(), queryFn: getRemoteAccess });
  const save = (next: RemoteAccessState) => qc.setQueryData(remoteAccessKeys.state(), next);
  const update = useMutation({ mutationFn: updateRemoteAccess, onSuccess: save });
  const revoke = useMutation({
    mutationFn: revokeRemoteDevice,
    onSuccess: () => void qc.invalidateQueries({ queryKey: remoteAccessKeys.state() }),
  });
  const data = state.data;

  return (
    <>
      <SettingsRow label={t("remoteAccessTitle")} description={data?.enabled ? connectionLine(t, data) : t("remoteAccessDesc")}>
        <Switch
          aria-label={t("remoteAccessTitle")}
          checked={Boolean(data?.enabled)}
          disabled={!data || update.isPending}
          onCheckedChange={(enabled) => update.mutate({ enabled })}
        />
      </SettingsRow>
      {update.error && (
        <FailureCard size="inline" status="failed" title={t("remoteAccessTitle")} summary={errorText(update.error)} copyText={errorText(update.error)} />
      )}
      {data?.enabled && (
        <SettingsRow label={t("remoteAccessAutoApprove")} description={t("remoteAccessAutoApproveDesc")}>
          <Switch
            aria-label={t("remoteAccessAutoApprove")}
            checked={data.auto_approve}
            disabled={update.isPending}
            onCheckedChange={(autoApprove) => update.mutate({ auto_approve: autoApprove })}
          />
        </SettingsRow>
      )}
      {data?.devices.map((device) => (
        <SettingsRow
          key={device.id}
          label={device.name}
          description={
            device.last_seen_at
              ? t("remoteAccessLastSeen").replace("{time}", relativeTime(device.last_seen_at, locale))
              : t("remoteAccessNeverConnected")
          }
        >
          <Button
            variant="outline"
            size="sm"
            loading={revoke.isPending && revoke.variables === device.id}
            onClick={() => revoke.mutate(device.id)}
          >
            {t("remoteAccessRevoke")}
          </Button>
        </SettingsRow>
      ))}
    </>
  );
}

function connectionLine(t: ReturnType<typeof useI18n>, state: RemoteAccessState): string {
  switch (state.connection) {
    case "online":
      return t("remoteAccessOnline").replace("{name}", state.host_name);
    case "signed_out":
      return t("remoteAccessSignedOut");
    default:
      return t("remoteAccessConnecting");
  }
}
