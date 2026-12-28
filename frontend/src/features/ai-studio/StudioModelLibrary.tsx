import React from "react";
import { FailureCard } from "@/components/failure/FailureCard";
import type { StudioEntry, StudioOverview, StudioTask } from "@/api/domains/studioModels";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Truncate } from "@/components/ui/truncate";
import { formatBytes } from "@/lib/bytes";
import { StudioModelRow } from "./StudioModelRow";

export function active(task: StudioTask): boolean {
  return task.state === "queued" || task.state === "running";
}

function TaskLine({ task, cancel }: { task: StudioTask; cancel: () => void }) {
  const t = useI18n();
  const stages: Record<string, string> = {
    engine_download: t("studioModelPackage"), download: t("studioModelDownload"), engine_start: t("studioModelLoading"),
    engine_environment: t("studioModelEnv"), engine_dependencies: t("studioModelDeps"), engine_probe: t("studioModelGenerationTest"),
    engine_unpack: t("studioModelUnpack"), engine_verify: t("studioModelVerify"),
    rate_limit: t("studioModelLimit").replace("{n}", String(task.done)),
  };
  const status = {
    running: stages[task.stage] ?? t("studioModelProgress"), queued: t("studioModelWaiting"),
    complete: t("studioModelComplete"), failed: t("studioModelFailed"), cancelled: t("studioModelAborted"),
  };
  return (
    <StudioModelRow name={task.name} info={
      <div className="grid min-w-0 gap-1">
        <span>{status[task.state]}{task.total > 0 && ` · ${formatBytes(task.done)} / ${formatBytes(task.total)}`}</span>
        {task.error && <FailureCard title={t("studioModelFailed")} summary={task.error} />}
        {active(task) && task.total > 0 && (
          <Progress aria-label={task.name} value={Math.min(100, task.done / task.total * 100)} />
        )}
      </div>
    }>
      {active(task) && (
        <Button size="sm" variant="ghost" disabled={task.cancelling} onClick={cancel}>
          {t(task.cancelling ? "studioModelCancelling" : "studioModelCancel")}
        </Button>
      )}
    </StudioModelRow>
  );
}

export function StudioModelLibrary({ overview, use, stop, remove, cancel, browse, busy, chat }: {
  overview: StudioOverview; busy: boolean; chat: boolean;
  use: (entry: StudioEntry) => void; remove: (entry: StudioEntry) => void;
  stop: (key: string) => void; cancel: (key: string) => void; browse: () => void;
}) {
  const t = useI18n();
  const { engines, library, tasks } = overview;
  const pending = tasks.filter(active);
  const errors = tasks.filter((task) => task.state === "failed" || task.state === "cancelled");
  return (
    <div className="grid gap-3">
      {pending.length > 0 && (
        <section className="min-w-0 rounded-lg bg-muted/40 p-3">
          <p className="text-ui-xs text-muted-foreground">{t("studioModelBackground")}</p>
          {pending.map((task) => <TaskLine key={task.key} task={task} cancel={() => cancel(task.key)} />)}
        </section>
      )}
      <div className="grid grid-cols-2 gap-2">
        {engines.map((engine) => (
          <div className="grid min-w-0 gap-1 rounded-lg border p-3" key={engine.engine}>
            <span className="font-medium">{engine.engine} · {engine.version}</span>
            <span className="text-ui-xs text-muted-foreground">{engine.reason || t(engine.running ? "studioModelRunning"
              : engine.installed ? "studioModelInstalled" : "studioModelFirst")}</span>
          </div>
        ))}
      </div>
      {!library.length && !pending.length && (
        <Button variant="outline" size="sm" className="justify-self-start" onClick={browse}>{t("studioModelBrowse")}</Button>
      )}
      <fieldset disabled={busy} className="min-w-0">
        {library.filter((entry) => !pending.some((task) => task.key === entry.key)).map((entry) => (
          <StudioModelRow key={entry.key} name={entry.name} info={
            <>
              <Truncate className="block">{entry.managed ? `${entry.repo} @ ${entry.revision?.slice(0, 12)}` : entry.file}</Truncate>
              <span>{[entry.engine, t(entry.running ? "studioModelRunning" : entry.ready ? "studioModelIdle" : "studioModelIncomplete"),
                entry.managed ? formatBytes(entry.stored) : t("studioModelReference")].join(" · ")}</span>
            </>
          }>
            <div className="flex flex-wrap items-center justify-end gap-1">
              {entry.running && <Button size="sm" variant="ghost" onClick={() => stop(entry.key)}>{t("studioModelStop")}</Button>}
              <Button variant="ghost" size="sm" onClick={() => remove(entry)}>
                {t(entry.managed ? "studioModelDelete" : "studioModelDetach")}
              </Button>
              <Button size="sm" variant="outline" onClick={() => use(entry)}>
                {t(!entry.ready ? "studioModelResume" : entry.running ? (chat ? "studioModelChoose" : "studioModelUse")
                  : (chat ? "studioModelLaunch" : "studioModelStart"))}
              </Button>
            </div>
          </StudioModelRow>
        ))}
        {errors.slice(0, 4).map((task) => <TaskLine key={task.key} task={task} cancel={() => cancel(task.key)} />)}
      </fieldset>
    </div>
  );
}
