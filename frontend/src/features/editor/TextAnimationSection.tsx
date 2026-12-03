import { useI18n, usePreferences } from "@/app/preferences";
import type { Clip, TextAnimation } from "@/api/client";
import { OptionPicker } from "@/components/ui/option-picker";
import { Slider } from "@/components/ui/slider";
import { InspectorSection } from "@/features/editor/InspectorSection";
import { useTextCatalog } from "@/features/editor/textCatalog";
import { cn } from "@/lib/utils";

export type Slot = "in" | "out" | "loop";
type SlotValue = { id: string; duration?: number };
export type AnimationValue = Partial<Record<Slot, SlotValue>>;

//: 「无」那一项的值。不能是空串:选项少时 OptionPicker 用 Radix Select,它不认空串的值,触发器会一片空白。
const NONE = "none";
const COLUMNS = {
  inspector: { picker: "grid-cols-[40px_1fr]", slider: "grid-cols-[40px_1fr_34px]" },
  dialog: { picker: "grid-cols-[56px_minmax(0,1fr)]", slider: "grid-cols-[56px_minmax(0,1fr)_36px]" },
} as const;
const SLOT_LABEL = { in: "textAnimIn", out: "textAnimOut", loop: "textAnimLoop" } as const;

/**
 * 文字动效(ADR 0117 §2):入场 / 出场 / 循环各挑一个,入场和出场能调时长。花字写进 `effects.text_animation`;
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
  const value = ((clip.effects as { text_animation?: AnimationValue } | undefined)?.text_animation ?? {}) as AnimationValue;
  return (
    <InspectorSection className="gap-2" title={t("textAnimation")}>
      <TextAnimationFields
        value={value}
        slots={["in", "out", "loop"]}
        resetKey={clip.id}
        onChange={(next) => {
          const effects = { ...clip.effects } as Record<string, unknown>;
          if (Object.keys(next).length) effects.text_animation = next;
          else delete effects.text_animation;
          onSetEffects(clip.id, effects);
        }}
      />
    </InspectorSection>
  );
}

/**
 * 那几行选择器本身:每一类一个下拉(「无」+ 目录里这一类的),入场 / 出场带时长滑杆。花字(三类)和字幕(只有入场 / 出场)共用。
 * `onChange` 给的是整份新值(去掉了选「无」的那一类)。
 */
export function TextAnimationFields({
  value,
  slots,
  resetKey,
  columns = "inspector",
  onChange,
}: {
  value: AnimationValue;
  slots: readonly Slot[];
  /** 换了对象(另一条花字)时滑杆重置。 */
  resetKey: string;
  /** 和所在面板的其它行对齐:检查器是 40px 标签列,字幕样式弹窗是 56px 标签 + 36px 读数。 */
  columns?: keyof typeof COLUMNS;
  onChange: (next: AnimationValue) => void;
}) {
  const grid = COLUMNS[columns];
  const t = useI18n();
  const { locale } = usePreferences();
  const animations = useTextCatalog()?.animations;
  if (!animations) return null;
  const name = (one: Pick<TextAnimation, "name">) => (locale === "zh-CN" ? one.name.zh : one.name.en);
  const write = (slot: Slot, next: SlotValue | null) => {
    const merged: AnimationValue = { ...value };
    if (next) merged[slot] = next;
    else delete merged[slot];
    onChange(merged);
  };

  return (
    <div className="grid gap-2">
      {slots.map((slot) => {
        const picked = animations.find((one) => one.id === value[slot]?.id && one.kind === slot);
        const duration = value[slot]?.duration ?? picked?.duration ?? 0.5;
        return (
          <div key={slot} className="grid gap-1">
            <div className={cn("grid items-center gap-2", grid.picker)}>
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
              <div className={cn("grid items-center gap-2", grid.slider)}>
                <span className="text-ui-xs text-muted-foreground">{t("textAnimDuration")}</span>
                <Slider
                  key={`${resetKey}-${slot}-${picked.id}-${duration}`}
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
    </div>
  );
}
