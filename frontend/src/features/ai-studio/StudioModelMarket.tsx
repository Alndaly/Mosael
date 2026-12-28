import React from "react";
import { FailureCard } from "@/components/failure/FailureCard";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Search } from "lucide-react";

import { studioModels, type Market, type StudioOverview, type StudioSource } from "@/api/domains/studioModels";
import { studioKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { PathField } from "@/components/settings/PathField";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { formatBytes } from "@/lib/bytes";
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

export function StudioModelMarket({ overview, review, busy }: ReviewProps & { overview: StudioOverview }) {
  const t = useI18n();
  const [source, setSource] = React.useState<Market>("huggingface");
  const [draft, setDraft] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [repo, setRepo] = React.useState("");
  const results = useQuery({
    queryKey: studioKeys.search(source, query),
    queryFn: () => studioModels.search(source, query),
    enabled: !!query && !repo,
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
    if (exact && value === repo) void details.refetch();
    if (!exact && value === query && !repo) void results.refetch();
    setRepo(exact ? value : "");
    setQuery(exact ? "" : value);
  };
  const data = details.data;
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
        setRepo(name);
        return;
      }
      review({ source: details.source, repo: details.repo, revision: details.revision, file: preferred.file }, details.license);
    },
  });
  const files = (n: number) => t("studioModelFiles").replace("{n}", String(n));
  return (
    <div className="grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <Segmented size="sm" value={source} aria-label={t("studioModelMarket")}
          onValueChange={(value) => { setSource(value); setRepo(""); setQuery(""); }}
          options={[{ value: "huggingface", label: "Hugging Face" }, { value: "modelscope", label: t("studioModelScope") }]} />
        <Input size="sm" className="min-w-48 flex-1" aria-label={t("studioModelLook")} placeholder={t("studioModelLook")}
          value={draft} onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.nativeEvent.isComposing) { e.preventDefault(); search(); } }} />
        <Button size="sm" disabled={!draft.trim()} loading={request.isFetching} onClick={search}><Search />{t("studioModelFind")}</Button>
      </div>
      <p className="text-ui-xs text-muted-foreground">{t("studioModelTrusted")}</p>
      {repo && (
        <Button variant="ghost" size="sm" className="justify-self-start" onClick={() => setRepo("")}>
          <ArrowLeft />{t("studioModelBack")}
        </Button>
      )}
      {request.error && <FailureCard title={t("studioModelFailedList")} summary={request.error.message} />}
      {!repo && !query && (
        <section className="rounded-lg border bg-muted/20 p-4">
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
              <Button size="sm" variant="outline" onClick={() => setRepo(name)}>{t("studioModelVariants")}</Button>
            </StudioModelRow>
          ))}
          </fieldset>
          {cards.includes(toolSample) && <p className="text-ui-xs text-muted-foreground">{t("studioModelToolResult")}</p>}
        </section>
      )}
      {query && !repo && results.data?.length === 0 && <p>{t("studioModelNothing")}</p>}
      {!repo && results.data?.map((hit) => (
        <StudioModelRow key={hit.repo} name={hit.repo}
          info={[`↓ ${hit.downloads}  ·  ♥ ${hit.likes}`, hit.license, ...hit.tags.slice(0, 3)].filter(Boolean).join(" · ")}>
          <Button variant="outline" size="sm" onClick={() => setRepo(hit.repo)}>{t("studioModelVariants")}</Button>
        </StudioModelRow>
      ))}
      {data && (
        <section className="min-w-0">
          <h3 className="break-all font-semibold">{data.repo} · {data.revision.slice(0, 12)}</h3>
          <p className="my-1 text-ui-xs text-muted-foreground">{t("studioModelLicense")} · {data.license || t("studioModelNotSpecified")}</p>
          {!data.variants.length && <p>{t("studioModelNoVariants")}</p>}
          <fieldset className="min-w-0" disabled={busy}>
          {data.variants.map((variant) => (
            <StudioModelRow key={variant.file} name={variant.file === "." ? data.repo : variant.file}
              info={[variant.engine, formatBytes(variant.size), files(variant.files.length)].join(" · ")}>
              <Button size="sm" variant="outline"
                onClick={() => review({ source: data.source, repo: data.repo, revision: data.revision, file: variant.file }, data.license)}>
                {t("studioModelCheck")}
              </Button>
            </StudioModelRow>
          ))}
          </fieldset>
        </section>
      )}
    </div>
  );
}
