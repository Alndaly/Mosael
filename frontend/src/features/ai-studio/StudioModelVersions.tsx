import { ArrowRight, Box, FileStack, GitCommitHorizontal, HardDrive, Images, PackageOpen, Scale } from "lucide-react";
import type { Market, StudioRepository, StudioSource } from "@/api/domains/studioModels";
import { useI18n } from "@/app/preferences";
import { EmptyState } from "@/components/layout/EmptyState";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatBytes } from "@/lib/bytes";
import { StudioModelRow } from "./StudioModelRow";

const visualHints = {
  diffusers: "studioModelVisualDiffusers",
  comfyui: "studioModelVisualComfy",
  gguf: "studioModelVisualGguf",
  other: "studioModelVisualOther",
} as const;

export function StudioModelVersions({ repo, source, data, busy, review, onCreative }: {
  repo: string;
  source: Market;
  data?: StudioRepository;
  busy: boolean;
  review: (source: StudioSource, license?: string) => void;
  onCreative: (repo: string) => void;
}) {
  const t = useI18n();
  return (
    <section className="grid min-w-0 gap-3">
      <div className="flex items-start gap-3 rounded-lg border bg-panel-subtle p-3">
        <span className="grid size-9 shrink-0 place-items-center rounded-md bg-accent text-accent-foreground">
          <Box size={20} aria-hidden />
        </span>
        <div className="grid min-w-0 gap-1">
          <h3 className="font-semibold [overflow-wrap:anywhere]">{repo}</h3>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-ui-xs text-muted-foreground">
            <span>{source === "modelscope" ? t("studioModelScope") : "Hugging Face"}</span>
            {data && (
              <>
                <span className="inline-flex items-center gap-1">
                  <GitCommitHorizontal size={14} />{t("studioModelVersion")} {data.revision.slice(0, 12)}
                </span>
                <span className="inline-flex min-w-0 items-center gap-1 [overflow-wrap:anywhere]">
                  <Scale size={14} className="shrink-0" />{t("studioModelLicense")} · {data.license || t("studioModelNotSpecified")}
                </span>
              </>
            )}
          </div>
        </div>
      </div>
      {data?.visual_format ? (
        <div className="grid gap-2">
          <h4 className="flex items-center gap-2 font-semibold"><Images size={16} />{t("creativeVisual")}</h4>
          <p className="text-muted-foreground">{t(visualHints[data.visual_format])}</p>
          <Button size="sm" className="justify-self-start" onClick={() => onCreative(data.repo)}>
            {t("studioModelOpenCreative")}<ArrowRight />
          </Button>
        </div>
      ) : data && (data.variants.length ? (
        <fieldset className="min-w-0" disabled={busy}>
          <legend className="flex items-center gap-2 font-semibold">
            {t("studioModelAvailableVariants")}<Badge variant="secondary">{data.variants.length}</Badge>
          </legend>
          {data.variants.map((variant) => (
            <StudioModelRow key={variant.file} name={variant.file === "." ? data.repo : variant.file} info={
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <Badge variant="secondary">{variant.engine === "mlx" ? "MLX" : variant.engine}</Badge>
                <span className="inline-flex items-center gap-1"><HardDrive size={12} />{formatBytes(variant.size)}</span>
                <span className="inline-flex items-center gap-1">
                  <FileStack size={12} />{t("studioModelFiles").replace("{n}", String(variant.files.length))}
                </span>
              </span>
            }>
              <Button size="sm" variant="outline"
                onClick={() => review({ source: data.source, repo: data.repo, revision: data.revision, file: variant.file }, data.license)}>
                {t("studioModelCheck")}
              </Button>
            </StudioModelRow>
          ))}
          <p className="mt-1 text-ui-xs text-muted-foreground">{t("studioModelTrusted")}</p>
        </fieldset>
      ) : (
        <EmptyState size="compact" className="max-w-md gap-2" icon={<PackageOpen size={16} />} title={t("studioModelNoVariants")} />
      ))}
    </section>
  );
}
