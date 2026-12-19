import React from "react";

import { useI18n } from "@/app/preferences";
import type { MessageKey } from "@/app/messages";
import { Button } from "@/components/ui/button";
import { FallbackImage } from "@/components/ui/fallback-image";
import type { MaskPoint } from "@/features/editor/clipAppearance";

/** 常用的几种剪法;点是素材自己的 0..1 坐标,从左上角顺时针。 */
export const MASK_PRESETS: ReadonlyArray<{ label: MessageKey; points: MaskPoint[] }> = [
  { label: "maskPresetCrop", points: [[0.15, 0.15], [0.85, 0.15], [0.85, 0.85], [0.15, 0.85]] },
  { label: "maskPresetSlant", points: [[0.12, 0], [1, 0], [0.88, 1], [0, 1]] },
  { label: "maskPresetBackSlant", points: [[0, 0], [0.88, 0], [1, 1], [0.12, 1]] },
];

/** 方向键一次挪多少(按住 Shift 五倍)。 */
const KEY_STEP = 0.01;
const ARROWS: Record<string, MaskPoint> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

const clamp01 = (value: number) => Math.round(Math.max(0, Math.min(1, value)) * 1000) / 1000;

/**
 * 多边形蒙版的小编辑器:素材缩略图上拖角。拖动只改本地,松手提交一次(和检查器里的滑杆一样,一次拖动一步撤销)。
 */
export function MaskPolygonEditor({
  points,
  thumbnailUrl,
  onCommit,
}: {
  points: MaskPoint[];
  thumbnailUrl: string | null;
  onCommit: (points: MaskPoint[]) => void;
}) {
  const t = useI18n();
  const boxRef = React.useRef<HTMLDivElement | null>(null);
  const [draft, setDraft] = React.useState(points);
  // 按内容比,不按引用比:播放中检查器每一拍都重读一遍外观,按引用比的话拖到一半就会被弹回存着的那份。
  const saved = JSON.stringify(points);
  React.useEffect(() => setDraft(JSON.parse(saved) as MaskPoint[]), [saved]);

  const moved = (index: number, next: MaskPoint) =>
    draft.map((point, at): MaskPoint => (at === index ? [clamp01(next[0]), clamp01(next[1])] : point));
  const drag = (index: number) => (event: React.PointerEvent) => {
    const box = boxRef.current?.getBoundingClientRect();
    if (!box || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    setDraft(moved(index, [(event.clientX - box.left) / box.width, (event.clientY - box.top) / box.height]));
  };
  const outline = draft.map(([x, y]) => `${x},${y}`).join(" ");

  return (
    <div className="grid gap-2">
      <div className="grid grid-cols-3 gap-1">
        {MASK_PRESETS.map((preset) => (
          <Button key={preset.label} variant="outline" size="xs" onClick={() => onCommit(preset.points)}>
            {t(preset.label)}
          </Button>
        ))}
      </div>
      <div ref={boxRef} className="relative mx-auto w-full max-w-[240px] touch-none select-none bg-muted">
        {thumbnailUrl ? <FallbackImage src={thumbnailUrl} draggable={false} className="block w-full" fallbackClassName="grid aspect-video" /> : <div className="aspect-video" />}
        <svg viewBox="0 0 1 1" preserveAspectRatio="none" className="absolute inset-0 h-full w-full" aria-hidden>
          {/* 剪掉的部分压暗:整块减去多边形(evenodd)。 */}
          <path d={`M0 0H1V1H0Z M${draft.map((point) => point.join(" ")).join("L")} Z`} fillRule="evenodd" className="fill-black/60" />
          <polygon points={outline} fill="none" strokeWidth={1.5} vectorEffect="non-scaling-stroke" className="stroke-primary" />
        </svg>
        {draft.map(([x, y], index) => (
          <div
            key={index}
            role="slider"
            tabIndex={0}
            aria-label={t("maskCorner").replace("{n}", String(index + 1))}
            aria-valuenow={Math.round(x * 100)}
            aria-valuetext={`${Math.round(x * 100)}%, ${Math.round(y * 100)}%`}
            className="absolute h-[11px] w-[11px] -translate-x-1/2 -translate-y-1/2 cursor-move rounded-full border-[1.5px] border-primary bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
            onPointerDown={(event) => event.currentTarget.setPointerCapture(event.pointerId)}
            onPointerMove={drag(index)}
            onPointerUp={() => JSON.stringify(draft) !== saved && onCommit(draft)}
            onKeyDown={(event) => {
              const step = ARROWS[event.key];
              if (!step) return;
              event.preventDefault();
              const size = KEY_STEP * (event.shiftKey ? 5 : 1);
              onCommit(moved(index, [x + step[0] * size, y + step[1] * size]));
            }}
          />
        ))}
      </div>
    </div>
  );
}
