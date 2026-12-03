import { useI18n, usePreferences } from "@/app/preferences";
import type { Clip, TextAnimation } from "@/api/client";
import { OptionPicker } from "@/components/ui/option-picker";
import { Slider } from "@/components/ui/slider";
import { InspectorSection } from "@/features/editor/InspectorSection";
import { useTextCatalog } from "@/features/editor/textCatalog";

type Slot = "in" | "out" | "loop";
type SlotValue = { id: string; duration?: number };
type AnimationValue = Partial<Record<Slot, SlotValue>>;

const NONE = "";
const SLOT_LABEL = { in: "textAnimIn", out: "textAnimOut", loop: "textAnimLoop" } as const;

/**
 * 文字动效(ADR 0117 §2):入场 / 出场 / 循环各挑一个,入场和出场能调时长。写进 `effects.text_animation`;
 * 预览(Monitor)和导出(render_plan)按同一份目录、同一套算法把它烘焙进这条字的关键帧。
 */
export function TextAnimationSection({
  clip,
  onSetEffects,
}: {
  clip: Clip;
  onSetEffects: (clipId: string, effects: Record<string, unknown>) => void;
}) {
  const t = useI18n();
  const { locale } = usePreferences();
  const animations = useTextCatalog()?.animations;
  if (!animations) return null;
  const value = ((clip.effects as { text_animation?: AnimationValue } | undefined)?.text_animation ?? {}) as AnimationValue;
  const name = (one: Pick<TextAnimation, "name">) => (locale === "zh-CN" ? one.name.zh : one.name.en);
  const write = (slot: Slot, next: SlotValue | null) => {
    const merged: AnimationValue = { ...value };
    if (next) merged[slot] = next;
    else delete merged[slot];
    const effects = { ...clip.effects } as Record<string, unknown>;
    if (Object.keys(merged).length) effects.text_animation = merged;
    else delete effects.text_animation;
    onSetEffects(clip.id, effects);
  };

  return (
    <InspectorSection className="gap-2" title={t("textAnimation")}>
      {(["in", "out", "loop"] as const).map((slot) => {
        const picked = animations.find((one) => one.id === value[slot]?.id && one.kind === slot);
        const duration = value[slot]?.duration ?? picked?.duration ?? 0.5;
        return (
          <div key={slot} className="grid gap-1">
            <div className="grid grid-cols-[40px_1fr] items-center gap-2">
              <span className="text-ui-xs text-muted-foreground">{t(SLOT_LABEL[slot])}</span>
              <OptionPicker
                value={picked?.id ?? NONE}
                onChange={(id) => write(slot, id === NONE ? null : { id })}
                options={[
                  { value: NONE, label: t("textAnimNone") },
                  ...animations.filter((one) => one.kind === slot).map((one) => ({ value: one.id, label: name(one) })),
                ]}
                size="xs"
                ariaLabel={t(SLOT_LABEL[slot])}
              />
            </div>
            {picked && slot !== "loop" && (
              <div className="grid grid-cols-[40px_1fr_34px] items-center gap-2">
                <span className="text-ui-xs text-muted-foreground">{t("textAnimDuration")}</span>
                <Slider
                  key={`${clip.id}-${slot}-${picked.id}-${duration}`}
                  min={0.1}
                  max={3}
                  step={0.05}
                  defaultValue={[duration]}
                  onValueCommit={([seconds]) => write(slot, { id: picked.id, duration: seconds })}
                  aria-label={t("textAnimDuration")}
                />
                <span className="timecode text-right text-ui-xs text-muted-foreground">{duration.toFixed(2)}s</span>
              </div>
            )}
          </div>
        );
      })}
    </InspectorSection>
  );
}
