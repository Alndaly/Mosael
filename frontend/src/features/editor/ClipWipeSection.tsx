import type { Clip } from "@/api/client";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { OptionPicker } from "@/components/ui/option-picker";
import { Slider } from "@/components/ui/slider";
import { readWipe, type ClipWipe } from "@/features/editor/clipWipe";
import { InspectorSection } from "@/features/editor/InspectorSection";

//: 「无」那一项的值;不能是空串(见 TextAnimationSection)。
const NONE = "none";
const DEFAULT_SECONDS = 0.4;

/** 常用的几个方向(扫的方向,度)。智能体写的别的角度照样显示成「自定角度」。 */
const DIRECTIONS: ReadonlyArray<{ angle: number; label: MessageKey }> = [
  { angle: 0, label: "wipeRight" },
  { angle: 180, label: "wipeLeft" },
  { angle: 90, label: "wipeDown" },
  { angle: -90, label: "wipeUp" },
  { angle: 15, label: "wipeSlantRight" },
  { angle: -165, label: "wipeSlantLeft" },
];

const SLOTS = [
  { key: "wipe_in", label: "textAnimIn" },
  { key: "wipe_out", label: "textAnimOut" },
] as const;

/** 擦除入场 / 出场(ADR 0128):一条直边扫过,画面露出来或消失。写进 `effects.wipe_in` / `effects.wipe_out`。 */
export function ClipWipeSection({
  clip,
  onSetEffects,
}: {
  clip: Clip;
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
}) {
  const t = useI18n();
  const effects = (clip.effects ?? {}) as Record<string, unknown>;
  const write = (key: string, wipe: ClipWipe | null) => {
    const next = { ...effects };
    if (wipe) next[key] = wipe;
    else delete next[key];
    onSetEffects(clip.id, next);
  };
  return (
    <InspectorSection className="gap-2" title={t("clipWipe")}>
      {SLOTS.map(({ key, label }) => {
        const wipe = readWipe(effects[key]);
        const custom = wipe !== null && !DIRECTIONS.some((one) => one.angle === wipe.angle);
        return (
          <div key={key} className="grid gap-1">
            <div className="grid grid-cols-[40px_1fr] items-center gap-2">
              <span className="text-ui-xs text-muted-foreground">{t(label)}</span>
              <OptionPicker
                value={wipe ? String(wipe.angle) : NONE}
                onChange={(value) => write(key, value === NONE ? null : { duration: wipe?.duration ?? DEFAULT_SECONDS, angle: Number(value) })}
                options={[
                  { value: NONE, label: t("textAnimNone") },
                  ...DIRECTIONS.map((one) => ({ value: String(one.angle), label: t(one.label) })),
                  ...(custom ? [{ value: String(wipe.angle), label: t("wipeCustom").replace("{angle}", String(wipe.angle)) }] : []),
                ]}
                size="xs"
                ariaLabel={`${t("clipWipe")} · ${t(label)}`}
              />
            </div>
            {wipe && (
              <div className="grid grid-cols-[40px_1fr_40px] items-center gap-2">
                <span className="text-ui-xs text-muted-foreground">{t("textAnimDuration")}</span>
                <Slider
                  key={`${clip.id}-${key}-${wipe.duration}`}
                  min={0.1}
                  max={3}
                  step={0.05}
                  defaultValue={[wipe.duration]}
                  onValueCommit={([duration]) => write(key, { ...wipe, duration })}
                  aria-label={`${t("clipWipe")} · ${t(label)} · ${t("textAnimDuration")}`}
                />
                <span className="timecode text-right text-ui-xs text-muted-foreground">{wipe.duration.toFixed(2)}s</span>
              </div>
            )}
          </div>
        );
      })}
    </InspectorSection>
  );
}
