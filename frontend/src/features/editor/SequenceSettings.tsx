import React from "react";
import { ChevronDown, Loader2, Proportions } from "lucide-react";

import type { Sequence } from "@/api/client";
import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { ColorSwatchInput } from "@/features/editor/ColorSwatchInput";
import { canvasOf, FILL_MODES, type FillMode, type SequenceCanvas } from "@/features/editor/sequenceCanvas";
import { cn } from "@/lib/utils";

/** 常用画幅。别的尺寸(比如从素材建出来的序列)照样显示,只是没有哪一档亮着。 */
export const ASPECT_PRESETS = [
  { label: "16:9", width: 1920, height: 1080 },
  { label: "9:16", width: 1080, height: 1920 },
  { label: "1:1", width: 1080, height: 1080 },
  { label: "4:5", width: 1080, height: 1350 },
] as const;

/** 底层画面和画幅比例不一致时怎么铺(后端 SetSequenceReframeRequest 收的就是这三个)。 */
const FILL_LABELS: Record<FillMode, MessageKey> = {
  cover: "fillCover",
  contain: "fillContain",
  blur: "fillBlur",
};

const SECTION_LABEL = "text-ui-xs font-medium text-muted-foreground";
//: 剪辑台自己那套分段(.editor-mode-tab,见 editor.css),和左栏、检查器页签同一个长相。
const OPTIONS = "grid auto-cols-fr grid-flow-col gap-1";
const option = (active: boolean) =>
  cn("editor-mode-tab gap-1 px-1 disabled:cursor-default disabled:opacity-50", active && "is-active");

/**
 * 时间线工具栏上的「序列设置」:画幅、填充方式和画布底色。它们属于整条序列,不属于哪个片段,所以不在
 * 右栏检查器里(检查器只在选中片段时出现)。改一下就提交一次,和轨道头上的开关一样。
 */
export function SequenceSettings({
  sequence,
  onReframe,
  pending = false,
}: {
  sequence: Sequence;
  onReframe: (canvas: SequenceCanvas) => void;
  pending?: boolean;
}) {
  const t = useI18n();
  //: 改的请求在路上时,点的那一档转圈(别的几档点不了):不然一排选项只是一起变灰,看不出点没点上
  const [picked, setPicked] = React.useState("");
  const busy = (key: string) => pending && picked === key;
  const canvas = canvasOf(sequence);
  const preset = ASPECT_PRESETS.find((one) => one.width === sequence.width && one.height === sequence.height);
  const size = `${sequence.width}×${sequence.height}`;
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="sm">
          <Proportions size={14} />
          {/* 只在时间线那排工具里出现:窄的时候字收起来只留图标和尺寸(见 Timeline 的 timeline-bar 容器) */}
          <span className="sr-only @[1120px]/timeline-bar:not-sr-only">{t("sequenceSettings")}</span>
          <span className="tabular-nums text-muted-foreground">{preset?.label ?? size}</span>
          <ChevronDown size={12} />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="grid w-72 gap-4 p-3">
        <div className="grid gap-0.5">
          <strong className="text-ui-sm font-semibold">{t("sequenceSettings")}</strong>
          <span className="timecode text-ui-xs text-muted-foreground">
            {size} · {sequence.fps}fps
          </span>
        </div>
        <div className="grid gap-2">
          <span className={SECTION_LABEL}>{t("reframeTitle")}</span>
          <div className={OPTIONS} role="radiogroup" aria-label={t("reframeTitle")}>
            {ASPECT_PRESETS.map((one) => (
              <button
                key={one.label}
                type="button"
                role="radio"
                aria-checked={one === preset}
                aria-busy={busy(one.label) || undefined}
                disabled={pending}
                className={cn(option(one === preset), "tabular-nums")}
                onClick={() => {
                  if (one === preset) return;
                  setPicked(one.label);
                  onReframe({ ...canvas, width: one.width, height: one.height });
                }}
              >
                {busy(one.label) && <Loader2 size={12} className="animate-mosael-spin" />}
                {one.label}
              </button>
            ))}
          </div>
        </div>
        <div className="grid gap-2">
          <span className={SECTION_LABEL}>{t("reframeFill")}</span>
          <div className={OPTIONS} role="radiogroup" aria-label={t("reframeFill")}>
            {FILL_MODES.map((mode) => (
              <button
                key={mode}
                type="button"
                role="radio"
                aria-checked={mode === canvas.fillMode}
                aria-busy={busy(mode) || undefined}
                disabled={pending}
                className={option(mode === canvas.fillMode)}
                onClick={() => {
                  if (mode === canvas.fillMode) return;
                  setPicked(mode);
                  onReframe({ ...canvas, fillMode: mode });
                }}
              >
                {busy(mode) && <Loader2 size={12} className="animate-mosael-spin" />}
                {t(FILL_LABELS[mode])}
              </button>
            ))}
          </div>
          <p className="m-0 text-ui-xs leading-[1.5] text-muted-foreground">{t("reframeFillHint")}</p>
        </div>
        <label className="flex items-center justify-between gap-2">
          <span className={SECTION_LABEL}>{t("canvasBackground")}</span>
          <ColorSwatchInput
            className="h-6 w-16 cursor-pointer rounded-md border border-field-border bg-transparent p-0.5 [&::-webkit-color-swatch]:rounded [&::-webkit-color-swatch]:border-0 [&::-webkit-color-swatch-wrapper]:p-0"
            value={canvas.background}
            aria-label={t("canvasBackground")}
            onCommit={(background) => onReframe({ ...canvas, background })}
          />
        </label>
      </PopoverContent>
    </Popover>
  );
}
