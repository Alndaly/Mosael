import type { LookCatalog } from "@/api/client";
import { colorCurvesTables, type ColorCurves } from "@/features/editor/colorCurves";
import { appliedLookOf, lookCurves } from "@/features/editor/looks";

export type ClipEffects = {
  look?: unknown;
  color?: Record<string, number> & { curves?: ColorCurves };
};

export type CurveTables = { r: string; g: string; b: string };

/** 一组调色滑杆 → CSS 滤镜函数(导出端 FFmpeg 公式的近似;色阶曲线 / 锐化 CSS 表达不了,只在导出生效)。 */
function gradeCss(grade: Record<string, number>): string[] {
  const parts: string[] = [];
  const v = (key: string) => Math.max(-1, Math.min(1, Number(grade[key]) || 0));
  const brightFactor = (1 + v("brightness")) * (1 + v("exposure") / 2);
  if (Math.abs(brightFactor - 1) > 0.005) parts.push(`brightness(${brightFactor.toFixed(3)})`);
  if (v("contrast")) parts.push(`contrast(${(1 + v("contrast") * 0.6).toFixed(3)})`);
  if (v("gamma")) parts.push(`brightness(${(1 + v("gamma") * 0.25).toFixed(3)})`);
  const sat = 1 + v("saturation") + v("vibrance") * 0.5;
  if (Math.abs(sat - 1) > 0.005) parts.push(`saturate(${Math.max(0, sat).toFixed(3)})`);
  if (v("hue")) parts.push(`hue-rotate(${(v("hue") * 180).toFixed(1)}deg)`);
  const w = v("temperature");
  if (w > 0) parts.push(`sepia(${(w * 0.25).toFixed(3)})`);
  else if (w < 0) parts.push(`hue-rotate(${(w * 12).toFixed(1)}deg) saturate(${(1 - w * 0.08).toFixed(3)})`);
  if (v("tint")) parts.push(`hue-rotate(${(v("tint") * -8).toFixed(1)}deg)`);
  const fadeAmount = Math.max(0, v("fade"));
  if (fadeAmount) parts.push(`contrast(${(1 - fadeAmount * 0.25).toFixed(3)}) brightness(${(1 + fadeAmount * 0.08).toFixed(3)})`);
  return parts;
}

/**
 * 一个片段的预览滤镜:**滤镜库那一级在前、片段自己的调色在后**(和导出 render_executor 同一个顺序)。
 *
 * - `cssFilter`:两级调色滑杆的 CSS 近似,依次排开;
 * - `curveStages`:曲线查表,同样先滤镜后手动,各是一级 feComponentTransfer(SVG 滤镜里串起来);
 * - `vignette` / `grain`:画在画面上面的两层(暗角两级相加、颗粒只来自滤镜)。
 */
export function computeFilters(effects: ClipEffects, catalog: LookCatalog | undefined): {
  cssFilter: string;
  vignette: number;
  grain: number;
  curveStages: CurveTables[];
} {
  const look = appliedLookOf(effects, catalog);
  const grade = effects.color ?? {};
  const parts = [...(look ? gradeCss(look.grade) : []), ...gradeCss(grade)];
  const stages = [look ? colorCurvesTables(lookCurves(look)) : null, colorCurvesTables(grade.curves)].filter(
    (stage): stage is CurveTables => stage !== null,
  );
  const vignette = Math.max(0, Number(look?.grade.vignette) || 0) + Math.max(0, Math.min(1, Number(grade.vignette) || 0));
  return { cssFilter: parts.join(" "), vignette: Math.min(1, vignette), grain: look?.grain ?? 0, curveStages: stages };
}
