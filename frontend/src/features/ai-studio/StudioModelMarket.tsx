import React from "react";
import { FailureCard } from "@/components/failure/FailureCard";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, Heart, Loader2, Search } from "lucide-react";

import { studioModels, type Market, type StudioOverview, type StudioSource } from "@/api/domains/studioModels";
import { studioKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { PathField } from "@/components/settings/PathField";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Skeleton, SkeletonLine } from "@/components/ui/skeleton";
import { CONTROL_HEIGHT } from "@/components/ui/control-size";
import { cn } from "@/lib/utils";
import { StudioModelVersions } from "./StudioModelVersions";
import { StudioModelRow } from "./StudioModelRow";

type ReviewProps = { review: (source: StudioSource, license?: string) => void; busy: boolean };

export function StudioModelImport({ review, busy }: ReviewProps) {
  const t = useI18n();
  const [kind, setKind] = React.useState<"file" | "directory">("file");
  const [path, setPath] = React.useState("");
  const label = t(kind === "file" ? "studioModelFile" : "studioModelDirectory");
  return (
    <div className="grid gap-3">
      <Segmented size="sm" value={kind} onValueChange={(value) => { setKind(value); setPath(""); }}
        aria-label={t("studioModelImport")} options={[
          { value: "file", label: t("studioModelFile") },
          { value: "directory", label: t("studioModelDirectory") },
        ]} />
      <p className="text-muted-foreground">{t("studioModelImportHint")}</p>
      <PathField kind={kind} label={label} value={path} placeholder={label} className="w-full max-w-none"
        onChange={setPath} />
      <Button className="justify-self-end" size="sm" loading={busy} disabled={!path.trim()}
        onClick={() => review({ source: "local", file: path.trim(), repo: "", revision: "" })}>{t("studioModelCheck")}</Button>
    </div>
  );
}

export function suggestion({ engines, machine }: StudioOverview): string {
  const memory = machine.memory / 2 ** 30;
  const mlx = engines.some((e) => e.engine === "mlx" && e.supported);
  const size = memory >= 24 ? "8B" : "4B";
  if (memory < 8) return "Qwen/Qwen2.5-0.5B-Instruct-GGUF";
  return mlx ? `mlx-community/Qwen3-${size}-4bit` : `Qwen/Qwen3-${size}-GGUF`;
}

function MarketLoading({ label, skeleton }: { label: string; skeleton: boolean }) {
  return (
    <div role="status" className="grid gap-1">
      <span className="flex items-center gap-2 text-ui-xs text-muted-foreground">
        <Loader2 className="animate-mosael-spin motion-reduce:animate-none" size={14} aria-hidden />{label}
      </span>
      {skeleton && [0, 1, 2].map((row) => (
        <div key={row} aria-hidden className="flex items-center gap-2 border-b py-2 last:border-0">
          <div className="min-w-0 flex-1">
            <SkeletonLine className={row === 1 ? "w-2/3" : "w-1/2"} />
            <SkeletonLine className="w-1/3 text-ui-xs" />
          </div>
          <Skeleton className={cn(CONTROL_HEIGHT.sm, "w-24")} />
        </div>
      ))}
    </div>
  );
}

