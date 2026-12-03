import React from "react";

import { assetThumbnailUrl, type Clip, type Look } from "@/api/client";
import { useI18n, usePreferences } from "@/app/preferences";
import { Chip } from "@/components/ui/chip";
import { FallbackImage } from "@/components/ui/fallback-image";
import { IconButton } from "@/components/ui/icon-button";
import { Slider } from "@/components/ui/slider";
import { Truncate } from "@/components/ui/truncate";
import { computeFilters } from "@/features/editor/monitorFilters";
import { readLookRef, useLookCatalog } from "@/features/editor/looks";
import { cn } from "@/lib/utils";

/**
 * 检查器「调色」页最上面的滤镜库(ADR 0117 §1):分类 → 一格一个滤镜(用这一段自己的画面套上那条滤镜做缩略图)→ 强度。
 *
 * 滤镜是片段调色之前的一层(`effects.look`),套用 / 换 / 清掉都不碰下面那些手动滑杆 —— 先挑风格再微调,和剪映一样。
 */
export function LookLibrary({
  clip,
  onSetEffects,
}: {
  clip: Clip;
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
}) {
  const t = useI18n();
  const { locale } = usePreferences();
  const catalog = useLookCatalog();
  const current = readLookRef((clip.effects as { look?: unknown } | undefined)?.look);
  const currentLook = catalog?.looks.find((look) => look.id === current?.id);
  const [category, setCategory] = React.useState<string>(() => currentLook?.category ?? "basic");

  if (!catalog) return null;
  const name = (look: Pick<Look, "name">) => (locale === "zh-CN" ? look.name.zh : look.name.en);
  const choose = (look: Look | null) => {
    const next = { ...clip.effects } as Record<string, unknown>;
    if (look) next.look = { id: look.id, intensity: current?.intensity ?? 1 };
    else delete next.look;
    onSetEffects(clip.id, next);
  };
  const shown = catalog.looks.filter((look) => look.category === category);
  const thumbnail = clip.asset_id ? assetThumbnailUrl(clip.asset_id) : "";

  return (
    <div className="grid gap-2">
      <div className="flex gap-1 overflow-x-auto pb-1" role="tablist" aria-label={t("lookCategories")}>
        {catalog.categories.map((one) => (
          <Chip key={one.id} role="tab" selected={one.id === category} className="shrink-0" onClick={() => setCategory(one.id)}>
            {name(one)}
          </Chip>
        ))}
      </div>
      <div className="grid grid-cols-3 gap-2">
        <LookTile label={t("lookNone")} selected={!current} thumbnail={thumbnail} filter="" onClick={() => choose(null)} />
        {shown.map((look) => (
          <LookTile
            key={look.id}
            label={name(look)}
            selected={current?.id === look.id}
            thumbnail={thumbnail}
            filter={computeFilters({ look: { id: look.id, intensity: 1 } }, catalog).cssFilter}
            onClick={() => choose(look)}
          />
        ))}
      </div>
      {current && currentLook && (
        <div className="grid grid-cols-[44px_minmax(0,1fr)_30px] items-center gap-1 text-ui-xs text-muted-foreground">
          <span>{t("lookIntensity")}</span>
          <Slider
            key={`${clip.id}-${current.id}`}
            min={0}
            max={100}
            step={5}
            defaultValue={[Math.round(current.intensity * 100)]}
            onValueCommit={([value]) =>
              onSetEffects(clip.id, { ...clip.effects, look: { id: current.id, intensity: value / 100 } })
            }
            aria-label={t("lookIntensity")}
          />
          <em className="timecode text-right text-ui-2xs not-italic">{Math.round(current.intensity * 100)}</em>
        </div>
      )}
    </div>
  );
}

/** 一格滤镜:这一段画面的缩略图套上滤镜的 CSS 近似(曲线和颗粒在缩略图里不画,监视器里看得到全部)。 */
function LookTile({
  label,
  selected,
  thumbnail,
  filter,
  onClick,
}: {
  label: string;
  selected: boolean;
  thumbnail: string;
  filter: string;
  onClick: () => void;
}) {
  return (
    <IconButton unstyled label={label} aria-pressed={selected} className="group grid min-w-0 cursor-pointer gap-1 text-left" onClick={onClick}>
      <span
        className={cn(
          "block aspect-video overflow-hidden rounded-md bg-secondary outline outline-2 outline-transparent",
          selected ? "outline-primary" : "group-hover:outline-border-strong",
        )}
      >
        {thumbnail && (
          <FallbackImage src={thumbnail} draggable={false} className="h-full w-full object-cover" style={{ filter }} />
        )}
      </span>
      <Truncate className={cn("text-ui-2xs text-muted-foreground", selected && "font-medium text-foreground")}>{label}</Truncate>
    </IconButton>
  );
}
