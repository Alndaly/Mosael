import React from "react";
import QRCode from "qrcode";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import {
  getRemoteAccess,
  offerRemotePairing,
  revokeRemoteDevice,
  updateRemoteAccess,
  type RemoteAccessState,
  type RemotePairing,
} from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { remoteAccessKeys } from "@/api/queryKeys";
import { useI18n, usePreferences } from "@/app/preferences";
import { ModalShell } from "@/components/app/modals";
import { FailureCard } from "@/components/failure/FailureCard";
import { SettingsGroup, SettingsRow } from "@/components/settings/settings-layout";
import { Button } from "@/components/ui/button";
import { FallbackImage } from "@/components/ui/fallback-image";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { parseServerTime, relativeTime } from "@/lib/time";

/** 二维码开着时多久看一次设备列表:扫码的手机一加进来就关掉二维码、报一声。 */
const PAIRING_POLL_MS = 2000;

/**
 * 「连接手机」这一页(ADR 0115):开关、扫码添加、已连接的设备。页头在声明层(`settingsSections`)。
 *
 * - **不挂在 Cloud 账号下面**:没有 Cloud 也能在局域网里扫码连;登录着 Cloud 时同账号的手机在外面也能连,
 *   开关那一行的说明随之写清楚此刻是哪一种;
 * - 新设备经中转第一次连进来时的「允许吗」不在这里问,在应用级的 `RemoteApprovalHost` —— 那一刻人可能在任何页面。
 */
export function RemoteAccessSection() {
  const t = useI18n();
  const { locale } = usePreferences();
  const qc = useQueryClient();
  const [pairingOpen, setPairingOpen] = React.useState(false);
  const state = useQuery({
    queryKey: remoteAccessKeys.state(),
    queryFn: getRemoteAccess,
    refetchInterval: pairingOpen ? PAIRING_POLL_MS : false,
  });
  const save = (next: RemoteAccessState) => qc.setQueryData(remoteAccessKeys.state(), next);
  const update = useMutation({ mutationFn: updateRemoteAccess, onSuccess: save });
  const revoke = useMutation({
    mutationFn: revokeRemoteDevice,
    onSuccess: () => void qc.invalidateQueries({ queryKey: remoteAccessKeys.state() }),
  });
  const data = state.data;
  const viaCloud = Boolean(data && data.connection !== "off");

  return (
    <>
      <SettingsGroup title={t("remoteAccessHostGroup")}>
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
          <SettingsRow label={t("remoteAccessPair")} description={t("remoteAccessPairDesc")}>
            <Button variant="outline" size="sm" onClick={() => setPairingOpen(true)}>
              {t("remoteAccessPairButton")}
            </Button>
          </SettingsRow>
        )}
        {data?.enabled && viaCloud && (
          <SettingsRow label={t("remoteAccessAutoApprove")} description={t("remoteAccessAutoApproveDesc")}>
            <Switch
              aria-label={t("remoteAccessAutoApprove")}
              checked={data.auto_approve}
              disabled={update.isPending}
              onCheckedChange={(autoApprove) => update.mutate({ auto_approve: autoApprove })}
            />
          </SettingsRow>
        )}
      </SettingsGroup>
      <SettingsGroup title={t("remoteAccessDevices")} description={data?.devices.length ? undefined : t(data?.enabled ? "remoteAccessNoDevicesOpen" : "remoteAccessNoDevices")}>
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
      </SettingsGroup>
      {data && (
        <PairingDialog
          open={pairingOpen}
          onOpenChange={setPairingOpen}
          endpoints={data.lan_endpoints}
          deviceIds={data.devices.map((device) => device.id)}
          deviceName={(id) => data.devices.find((device) => device.id === id)?.name ?? ""}
        />
      )}
    </>
  );
}

/**
 * 扫码添加的二维码。打开时出一张(五分钟、用一次),过期了给「换一张」;开着的时候设备列表多出一台,就是刚扫的那部手机:
 * 关掉二维码、报一声。
 */
