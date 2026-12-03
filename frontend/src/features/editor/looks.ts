import { useQuery } from "@tanstack/react-query";

import { getEditingCatalog, type Look, type LookCatalog } from "@/api/client";
import { editingKeys } from "@/api/queryKeys";
import { IDENTITY_CURVE, type ColorCurves, type CurvePoint } from "@/features/editor/colorCurves";

/**
 * 滤镜库(ADR 0117 §1)。目录住在后端(`backend/app/media/catalog/looks.json`),经 `GET /api/editing/catalog` 下发 ——
 * 预览、检查器的列表、导出、智能体读的是同一份。一条滤镜是一组调色旋钮的取值,所以预览直接复用手动调色的那套近似。
 *
 * 片段上存 `effects.look = {id, intensity}`;滤镜在片段自己的调色**之前**施加。
 */

export type LookRef = { id: string; intensity: number };

/** 按强度换算之后,这一级真正要施加的旋钮。 */
export type AppliedLook = {
  grade: Record<string, number>;
  curves: Partial<Record<keyof ColorCurves, CurvePoint[]>>;
  grain: number;
};

const round6 = (value: number) => Math.round(value * 1e6) / 1e6;

/** 强度换算:滑杆值 × k,曲线点向对角线插值 y' = x + (y − x)·k,颗粒 × k。
 *  和后端 `app/media/looks.apply` 同一套,由 `contracts/look-intensity-cases.json` 钉住。 */
export function applyLook(look: Pick<Look, "grade" | "curves" | "grain">, intensity: number): AppliedLook {
  const k = Math.max(0, Math.min(1, intensity));
  const grade: Record<string, number> = {};
  for (const [key, value] of Object.entries(look.grade)) {
    const scaled = round6(value * k);
    if (Math.abs(scaled) > 1e-6) grade[key] = scaled;
  }
  const curves: AppliedLook["curves"] = {};
  if (k > 0) {
    for (const [channel, points] of Object.entries(look.curves)) {
      curves[channel as keyof ColorCurves] = points.map(([x, y]) => [x, round6(x + (y - x) * k)] as CurvePoint);
    }
  }
  return { grade, curves, grain: round6(look.grain * k) };
}

/** `effects.look` → 引用;没有 / 不是对象 → null。强度缺省 1。 */
export function readLookRef(raw: unknown): LookRef | null {
  if (!raw || typeof raw !== "object") return null;
  const { id, intensity } = raw as { id?: unknown; intensity?: unknown };
  if (typeof id !== "string" || !id) return null;
  const k = Number(intensity);
  return { id, intensity: Number.isFinite(k) ? Math.max(0, Math.min(1, k)) : 1 };
}

/** 片段上的滤镜换算成这一级的旋钮;目录还没到、或 id 不在目录里 → null(预览先不画,导出会报出来)。 */
export function appliedLookOf(effects: { look?: unknown }, catalog: LookCatalog | undefined): AppliedLook | null {
  const ref = readLookRef(effects.look);
  const look = ref && catalog?.looks.find((one) => one.id === ref.id);
  return look && ref ? applyLook(look, ref.intensity) : null;
}

/** 换算后的曲线补齐成四个通道(没写的通道是对角线),交给 `colorCurvesTables`。 */
export function lookCurves(applied: AppliedLook): ColorCurves | undefined {
  const { luma, r, g, b } = applied.curves;
  if (!luma && !r && !g && !b) return undefined;
  return { luma: luma ?? IDENTITY_CURVE, r: r ?? IDENTITY_CURVE, g: g ?? IDENTITY_CURVE, b: b ?? IDENTITY_CURVE };
}

/** 滤镜目录:一次会话里不变(随后端版本走),拉一次就够。 */
export function useLookCatalog(): LookCatalog | undefined {
  return useQuery({ queryKey: editingKeys.catalog(), queryFn: getEditingCatalog, staleTime: Infinity, select: (data) => data.looks }).data;
}
