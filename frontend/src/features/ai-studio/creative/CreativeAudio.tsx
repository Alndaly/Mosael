import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Download, Loader2, Square } from "lucide-react";

import { installDenoiseEngine, listDenoiseEngines } from "@/api/domains/assets";
import {
  cancelAsrModel, cancelTtsModel, downloadAsrModel, downloadTtsModel,
  installSeparationEngine, listAsrModels, listSeparationEngines, listTtsModels, setDefaultAsrModel,
  type AsrModel, type TtsEngine,
} from "@/api/domains/speech";
import { cancelAudioInstall } from "@/api/domains/studioCreative";
import { capabilityKeys, engineKeys, ttsKeys } from "@/api/queryKeys";
import { useIsDeploymentAdmin } from "@/app/auth";
import { useI18n } from "@/app/preferences";
import { ConfirmDialog } from "@/components/app/modals";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { formatBytes, formatSpeed } from "@/lib/bytes";
import { pollWhileUnsettled } from "@/lib/pollWhileUnsettled";
import type { VoicedOption } from "../voicedCreation";
import { CreativeError, CreativeRow, PersonalDefault } from "./CreativeRow";

const audioKeys = {
  speech: ttsKeys.models(),
  transcription: engineKeys.transcription(),
  denoise: engineKeys.denoise(),
  separation: engineKeys.separation(),
} as const;

type Category = keyof typeof audioKeys;
type OnSelect = (value: string, cloneEngine?: string) => void;

function AudioRow({ category, label, detail, status, size, message, ready, checking, blocked, transfer, install, cancel, children }: {
  category: Category;
  label: string;
  detail: string;
  status: string;
  size?: string;
  message: string;
  ready: boolean;
  checking?: boolean;
  blocked?: boolean;
  transfer?: TtsEngine | AsrModel;
  install?: () => Promise<unknown>;
  cancel: () => Promise<unknown>;
  children?: React.ReactNode;
}) {
  const t = useI18n();
  const admin = useIsDeploymentAdmin();
  const qc = useQueryClient();
  const running = status === "downloading" || status === "installing";
  const change = useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onSettled: () => qc.invalidateQueries({ queryKey: audioKeys[category] }),
  });
  // Re-opening the center during a transfer must refresh the draft's candidates, too.
  const wasReady = React.useRef(ready);
  React.useEffect(() => {
    if (ready && !wasReady.current) {
      void qc.invalidateQueries({ queryKey: capabilityKeys.choices() });
      if (category === "speech") {
        void qc.invalidateQueries({ queryKey: ttsKeys.engines() });
        void qc.invalidateQueries({ queryKey: ttsKeys.config() });
      }
    }
    wasReady.current = ready;
  }, [ready, category, qc]);
  const missingRuntime = status === "installed" && !ready && !checking;
  return (
    <CreativeRow
      title={label}
      detail={[size, detail].filter(Boolean).join(" · ")}
      actions={
        running ? admin && (
          <Button size="sm" variant="outline" loading={change.isPending} onClick={() => change.mutate(cancel)}>
            <Square size={13} />{t("creativeStop")}
          </Button>
        ) : ready ? (
          <>
            <span className="inline-flex items-center gap-1 text-ui-xs text-muted-foreground">
              <Check size={14} />{t("creativeReady")}
            </span>
            {children}
          </>
        ) : checking ? (
          <span className="text-ui-xs text-muted-foreground">{t("creativeChecking")}</span>
        ) : admin && install ? (
          <Button size="sm" variant="outline" loading={change.isPending} disabled={blocked} onClick={() => change.mutate(install)}>
            <Download size={14} />{missingRuntime ? t("creativeRepair") : t("creativeInstall")}
          </Button>
        ) : null
      }
    >
      {running && (
        <div role="status" className="grid gap-1 text-ui-xs text-muted-foreground">
          <div className="flex items-center gap-2">
            <Loader2 size={14} className="animate-mosael-spin" />
            {message || t("creativeWorking")}
            {transfer && transfer.downloaded_bytes > 0 && (
              <span className="tabular-nums">
                {formatBytes(transfer.downloaded_bytes)}
                {transfer.total_bytes > 0 && " / " + formatBytes(transfer.total_bytes)}
                {transfer.speed_bps > 0 && " · " + formatSpeed(transfer.speed_bps)}
              </span>
            )}
          </div>
          {transfer && transfer.total_bytes > 0 && <Progress value={Math.min(100, transfer.downloaded_bytes * 100 / transfer.total_bytes)} />}
        </div>
      )}
      {missingRuntime && <p className="text-ui-xs text-muted-foreground">{t("creativeMissingRuntime")}</p>}
      {!running && !ready && message && <p className="text-ui-xs text-muted-foreground">{message}</p>}
      <CreativeError error={change.error} />
    </CreativeRow>
  );
}

function sizeOf(model: TtsEngine | AsrModel) {
  if (!model.expected_bytes) return "";
  return (model.total_is_estimate ? "≈ " : "") + formatBytes(model.expected_bytes);
}

