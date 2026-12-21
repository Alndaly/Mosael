import type { LookCatalog } from "@/api/client";
import { curvesAreIdentity, evalCurve, type ColorCurves, type CurvePoint } from "@/features/editor/colorCurves";
import { appliedLookOf, lookCurves } from "@/features/editor/looks";

export type ClipEffects = {
  look?: unknown;
  color?: Record<string, number> & { curves?: ColorCurves; lut?: string };
};

/** 一级调色换算成着色器要的数(公式见 gradeShader)。 */
export interface GradeStage {
  contrast: number;
  brightness: number;
  saturation: number;
  gamma: number;
  /** 色相转多少弧度。 */
  hue: number;
  /** 色温:三个通道各乘多少。 */
  warmth: [number, number, number];
  vibrance: number;
  /** 中间调里绿色加多少(负的偏品红)。 */
  tint: number;
  /** 暗角的张角(弧度);0 是没有。 */
  vignette: number;
}

/** 一个片段的整套调色:滤镜库那一级在前,片段自己的滑杆在后,LUT 最后。 */
export interface PictureGrade {
  look: GradeStage;
  manual: GradeStage;
  /** 四行查表:滤镜的影调、滤镜的曲线、滑杆的影调、手动曲线;每行 TABLE_SIZE 个 RGBA。 */
  tables: Float32Array;
  sharpen: number;
  grain: number;
  lut: string | null;
}

export const TABLE_SIZE = 256;
const TABLE_ROWS = 4;

type Sliders = Record<string, number>;

/** 片段的调色;一样都没动时是 null(原样画,不过着色器)。 */
export function readPictureGrade(effects: ClipEffects, catalog: LookCatalog | undefined): PictureGrade | null {
  const look = appliedLookOf(effects, catalog);
  const lookSliders: Sliders = look?.grade ?? {};
  const sliders: Sliders = effects.color ?? {};
  const curves = [toneCurve(lookSliders), look && lookCurves(look), toneCurve(sliders), effects.color?.curves];
  const lut = effects.color?.lut || null;
  const grain = look?.grain ?? 0;
  const touched = [lookSliders, sliders].some((one) => Object.keys(one).some((key) => slider(one, key) !== 0));
  if (!touched && !grain && !lut && curves.every((one) => curvesAreIdentity(one ?? undefined))) return null;
  return {
    look: gradeStage(lookSliders),
    manual: gradeStage(sliders),
    tables: curveTables(curves.map((one) => one ?? undefined)),
    sharpen: Math.max(0, slider(lookSliders, "sharpen")) * 1.5 + Math.max(0, slider(sliders, "sharpen")) * 1.5,
    grain,
    lut,
  };
}

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

function slider(sliders: Sliders, key: string): number {
  return clamp(Number(sliders[key]) || 0, -1, 1);
}

function gradeStage(sliders: Sliders): GradeStage {
  const of = (key: string) => slider(sliders, key);
  const vignette = Math.max(0, of("vignette"));
  return {
    contrast: 1 + of("contrast"),
    brightness: clamp((1 + of("brightness")) * (1 + of("exposure") / 2) - 1, -1, 1),
    saturation: 1 + of("saturation"),
    gamma: Math.max(0.1, 1 + of("gamma")),
    hue: of("hue") * Math.PI,
    warmth: of("temperature") ? blackbody(6500 - of("temperature") * 2500) : [1, 1, 1],
    vibrance: of("vibrance"),
    tint: -of("tint") * 0.2,
    vignette: vignette ? Math.PI / (20 - 16 * vignette) : 0,
  };
}

/** 色温(开尔文)→ 三个通道各乘多少,6500 附近是白。Tanner Helland 的黑体近似。 */
function blackbody(kelvin: number): [number, number, number] {
  const k = kelvin / 100;
  const unit = (value: number) => clamp(value, 0, 1);
  if (k <= 66) {
    return [1, unit(0.39008157876901960784 * Math.log(k) - 0.63184144378862745098), unit(0.54320678911019607843 * Math.log(k - 10) - 1.19625408914)];
  }
  return [unit(1.29293618606274509804 * (k - 60) ** -0.1332047592), unit(1.12989086089529411765 * (k - 60) ** -0.0755148492), 1];
}

/** 高光、阴影、白场、黑场、褪色这五根滑杆合成一条影调曲线;都没动是 undefined。 */
function toneCurve(sliders: Sliders): ColorCurves | undefined {
  const [highlights, shadows, whites, blacks] = ["highlights", "shadows", "whites", "blacks"].map((key) => slider(sliders, key));
  const fade = Math.max(0, slider(sliders, "fade"));
  if (![highlights, shadows, whites, blacks, fade].some(Boolean)) return undefined;
  const black = clamp(blacks * 0.2 + fade * 0.12, 0, 0.3);
  const white = clamp(1 + whites * 0.15 - fade * 0.08, 0.7, 1);
  const high = clamp(0.75 + highlights * 0.15 + whites * 0.05 - fade * 0.03, 0.45, white - 0.02);
  const low = clamp(0.25 + shadows * 0.15 + blacks * 0.05 + fade * 0.03, black + 0.02, high - 0.02);
  const luma: CurvePoint[] = [[0, black], [0.25, low], [0.75, high], [1, white]];
  const flat: CurvePoint[] = [[0, 0], [1, 1]];
  return { luma, r: flat, g: flat, b: flat };
}

/** 每组曲线一行查表。先过各通道自己的曲线,再过总曲线(luma)。 */
function curveTables(stages: (ColorCurves | undefined)[]): Float32Array {
  const tables = new Float32Array(TABLE_SIZE * TABLE_ROWS * 4);
  stages.forEach((curves, row) => {
    for (let index = 0; index < TABLE_SIZE; index += 1) {
      const x = index / (TABLE_SIZE - 1);
      const level = (channel: CurvePoint[]) => clamp(evalCurve(curves!.luma, evalCurve(channel, x)), 0, 1);
      tables.set(curves && !curvesAreIdentity(curves) ? [level(curves.r), level(curves.g), level(curves.b), 1] : [x, x, x, 1], (row * TABLE_SIZE + index) * 4);
    }
  });
  return tables;
}

/** 一样都没动:画出来和原样一样。只有上下两半的透明视频用它 —— 那种画面总要过一遍着色器才合得起来。 */
export const UNTOUCHED: PictureGrade = {
  look: gradeStage({}), manual: gradeStage({}), tables: curveTables([undefined, undefined, undefined, undefined]), sharpen: 0, grain: 0, lut: null,
};
