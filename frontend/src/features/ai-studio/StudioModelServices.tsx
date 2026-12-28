import React from "react";
import { FailureCard } from "@/components/failure/FailureCard";
import { useMutation, useQuery } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { studioModels, type StudioService } from "@/api/domains/studioModels";
import { studioKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { ConfirmDialog } from "@/components/app/modals";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { formatBytes } from "@/lib/bytes";
import { StudioModelRow } from "./StudioModelRow";

export type ServiceModel = StudioService["models"][number];

function LocalProbe({ vendor, model }: { vendor: StudioService["vendor"]; model: string }) {
  const t = useI18n();
  const [confirm, setConfirm] = React.useState(false);
  const test = useMutation({ mutationFn: () => studioModels.probe({ vendor, model }) });
  return (
    <div className="grid justify-items-end gap-1">
      <Button variant="ghost" size="sm" loading={test.isPending} onClick={() => setConfirm(true)}>
        {t("studioModelProbe")}
      </Button>
      {test.data && (
        <div className="grid gap-1 text-right text-ui-xs text-muted-foreground">
          {t("studioModelLatency").replace("{first}", String(test.data.first_ms)).replace("{total}", String(test.data.elapsed_ms))}
          {test.data.tokens_per_second != null && (
            <span>{t("studioModelThroughput").replace("{speed}", test.data.tokens_per_second.toFixed(1))}</span>
          )}
        </div>
      )}
      {test.error && <FailureCard size="inline" title={t("studioModelFailed")} summary={test.error.message} />}
      {confirm && <ConfirmDialog open title={model} body={t("studioModelProbeHint")} pending={false}
        confirmLabel={t("studioModelProbe")} onCancel={() => setConfirm(false)}
        onConfirm={() => { setConfirm(false); test.mutate(); }} />}
    </div>
  );
}

export function StudioModelServices({ busy, connect, pull, browse, chat }: {
  busy: boolean;
  connect: (vendor: StudioService["vendor"], row: ServiceModel) => void;
  pull: (tag: string) => void;
  browse: () => void;
  chat: boolean;
}) {
  const t = useI18n();
  const [tag, setTag] = React.useState("");
  const services = useQuery({ queryKey: studioKeys.services(), queryFn: studioModels.discover, retry: false });
  const statuses: Record<string, string> = {
    offline: t("studioModelOffline"), auth: t("studioModelAuth"), blocked: t("studioModelBlocked"),
    unsupported: t("studioModelUnsupported"), ready: t("studioModelEmpty"),
  };
  const locations = { local: t("studioModelDevice"), remote: t("studioModelRemote"), unknown: t("studioModelUnknown") };
  return (
    <div className="grid gap-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-muted-foreground">{chat ? t("studioModelLocation") : t("studioModelModels")}</p>
        <Button size="xs" variant="ghost" loading={services.isFetching} onClick={() => void services.refetch()}>
          <RefreshCw />{t("studioModelRefresh")}
        </Button>
      </div>
      {services.error && <FailureCard title={t("studioModelFailedList")} summary={services.error.message} />}
      {services.data && !services.data.some((service) => service.models.length) && (
        <div className="flex items-center justify-between gap-3 rounded-lg bg-muted/40 p-3">
          {t("studioModelNone")}
          <Button size="sm" onClick={browse}>{t("studioModelBrowse")}</Button>
        </div>
      )}
      {services.data?.map((service) => (
        <fieldset disabled={busy} key={service.vendor} className="min-w-0 rounded-lg border px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="font-semibold">{service.label}</h3>
            <span className="text-ui-xs text-muted-foreground">{service.url}</span>
            {!service.models.length && <span className="ml-auto text-ui-xs text-muted-foreground">{statuses[service.status]}</span>}
          </div>
          {service.vendor === "ollama" && service.status === "ready" && (
            <div className="mt-3 flex items-center gap-2">
              <Input size="sm" aria-label={t("studioModelTag")} placeholder={t("studioModelTag")} value={tag}
                onChange={(event) => setTag(event.target.value)} />
              <Button size="sm" variant="outline" disabled={!tag.trim()} onClick={() => pull(tag.trim())}>
                {t("studioModelPull")}
              </Button>
            </div>
          )}
          {service.models.map((model) => (
            <StudioModelRow key={model.id} name={model.id} info={
              [locations[model.location], model.format, model.quant, model.size ? formatBytes(model.size) : ""].filter(Boolean).join(" · ")
            }>
              {model.location === "local" && <LocalProbe vendor={service.vendor} model={model.id} />}
              <Button size="sm" variant="outline" onClick={() => connect(service.vendor, model)}>
                {t(chat ? "studioModelChoose" : "studioModelUse")}
              </Button>
            </StudioModelRow>
          ))}
        </fieldset>
      ))}
    </div>
  );
}
