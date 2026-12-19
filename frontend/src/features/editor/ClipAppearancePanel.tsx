import React from "react";

import type { Clip } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { Segmented } from "@/components/ui/segmented";
import { Slider } from "@/components/ui/slider";
import {
  clipAppearancePayload,
  readClipAppearance,
  type ClipAppearance,
  type MaskShape,
} from "@/features/editor/clipAppearance";
import { MASK_PRESETS, MaskPolygonEditor } from "@/features/editor/MaskPolygonEditor";
import { InspectorSection } from "@/features/editor/InspectorSection";
import { ColorSwatchInput } from "@/features/editor/ColorSwatchInput";
import { cn } from "@/lib/utils";

export function ClipAppearancePanel({
  clip,
  thumbnailUrl,
  onSetEffects,
}: {
  clip: Clip;
  /** 素材的缩略图:多边形蒙版在它上面拖角。 */
  thumbnailUrl: string | null;
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
}) {
  const t = useI18n();
  const [appearance, setDraft] = React.useState<ClipAppearance>(() => readClipAppearance(clip.effects));
  React.useEffect(() => setDraft(readClipAppearance(clip.effects)), [clip.id, clip.effects]);

  const commit = (next: ClipAppearance) => {
    // Compose quick successive edits locally instead of waiting for a sequence refetch between
    // each control (choose Circle, then immediately enable Shadow must preserve both).
    setDraft(next);
    onSetEffects(clip.id, { ...clip.effects, appearance: clipAppearancePayload(next) });
  };

  const pickShape = (shape: MaskShape) => {
    //: 多边形没有角就不成形;第一次选给一副斜格子,之后改成别的形状再回来,拖过的角还在。
    const points = shape === "polygon" && appearance.mask.points.length === 0 ? MASK_PRESETS[1].points : appearance.mask.points;
    commit({ ...appearance, mask: { ...appearance.mask, shape, points } });
  };

  return (
    <InspectorSection className="gap-2" title={t("clipAppearance")}>
      <div className="grid gap-1">
        <span className="text-ui-xs text-muted-foreground">{t("clipMask")}</span>
        <Segmented<MaskShape>
          fill
          size="xs"
          aria-label={t("clipMask")}
          value={appearance.mask.shape}
          onValueChange={pickShape}
          options={[
            { value: "none", label: t("maskShapeNone") },
            { value: "rounded", label: t("maskShapeRounded") },
            { value: "circle", label: t("maskShapeCircle") },
            { value: "polygon", label: t("maskShapePolygon") },
          ]}
        />
      </div>
      {appearance.mask.shape === "rounded" && (
        <AppearanceSlider label={t("maskRadius")} value={appearance.mask.radius} min={0} max={0.5} step={0.01} format={(value) => `${Math.round(value * 200)}%`} onCommit={(radius) => commit({ ...appearance, mask: { ...appearance.mask, radius } })} />
      )}
      {appearance.mask.shape === "polygon" && (
        <MaskPolygonEditor
          points={appearance.mask.points}
          thumbnailUrl={thumbnailUrl}
          onCommit={(points) => commit({ ...appearance, mask: { ...appearance.mask, points } })}
        />
      )}
      <SwitchRow
        label={t("clipBorder")}
        toggleLabel={t("clipBorderEnable")}
        enabled={appearance.border.enabled}
        onToggle={() => commit({ ...appearance, border: { ...appearance.border, enabled: !appearance.border.enabled } })}
      />
      {appearance.border.enabled && (
        <div className="grid gap-1.5">
          <ColorRow label={t("shadowColor")} value={appearance.border.color} onCommit={(color) => commit({ ...appearance, border: { ...appearance.border, color } })} />
          <AppearanceSlider label={t("borderWidth")} value={appearance.border.width} min={1} max={80} step={1} format={(value) => `${Math.round(value)}px`} onCommit={(width) => commit({ ...appearance, border: { ...appearance.border, width } })} />
        </div>
      )}
      <SwitchRow
        label={t("clipShadow")}
        toggleLabel={t("clipShadowEnable")}
        enabled={appearance.shadow.enabled}
        onToggle={() => commit({ ...appearance, shadow: { ...appearance.shadow, enabled: !appearance.shadow.enabled } })}
      />
      {appearance.shadow.enabled && (
        <div className="grid gap-1.5">
          <ColorRow label={t("shadowColor")} value={appearance.shadow.color} onCommit={(color) => commit({ ...appearance, shadow: { ...appearance.shadow, color } })} />
          <AppearanceSlider label={t("shadowOpacity")} value={appearance.shadow.opacity} min={0} max={1} step={0.05} format={(value) => `${Math.round(value * 100)}%`} onCommit={(opacity) => commit({ ...appearance, shadow: { ...appearance.shadow, opacity } })} />
          <AppearanceSlider label={t("shadowBlur")} value={appearance.shadow.blur} min={0} max={120} step={1} format={(value) => `${Math.round(value)}px`} onCommit={(blur) => commit({ ...appearance, shadow: { ...appearance.shadow, blur } })} />
          <AppearanceSlider label={t("shadowOffsetX")} value={appearance.shadow.offsetX} min={-120} max={120} step={1} format={(value) => `${Math.round(value)}px`} onCommit={(offsetX) => commit({ ...appearance, shadow: { ...appearance.shadow, offsetX } })} />
          <AppearanceSlider label={t("shadowOffsetY")} value={appearance.shadow.offsetY} min={-120} max={120} step={1} format={(value) => `${Math.round(value)}px`} onCommit={(offsetY) => commit({ ...appearance, shadow: { ...appearance.shadow, offsetY } })} />
        </div>
      )}
    </InspectorSection>
  );
}