export function CreativeSpeech({ voicedOptions, onSelect }: {
  voicedOptions: readonly VoicedOption[];
  onSelect?: OnSelect;
}) {
  const t = useI18n();
  const rows = useQuery({
    queryKey: audioKeys.speech,
    queryFn: listTtsModels,
    refetchInterval: (query) => pollWhileUnsettled(query.state.data),
  });
  return (
    <>
      <p className="text-ui-xs text-muted-foreground">{t("creativeSpeechHint")}</p>
      <CreativeError error={rows.error} />
      {rows.isPending && <p role="status">{t("creativeChecking")}</p>}
      {rows.data?.map((model) => {
        const engine = model.clones_voices ? "builtin:clone" : "builtin:qwentts";
        const option = voicedOptions.find((item) => item.kind === "speech" && item.engine.id === engine);
        return (
          <AudioRow
            key={model.id}
            category="speech"
            {...model}
            size={sizeOf(model)}
            transfer={model}
            ready={model.status === "installed" && model.runtime_ready}
            checking={model.status === "installed" && !model.runtime_checked}
            install={() => downloadTtsModel(model.id)}
            cancel={() => cancelTtsModel(model.id)}
          >
            {option && onSelect && (
              <Button size="sm" onClick={() => onSelect(option.value, model.clones_voices ? model.id : undefined)}>
                {t("creativeUse")}
              </Button>
            )}
          </AudioRow>
        );
      })}
    </>
  );
}

function TranscriptionModels() {
  const t = useI18n();
  const admin = useIsDeploymentAdmin();
  const qc = useQueryClient();
  const [selected, setSelected] = React.useState<AsrModel | null>(null);
  const models = useQuery({
    queryKey: audioKeys.transcription,
    queryFn: listAsrModels,
    refetchInterval: (query) => pollWhileUnsettled(query.state.data),
  });
  const choose = useMutation({
    mutationFn: (id: string) => setDefaultAsrModel(id),
    onSuccess: () => {
      setSelected(null);
      void qc.invalidateQueries({ queryKey: audioKeys.transcription });
      void qc.invalidateQueries({ queryKey: capabilityKeys.choices() });
    },
  });
  return (
    <>
      <CreativeError error={models.error} />
      {models.isPending && <p role="status">{t("creativeChecking")}</p>}
      {models.data?.map((model) => (
        <AudioRow
          key={model.id}
          category="transcription"
          {...model}
          size={sizeOf(model)}
          transfer={model}
          ready={model.status === "installed" && model.runtime_ready}
          checking={model.status === "installed" && !model.runtime_checked}
          blocked={models.data.some((other) => other.engine === model.engine && other.status === "downloading")}
          install={() => downloadAsrModel(model.id)}
          cancel={() => cancelAsrModel(model.id)}
        >
          {model.is_default ? (
            <span className="text-ui-xs text-muted-foreground">{t("creativeDefault")}</span>
          ) : admin && (
            <Button size="sm" variant="outline" onClick={() => setSelected(model)}>{t("creativeSetDefault")}</Button>
          )}
        </AudioRow>
      ))}
      <ConfirmDialog
        open={!!selected}
        title={t("creativeSetDefault")}
        body={t("creativeDefaultBody").replace("{name}", selected?.label ?? "")}
        pending={choose.isPending}
        confirmLabel={t("creativeSetDefault")}
        onCancel={() => { setSelected(null); choose.reset(); }}
        onConfirm={() => selected && choose.mutate(selected.id)}
      >
        <CreativeError error={choose.error} />
      </ConfirmDialog>
    </>
  );
}

export function CreativeAudio() {
  const t = useI18n();
  const denoise = useQuery({
    queryKey: audioKeys.denoise,
    queryFn: listDenoiseEngines,
    refetchInterval: (query) => pollWhileUnsettled(query.state.data),
  });
  const separation = useQuery({
    queryKey: audioKeys.separation,
    queryFn: listSeparationEngines,
    refetchInterval: (query) => pollWhileUnsettled(query.state.data),
  });
  return (
    <>
      <h3 className="text-ui-sm font-semibold">{t("creativeCleanup")}</h3>
      <CreativeError error={denoise.error ?? separation.error} />
      {denoise.data?.map((item) => (
        <AudioRow
          key={item.engine}
          category="denoise"
          {...item}
          detail={[item.description, !item.ready && item.setup_hint].filter(Boolean).join(" ")}
          size={item.size_bytes ? formatBytes(item.size_bytes) : ""}
          install={item.installable ? () => installDenoiseEngine(item.engine) : undefined}
          cancel={() => cancelAudioInstall("denoise", item.engine)}
        >
          <PersonalDefault capability="audio_denoise" provider={item.engine} />
        </AudioRow>
      ))}
      {separation.data?.map((item) => (
        <AudioRow
          key={item.engine}
          category="separation"
          {...item}
          ready={item.runtime_ready}
          checking={!item.runtime_checked}
          install={() => installSeparationEngine(item.engine)}
          cancel={() => cancelAudioInstall("separation", item.engine)}
        >
          <PersonalDefault capability="audio_separation" provider={`builtin:${item.engine}`} />
        </AudioRow>
      ))}
      <h3 className="mt-4 text-ui-sm font-semibold">{t("creativeASR")}</h3>
      <TranscriptionModels />
    </>
  );
}