export function StudioModelMarket({ overview, review, busy, onCreative }: ReviewProps & {
  overview: StudioOverview;
  onCreative: (repo: string) => void;
}) {
  const t = useI18n();
  const [source, setSource] = React.useState<Market>("huggingface");
  const [draft, setDraft] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [repo, setRepo] = React.useState("");
  const opener = React.useRef<HTMLElement | null>(null);
  const back = React.useRef<HTMLButtonElement>(null);
  React.useLayoutEffect(() => {
    if (repo) {
      back.current?.focus();
    } else {
      opener.current?.focus();
      opener.current = null;
    }
  }, [repo]);
  const view = (name: string) => {
    opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setRepo(name);
  };
  const results = useQuery({
    queryKey: studioKeys.search(source, query),
    queryFn: () => studioModels.search(source, query),
    enabled: !!query && !repo,
    staleTime: 60_000,
    retry: false,
  });
  const details = useQuery({
    queryKey: studioKeys.details(source, repo),
    queryFn: () => studioModels.details(source, repo),
    enabled: !!repo,
    retry: false,
  });
  const search = () => {
    const value = draft.trim();
    if (!value) return;
    const exact = /^[^/\s]+\/[^/\s]+$/.test(value);
    if (exact) return view(value);
    if (value === query) void results.refetch();
    setQuery(value);
  };
  const request = repo ? details : results;
  const recommended = suggestion(overview);
  const toolSample = "Qwen/Qwen3-1.7B-GGUF";
  const first = source === "modelscope" ? recommended.replace("mlx-community/", "Qwen/").replace("-4bit", "-GGUF") : recommended;
  const cards = [...new Set([first, ...(overview.machine.memory >= 8 * 2 ** 30 ? [toolSample] : []), "Qwen/Qwen2.5-0.5B-Instruct-GGUF"])];
  const qc = useQueryClient();
  const quick = useMutation({
    mutationFn: async (name: string) => {
      const details = await qc.fetchQuery({
        queryKey: studioKeys.details(source, name),
        queryFn: () => studioModels.details(source, name),
        retry: false,
      });
      const format = name === toolSample ? /[-_]q8_0\.gguf$/i : /[-_]q4_k_m\.gguf$/i;
      const preferred = details.variants.find(({ file }) => file === "." || format.test(file));
      if (!preferred) {
        view(name);
        return;
      }
      review({ source: details.source, repo: details.repo, revision: details.revision, file: preferred.file }, details.license);
    },
  });
  const feedback = request.error ? (
    <FailureCard title={t("studioModelFailedList")} summary={request.error.message}
      actions={<Button size="sm" variant="outline" onClick={() => void request.refetch()}>{t("retry")}</Button>} />
  ) : request.isFetching ? (
    <MarketLoading label={t(repo ? "studioModelLoadingVariants" : "studioModelSearching")} skeleton={!request.data} />
  ) : null;
  return (
    <>
      {repo && (
        <div className="grid min-w-0 gap-2">
          <Button ref={back} variant="ghost" size="sm" className="justify-self-start" onClick={() => setRepo("")}>
            <ArrowLeft />{t("studioModelBack")}
          </Button>
          <StudioModelVersions repo={repo} source={source} data={details.data} review={review}
            busy={busy} onCreative={onCreative} />
          {feedback}
        </div>
      )}
      {/* 保留搜索表单和列表，返回时能恢复关键词、结果和原按钮的焦点。 */}
      <div hidden={!!repo} className="grid min-w-0 gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Segmented size="sm" value={source} aria-label={t("studioModelMarket")}
            onValueChange={(value) => { setSource(value); setRepo(""); setQuery(""); }}
            options={[{ value: "huggingface", label: "Hugging Face" }, { value: "modelscope", label: t("studioModelScope") }]} />
          <div className="flex min-w-0 flex-[1_1_18rem] items-center gap-2">
            <Input size="sm" className="min-w-0 flex-1" aria-label={t("studioModelLook")} placeholder={t("studioModelLook")}
              value={draft} onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); search(); } }} />
            <Button size="sm" disabled={!draft.trim()} loading={results.isFetching} onClick={search}><Search />{t("studioModelFind")}</Button>
          </div>
        </div>
        <p className="text-ui-xs text-muted-foreground">{t("studioModelTrusted")}</p>
        {!repo && feedback}
        {!query && (
          <section className="min-w-0 rounded-lg border bg-muted/20 p-3">
            <h3 className="font-semibold">{t("studioModelSuggest")}</h3>
            <p className="mt-1 text-ui-xs text-muted-foreground">{t("studioModelEstimate")}</p>
            {quick.error && <FailureCard title={t("studioModelFailed")} summary={quick.error.message} />}
            <fieldset disabled={busy || quick.isPending} className="min-w-0">
              {cards.map((name) => (
                <StudioModelRow key={name} name={name} info={name.includes("0.5B")
                  ? t("studioModelTrial") + " · GGUF" : name === toolSample ? t("studioModelToolSample") : name.startsWith("mlx-") ? "MLX" : "GGUF · llama.cpp"}>
                  <Button size="sm" loading={quick.isPending && quick.variables === name} onClick={() => quick.mutate(name)}>
                    {t("studioModelQuick")}
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => view(name)}>{t("studioModelVariants")}</Button>
                </StudioModelRow>
              ))}
            </fieldset>
            {cards.includes(toolSample) && <p className="text-ui-xs text-muted-foreground">{t("studioModelToolResult")}</p>}
          </section>
        )}
        {query && results.data?.length === 0 && <p>{t("studioModelNothing")}</p>}
        {query && results.data && (
          <div className="min-w-0">
            {results.data.map((hit) => (
              <StudioModelRow key={hit.repo} name={hit.repo} info={
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="inline-flex items-center gap-1"><Download size={12} />{hit.downloads}</span>
                  <span className="inline-flex items-center gap-1"><Heart size={12} />{hit.likes}</span>
                  <span className="min-w-0 [overflow-wrap:anywhere]">{[hit.license, ...hit.tags.slice(0, 3)].filter(Boolean).join(" · ")}</span>
                </span>
              }>
              <Button variant="outline" size="sm" onClick={() => view(hit.repo)}>
                {t(hit.visual ? "studioModelVisualDetails" : "studioModelVariants")}
              </Button>
              </StudioModelRow>
            ))}
          </div>
        )}
      </div>
    </>
  );
}