function SwitchRow({ label, toggleLabel, enabled, onToggle }: { label: string; toggleLabel: string; enabled: boolean; onToggle: () => void }) {
  const t = useI18n();
  return (
    <div className="flex items-center justify-between">
      <span className="text-ui-xs text-muted-foreground">{label}</span>
      <button
        type="button"
        aria-label={toggleLabel}
        aria-pressed={enabled}
        className={cn(
          "min-w-[44px] cursor-pointer rounded-md border border-border bg-panel px-1.5 py-1 text-xs text-muted-foreground hover:border-border-strong hover:text-foreground",
          enabled && "border-primary bg-accent text-accent-foreground hover:border-primary hover:text-accent-foreground",
        )}
        onClick={onToggle}
      >
        {enabled ? t("enabled") : t("disabled")}
      </button>
    </div>
  );
}

function ColorRow({ label, value, onCommit }: { label: string; value: string; onCommit: (color: string) => void }) {
  return (
    <label className="grid grid-cols-[52px_1fr] items-center gap-2">
      <span className="text-ui-xs text-muted-foreground">{label}</span>
      <ColorSwatchInput
        className="h-6 w-full cursor-pointer rounded-md border border-field-border bg-transparent p-0.5 [&::-webkit-color-swatch]:rounded [&::-webkit-color-swatch]:border-0 [&::-webkit-color-swatch-wrapper]:p-0"
        value={value}
        aria-label={label}
        onCommit={onCommit}
      />
    </label>
  );
}

function AppearanceSlider({
  label,
  value,
  min,
  max,
  step,
  format,
  onCommit,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  step: number;
  format: (value: number) => string;
  onCommit: (value: number) => void;
}) {
  return (
    <div className="grid grid-cols-[52px_1fr_40px] items-center gap-2">
      <span className="text-ui-xs text-muted-foreground">{label}</span>
      <Slider key={`${label}-${value}`} min={min} max={max} step={step} defaultValue={[value]} onValueCommit={([next]) => onCommit(next)} aria-label={label} />
      <span className="timecode text-right text-ui-xs text-muted-foreground">{format(value)}</span>
    </div>
  );
}
