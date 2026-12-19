export type MaskShape = "none" | "rounded" | "circle" | "polygon";
export type MaskPoint = [number, number];

export interface ClipAppearance {
  /** `points`:多边形的角,素材自己的 0..1 坐标(左上角起)—— 裁切、斜格子都是它。 */
  mask: { shape: MaskShape; radius: number; points: MaskPoint[] };
  /** 描边画在边的**里面**,宽度是缩放 1 时的画幅像素,跟着片段一起缩放。 */
  border: { enabled: boolean; color: string; width: number };
  shadow: {
    enabled: boolean;
    color: string;
    opacity: number;
    blur: number;
    offsetX: number;
    offsetY: number;
  };
}

export const DEFAULT_CLIP_APPEARANCE: ClipAppearance = {
  mask: { shape: "none", radius: 0, points: [] },
  border: { enabled: false, color: "#ffffff", width: 8 },
  shadow: { enabled: false, color: "#000000", opacity: 0.4, blur: 24, offsetX: 0, offsetY: 12 },
};

const record = (value: unknown): Record<string, unknown> =>
  value != null && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

const number = (value: unknown, fallback: number, min: number, max: number): number =>
  typeof value === "number" && Number.isFinite(value) ? Math.max(min, Math.min(max, value)) : fallback;

const color = (value: unknown, fallback: string): string =>
  typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value) ? value.toLowerCase() : fallback;

/** 多边形蒙版最少 / 最多几个角。 */
export const MASK_POINTS_RANGE = [3, 32] as const;

/** 多边形的角,逐个钳到 0..1;凑不成一个形状(少于三个角、读不出数)就当没有。 */
function readPoints(value: unknown): MaskPoint[] {
  if (!Array.isArray(value) || value.length < MASK_POINTS_RANGE[0] || value.length > MASK_POINTS_RANGE[1]) return [];
  const points: MaskPoint[] = [];
  for (const one of value) {
    if (!Array.isArray(one) || one.length !== 2 || !one.every((axis) => typeof axis === "number" && Number.isFinite(axis))) return [];
    points.push([number(one[0], 0, 0, 1), number(one[1], 0, 0, 1)]);
  }
  return points;
}

/** Defensive mirror of backend ``_read_appearance``. Project JSON is never trusted directly. */
export function readClipAppearance(effects: unknown): ClipAppearance {
  const appearance = record(record(effects).appearance);
  const mask = record(appearance.mask);
  const points = mask.shape === "polygon" ? readPoints(mask.points) : [];
  const shape: MaskShape =
    mask.shape === "rounded" || mask.shape === "circle" ? mask.shape : points.length > 0 ? "polygon" : "none";
  const border = record(appearance.border);
  const shadow = record(appearance.shadow);
  return {
    mask: { shape, radius: number(mask.radius, 0, 0, 0.5), points },
    border: {
      enabled: border.enabled === true,
      color: color(border.color, "#ffffff"),
      width: number(border.width, 8, 0, 200),
    },
    shadow: {
      enabled: shadow.enabled === true,
      color: color(shadow.color, "#000000"),
      opacity: number(shadow.opacity, 0.4, 0, 1),
      blur: number(shadow.blur, 24, 0, 200),
      offsetX: number(shadow.offset_x, 0, -500, 500),
      offsetY: number(shadow.offset_y, 12, -500, 500),
    },
  };
}

/** Serialize the UI model using the snake_case persisted/render contract. */
export function clipAppearancePayload(value: ClipAppearance): Record<string, unknown> {
  return {
    mask: value.mask,
    border: value.border,
    shadow: {
      enabled: value.shadow.enabled,
      color: value.shadow.color,
      opacity: value.shadow.opacity,
      blur: value.shadow.blur,
      offset_x: value.shadow.offsetX,
      offset_y: value.shadow.offsetY,
    },
  };
}

/** 有蒙版、描边或投影的片段是「自由元素」:脱开画幅的填充模式。和后端 clip_shape.is_free_element 同一条判据。 */
export function isFreeElement(appearance: ClipAppearance): boolean {
  return appearance.mask.shape !== "none" || appearance.border.enabled || appearance.shadow.enabled;
}

/** 这一块是不是先裁成画幅那么大,而不是保持素材自己的宽高比。和后端 clip_shape.fills_frame 同义
    (contracts/clip-free-element-geometry.json)。 */
export function fillsFrame(appearance: ClipAppearance): boolean {
  const { mask, border, shadow } = appearance;
  if (mask.shape === "rounded" || mask.shape === "circle") return true;
  return mask.shape === "none" && shadow.enabled && !border.enabled;
}
