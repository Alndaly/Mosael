import { useI18n, usePreferences } from "@/app/preferences";
import { IconButton } from "@/components/ui/icon-button";
import { Truncate } from "@/components/ui/truncate";
import { useTextCatalog } from "@/features/editor/textCatalog";
import { TextLook } from "@/features/editor/TextLook";
import { applyTextPreset, type TextStyle } from "@/features/editor/textStyle";
import { cn } from "@/lib/utils";

/**
 * 花字模板(ADR 0117 §2):一格一个模板,格子里就是用这条字自己的字体套上模板画出来的样子(同一个 TextLook)。
 * 模板只换外观,字体、字号、对齐留着(applyTextPreset)。
 */
export function TextPresetGrid({ style, onApply }: { style: TextStyle; onApply: (next: TextStyle) => void }) {
  const t = useI18n();
  const { locale } = usePreferences();
  const presets = useTextCatalog()?.presets;
  if (!presets) return null;
  const current = JSON.stringify(style);
  return (
    <div className="grid grid-cols-3 gap-2" role="group" aria-label={t("textPresets")}>
      {presets.map((preset) => {
        const next = applyTextPreset(style, preset.style);
        const selected = JSON.stringify(next) === current;
        const label = locale === "zh-CN" ? preset.name.zh : preset.name.en;
        return (
          <IconButton
            key={preset.id}
            unstyled
            label={label}
            aria-pressed={selected}
            className="group grid min-w-0 cursor-pointer gap-1 text-left"
            onClick={() => onApply(next)}
          >
            <span
              className={cn(
                "grid aspect-video place-items-center overflow-hidden rounded-md bg-black outline outline-2 outline-transparent [container-type:inline-size]",
                selected ? "outline-primary" : "group-hover:outline-border-strong",
              )}
            >
              {/* 在一张 200 宽的「画面」上画 40 号字:描边、投影按同一比例缩,格子里看到的比例就是成片里的比例。 */}
              <TextLook style={{ ...next, font_size: SAMPLE_FONT_SIZE }} frameWidth={SAMPLE_FRAME_WIDTH} text={t("textPresetSample")} />
            </span>
            <Truncate className={cn("text-ui-2xs text-muted-foreground", selected && "font-medium text-foreground")}>{label}</Truncate>
          </IconButton>
        );
      })}
    </div>
  );
}

const SAMPLE_FRAME_WIDTH = 200;
const SAMPLE_FONT_SIZE = 40;