function PairingDialog({
  open,
  onOpenChange,
  endpoints,
  deviceIds,
  deviceName,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  endpoints: string[];
  deviceIds: string[];
  deviceName: (id: string) => string;
}) {
  const t = useI18n();
  const [pairing, setPairing] = React.useState<RemotePairing | null>(null);
  const [qr, setQr] = React.useState("");
  const [expired, setExpired] = React.useState(false);
  const known = React.useRef<Set<string> | null>(null);
  const offer = useMutation({
    mutationFn: offerRemotePairing,
    onSuccess: async (next) => {
      setPairing(next);
      setExpired(false);
      setQr(await QRCode.toDataURL(next.link, { width: 200, margin: 1 }));
    },
  });
  const { mutate: requestOffer, reset: resetOffer } = offer;

  React.useEffect(() => {
    if (!open) {
      setPairing(null);
      setQr("");
      known.current = null;
      resetOffer();
      return;
    }
    requestOffer();
  }, [open, requestOffer, resetOffer]);

  React.useEffect(() => {
    if (!open) return;
    if (known.current === null) {
      known.current = new Set(deviceIds);
      return;
    }
    const added = deviceIds.find((id) => !known.current?.has(id));
    if (added) {
      toast.success(t("remoteAccessPairAdded").replace("{name}", deviceName(added)));
      onOpenChange(false);
    }
  }, [open, deviceIds, deviceName, onOpenChange, t]);

  React.useEffect(() => {
    if (!pairing) return;
    const remaining = parseServerTime(pairing.expires_at).getTime() - Date.now();
    const timer = window.setTimeout(() => setExpired(true), Math.max(0, remaining));
    return () => window.clearTimeout(timer);
  }, [pairing]);

  return (
    <ModalShell open={open} onOpenChange={onOpenChange} title={t("remoteAccessPair")}>
      <div className="grid justify-items-center gap-3 text-center">
        {offer.error ? (
          <FailureCard size="inline" status="failed" title={t("remoteAccessPair")} summary={errorText(offer.error)} copyText={errorText(offer.error)} />
        ) : expired ? (
          <div className="grid size-[200px] place-content-center gap-2 rounded-md bg-muted">
            <span className="text-ui-sm text-muted-foreground">{t("remoteAccessPairExpired")}</span>
            <Button size="sm" variant="outline" loading={offer.isPending} onClick={() => requestOffer()}>
              {t("remoteAccessPairRenew")}
            </Button>
          </div>
        ) : qr ? (
          <FallbackImage src={qr} alt="" className="size-[200px] rounded-md" />
        ) : (
          <Skeleton className="size-[200px] rounded-md" />
        )}
        <p className="m-0 max-w-[320px] text-ui-sm leading-[1.5] text-muted-foreground">{t("remoteAccessPairHint")}</p>
        {pairing && !expired && (
          //: 手机没有相机可用(模拟器、没给相机权限)时,手机上的扫码页让人「复制链接再粘贴」—— 这颗就是那个链接的来源。
          <Button
            variant="ghost"
            size="sm"
            onClick={() =>
              void navigator.clipboard
                .writeText(pairing.link)
                .then(() => toast.success(t("remoteAccessPairCopied")))
                .catch(() => undefined)
            }
          >
            {t("remoteAccessPairCopy")}
          </Button>
        )}
        {endpoints.length > 0 && (
          <p className="m-0 text-ui-xs text-muted-foreground">
            {t("remoteAccessPairAddresses").replace("{addresses}", endpoints.join(" · "))}
          </p>
        )}
      </div>
    </ModalShell>
  );
}

function connectionLine(t: ReturnType<typeof useI18n>, state: RemoteAccessState): string {
  switch (state.connection) {
    case "online":
      return t("remoteAccessOnline").replace("{name}", state.host_name);
    case "signed_out":
      return t("remoteAccessSignedOut");
    case "off":
      return t("remoteAccessLanOnly");
    default:
      return t("remoteAccessConnecting");
  }
}
