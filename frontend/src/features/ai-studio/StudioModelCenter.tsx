import React from "react";
import { FailureCard } from "@/components/failure/FailureCard";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { HardDrive } from "lucide-react";

import { studioModels, type StudioChoice, type StudioEntry, type StudioPlan, type StudioService, type StudioSource, type StudioTask } from "@/api/domains/studioModels";
import { providerKeys, studioKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { ConfirmDialog, ModalShell } from "@/components/app/modals";
import { Segmented } from "@/components/ui/segmented";
import { formatBytes } from "@/lib/bytes";
import { StudioCreativeModels } from "./StudioCreativeModels";
import { active, StudioModelLibrary } from "./StudioModelLibrary";
import { StudioModelImport, StudioModelMarket } from "./StudioModelMarket";
import { StudioModelServices, type ServiceModel } from "./StudioModelServices";

type Page = "local" | "market" | "import" | "library" | "creative";
type Prompt = { title: string; body: string; label: string; action: () => Promise<void> };

export type StudioCenterProps = React.ComponentProps<typeof StudioCreativeModels> & {
  onChat?: (choice: StudioChoice) => Promise<void>;
  close: () => void;
};

function sourceOf({ source, repo, file, revision }: StudioSource): StudioSource {
  return { source, repo, file, revision };
}

export default function StudioModelCenter({ close, onChat, onSelect, ...creative }: StudioCenterProps) {
  const t = useI18n();
  const qc = useQueryClient();
  const [page, setPage] = React.useState<Page>(onChat ? "local" : "creative");
  const [visualRepo, setVisualRepo] = React.useState("");
  const [prompt, setPrompt] = React.useState<Prompt | null>(null);
  const [plan, setPlan] = React.useState<(StudioPlan & { license?: string }) | null>(null);
  const [following, setFollowing] = React.useState("");
  const overview = useQuery({
    queryKey: studioKeys.overview(),
    queryFn: studioModels.overview,
    retry: false,
    refetchInterval: (query) => query.state.data?.tasks.some(active) || following ? 850 : false,
  });
  const data = overview.data;
  const { mutate: run, error, isPending: busy, reset } = useMutation({
    mutationFn: (operation: () => Promise<void>) => operation(),
  });
  const refreshProviders = async () => {
    await Promise.all([providerKeys.profiles(), providerKeys.models(), providerKeys.capabilityModels()].map(
      (queryKey) => qc.invalidateQueries({ queryKey }),
    ));
  };
  const apply = async (choice: StudioChoice) => {
    await refreshProviders();
    if (onChat) {
      await onChat(choice);
      close();
    } else {
      setPage("local");
    }
  };
  const connect = (vendor: StudioService["vendor"], model: ServiceModel) => {
    const external = model.location !== "local";
    const action = async () => apply(await studioModels.connect({ vendor, model: model.id, allow_remote: external }));
    if (!external) return run(action);
    setPrompt({
      title: t("studioModelConfirm"),
      body: model.id + " · " + t(model.location === "remote" ? "studioModelRemoteWarning" : "studioModelUnknownWarning"),
      label: t("studioModelProceed"), action,
    });
  };
  const review = (source: StudioSource, license?: string) => run(async () => {
    setPlan({ ...await studioModels.plan(sourceOf(source)), license });
  });
  const follow = async (task: StudioTask) => {
    setPlan(null);
    setPage("library");
    // Wait for a fresh snapshot so a previous run with this key cannot select itself.
    const result = await overview.refetch({ cancelRefetch: true });
    if (result.data && !result.error) setFollowing(task.key);
  };
  const completed = data?.tasks.find((task) => task.key === following && !active(task));
  React.useEffect(() => {
    if (!completed || busy) return;
    setFollowing("");
    if (completed.state !== "complete") return;
    if (completed.key.startsWith("ollama-")) {
      run(async () => {
        const services = await qc.fetchQuery({ queryKey: studioKeys.services(), queryFn: studioModels.discover, staleTime: 0 });
        const model = services.find((s) => s.vendor === "ollama")?.models.find((m) => m.id === completed.result?.model);
        setPage("local");
        if (model?.location === "local" && onChat) await apply(await studioModels.connect({ vendor: "ollama", model: model.id, allow_remote: false }));
      });
    } else if (onChat) {
      run(async () => apply(await studioModels.select(completed.key)));
    }
  }, [completed, busy]);
  const useEntry = (entry: StudioEntry) => {
    if (entry.running) return run(async () => apply(await studioModels.select(entry.key)));
    if (!entry.ready) return review(entry);
    const action = async () => follow(await studioModels.start(entry.key));
    if (!data?.engines.some((e) => e.engine === entry.engine && e.running)) return run(action);
    setPrompt({ title: entry.name, body: t("studioModelReplace"), label: t("studioModelStart"), action });
  };
  const remove = (entry: StudioEntry) => {
    const label = t(entry.managed ? "studioModelDelete" : "studioModelDetach");
    setPrompt({
      title: entry.name, body: t(entry.managed ? "studioModelDeleteHint" : "studioModelDetachHint"), label,
      action: async () => {
        await studioModels.remove(entry.key);
        await Promise.all([overview.refetch(), refreshProviders()]);
      },
    });
  };
  const change = (next: Page, repo = "") => {
    setPage(next);
    setVisualRepo(repo);
    setFollowing("");
    reset();
  };
  const diskLow = plan && plan.additional + plan.reserve > plan.free;
  const machine = data?.machine;
  const failure = error || (page === "creative" ? null : overview.error);
  const chat = !!onChat;
  const browse = () => change("market");
  return (
    <>
      {/* 顶栏位置由最大高度确定，切换分区或收到搜索结果时只向下伸展。 */}
      <ModalShell open title={t("studioModelTitle")} onOpenChange={(open) => { if (!open) close(); }}
        className="modal-readable [--center-limit:min(84dvh,660px)] top-[calc((100dvh-var(--center-limit))/2)] max-h-[var(--center-limit)] translate-y-0 w-[min(94vw,760px)] max-w-none sm:max-w-none"
        headerClassName="px-5 pt-4 pb-2" bodyClassName="flex-auto px-5 pb-4 text-ui-sm"
        header={
          <div className="grid min-w-0 gap-2">
            {machine && (
              <div className="flex items-center gap-2 text-ui-xs text-muted-foreground">
                <HardDrive size={14} />
                {machine.os === "Darwin" ? "macOS" : machine.os} · {machine.arch} · {t("studioModelHardware")
                  .replace("{ram}", machine.memory ? `${Math.round(machine.memory / 2 ** 30)} GiB` : "—")
                  .replace("{disk}", formatBytes(machine.free)).replace("{cores}", String(machine.cores))}
              </div>
            )}
            {/* 五项在窄窗口排成 3 + 2，保留原有的键盘顺序。 */}
            <Segmented<Page> aria-label={t("studioModelTitle")} value={page} onValueChange={change} size="sm"
              className="grid min-w-0 grid-cols-6 min-[32rem]:flex [&>button]:col-span-2 [&>button]:flex-1 [&>button:nth-child(n+4)]:col-span-3"
              options={[
                { value: "local", label: t("studioModelLocal") }, { value: "market", label: t("studioModelMarket") },
                { value: "import", label: t("studioModelImport") }, { value: "library", label: t("studioModelLibrary") },
                { value: "creative", label: t("studioModelCreative") },
              ]} />
          </div>
        }
        footerLayout="plain"
        footer={failure || busy ? (
          <div className="break-words px-5 py-3 text-ui-xs">
            {failure ? <FailureCard title={t("studioModelFailedList")} summary={failure.message} /> : t("studioModelBusy")}
          </div>
        ) : null}>
        {page === "local" && <StudioModelServices chat={chat} busy={busy} connect={connect}
          pull={(tag) => run(async () => follow(await studioModels.pull(tag)))} browse={browse} />}
        {page === "market" && data && <StudioModelMarket overview={data} review={review} busy={busy}
          onCreative={(repo) => change("creative", repo)} />}
        {page === "import" && <StudioModelImport review={review} busy={busy} />}
        {page === "library" && data && (
          <StudioModelLibrary overview={data} busy={busy} chat={chat} use={useEntry} remove={remove} browse={browse}
            stop={(key) => run(async () => { await studioModels.stop(key); await overview.refetch(); })}
            cancel={(key) => run(async () => { await studioModels.cancel(key); await overview.refetch(); })} />
        )}
        {page === "creative" && <StudioCreativeModels {...creative} visualRepo={visualRepo} onSelect={onSelect && ((value, cloneEngine) => {
          onSelect(value, cloneEngine);
          close();
        })} />}
      </ModalShell>
      {prompt && (
        <ConfirmDialog open title={prompt.title} body={prompt.body} pending={busy} confirmLabel={prompt.label}
          onCancel={() => setPrompt(null)} onConfirm={() => { setPrompt(null); run(prompt.action); }} />
      )}
      {plan && (
        <ConfirmDialog open title={t("studioModelPlan")} pending={busy} onCancel={() => setPlan(null)}
          confirmDisabled={!!diskLow || !plan.supported}
          confirmLabel={t(chat ? "studioModelInstall" : "studioModelInstallOnly")}
          onConfirm={() => run(async () => {
            setPlan(null);
            await follow(await studioModels.install({ ...sourceOf(plan), expected_key: plan.key }));
          })}>
          <div className="grid gap-2 break-words text-ui-sm">
            <strong className="break-all">{plan.name}</strong>
            <span>{plan.engine} · {formatBytes(plan.size)} · {t("studioModelFiles").replace("{n}", String(plan.files))}</span>
            <span className="break-all text-ui-xs text-muted-foreground">{plan.managed
              ? `${plan.source} · ${plan.repo} @ ${plan.revision}` : plan.file}</span>
            <span>{t("studioModelReserve").replace("{size}", formatBytes(plan.additional))
              .replace("{reserve}", formatBytes(plan.reserve)).replace("{free}", formatBytes(plan.free))}</span>
            {plan.managed && <span>{t("studioModelLicense")} · {plan.license || t("studioModelNotSpecified")}</span>}
            <span>{t("studioModelQuality")}</span>
            {!plan.managed && <span>{t("studioModelImportHint")}</span>}
            {plan.replaces && <span className="text-destructive">{t("studioModelReplace")}</span>}
            {plan.low_memory && <span className="text-destructive">{t("studioModelLowRam")}</span>}
            {diskLow && <span className="text-destructive">{t("studioModelLowDisk")}</span>}
            {plan.reason && <FailureCard title={t("studioModelFailed")} summary={plan.reason} />}
          </div>
        </ConfirmDialog>
      )}
    </>
  );
}
