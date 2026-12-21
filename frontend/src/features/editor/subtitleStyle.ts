import type React from "react";

import { DEFAULT_TEXT_STYLE, readTextStyle, type TextLayout, type TextStyle } from "@/features/editor/textStyle";
import type { Transform } from "@/features/editor/TransformOverlay";

const SYSTEM_FONT_STACK =
  'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif';

/**
 * 序列级字幕样式(ADR 0117 §3):外观是一份 TextLook(和花字同一个组件画),位置是锚点,每一框同一套入场 / 出场。
 *
 * - `x / y` 和 transform 同一套半帧单位(x=0 水平居中,y=1 画面底边);`anchor` 说这个点是框的哪条边 ——
 *   底部字幕折成两行时要往上长、顶部的往下长,只给一个中心点做不到。在监视器上直接拖字幕改的就是这两个数。
 * - 读取和后端 `text_style.read_subtitle_style(...).view()` 由 contracts/subtitle-cases.json 钉住。
 */
export type SubtitleAnchor = "bottom" | "center" | "top";
export type SubtitleAnimationSlot = { id: string; duration?: number };
export type SubtitleAnimation = { in?: SubtitleAnimationSlot; out?: SubtitleAnimationSlot };

export type SubtitleStyle = TextStyle & {
  x: number;
  y: number;
  anchor: SubtitleAnchor;
  /** 平台安全区(ADR 0117 §6):开启时拖到 / 导出到避让区外的框会被拉回安全区内;关着时位置一字不改。 */
  safe_area: boolean;
  animation: SubtitleAnimation;
};

/** Curated families rather than a free-text box. Two rules carried over from the predecessor project:
    always end in a generic fallback, and put the FAMILY name before any PostScript alias —
    the export side's fontconfig only resolves family names, so an alias-first stack silently
    falls through the whole list to a Latin-only default with no CJK glyphs. */
export const SUBTITLE_FONTS: { labelKey: string; value: string }[] = [
  { labelKey: "subFontSystem", value: SYSTEM_FONT_STACK },
  { labelKey: "subFontHei", value: '"PingFang SC", "Microsoft YaHei", sans-serif' },
  { labelKey: "subFontSong", value: '"Songti SC", "SimSun", serif' },
  { labelKey: "subFontKai", value: '"Kaiti SC", "KaiTi", serif' },
  { labelKey: "subFontXingkai", value: '"Xingkai SC", "STXingkai", "KaiTi", cursive' },
  { labelKey: "subFontLishu", value: '"Baoli SC", "LiSu", "STLiti", serif' },
  { labelKey: "subFontYuan", value: '"Yuanti SC", "YouYuan", "Hiragino Maru Gothic ProN", sans-serif' },
  { labelKey: "subFontSerifLatin", value: 'Georgia, "Times New Roman", serif' },
  { labelKey: "subFontMono", value: 'ui-monospace, "SFMono-Regular", Menlo, monospace' },
];

/** 字幕外观的默认值:32 号系统黑体、半透明黑底框。缺的、读不了的字段回落到这里(显式 `box: null` 是不要底框)。 */
export const SUBTITLE_DEFAULT_LOOK: TextStyle = {
  ...DEFAULT_TEXT_STYLE,
  font_size: 32,
  box: { color: "#000000", opacity: 0.5, radius: 0.33, padding_x: 0.55, padding_y: 0.16 },
  font_family: SYSTEM_FONT_STACK,
};

/** 三个常用位置(「位置」那三颗按钮):底部、居中、顶部 —— 离边都是画面高的 8%。 */
export const SUBTITLE_PLACES: Record<SubtitleAnchor, Pick<SubtitleStyle, "x" | "y" | "anchor">> = {
  bottom: { x: 0, y: 0.84, anchor: "bottom" },
  center: { x: 0, y: 0, anchor: "center" },
  top: { x: 0, y: -0.84, anchor: "top" },
};

/** 字幕框的排版:最宽占画面宽的 86%、行高 1.45(会折行;花字不折行)。 */
export const SUBTITLE_MAX_WIDTH_RATIO = 0.86;
export const SUBTITLE_LINE_HEIGHT = 1.45;

export function subtitleLayout(frameWidth: number): TextLayout {
  return { maxWidth: frameWidth * SUBTITLE_MAX_WIDTH_RATIO, lineHeight: SUBTITLE_LINE_HEIGHT };
}

/**
 * 平台安全区(ADR 0117 §6):右侧按钮、底部说明栏压住画面的那一圈。按画幅朝向给两组比例
 * (竖屏右侧按钮更宽、底部说明栏更高)。
 */
export type SafeInsets = { top: number; right: number; bottom: number; left: number };

export const SUBTITLE_SAFE_INSETS: { portrait: SafeInsets; landscape: SafeInsets } = {
  portrait: { top: 0.08, right: 0.15, bottom: 0.2, left: 0.05 },
  landscape: { top: 0.08, right: 0.08, bottom: 0.12, left: 0.08 },
};

/** 画幅朝上为竖屏(高 > 宽);方形按横屏算。 */
export function subtitleSafeInsets(frameWidth: number, frameHeight: number): SafeInsets {
  return frameHeight > frameWidth ? SUBTITLE_SAFE_INSETS.portrait : SUBTITLE_SAFE_INSETS.landscape;
}

const clampCoord = (raw: unknown, fallback: number) => {
  if (typeof raw === "boolean" || raw == null || raw === "") return fallback;
  const value = Number(raw);
  return Number.isFinite(value) ? Math.max(-1, Math.min(1, value)) : fallback;
};

function readAnimationSlots(raw: unknown): SubtitleAnimation {
  if (!raw || typeof raw !== "object") return {};
  const out: SubtitleAnimation = {};
  for (const slot of ["in", "out"] as const) {
    const entry = (raw as Record<string, unknown>)[slot];
    if (!entry || typeof entry !== "object") continue;
    const { id, duration } = entry as { id?: unknown; duration?: unknown };
    if (typeof id !== "string" || !id) continue;
    const seconds = Number(duration);
    out[slot] = duration == null || !Number.isFinite(seconds) ? { id } : { id, duration: Math.max(0.05, Math.min(10, seconds)) };
  }
  return out;
}

export function readSubtitleStyle(raw: Record<string, unknown> | undefined | null): SubtitleStyle {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const anchor = String(r.anchor ?? SUBTITLE_PLACES.bottom.anchor);
  return {
    ...readTextStyle(r, SUBTITLE_DEFAULT_LOOK),
    x: clampCoord(r.x, SUBTITLE_PLACES.bottom.x),
    y: clampCoord(r.y, SUBTITLE_PLACES.bottom.y),
    anchor: anchor === "top" || anchor === "center" ? anchor : "bottom",
    safe_area: r.safe_area == null ? false : Boolean(r.safe_area),
    animation: readAnimationSlots(r.animation),
  };
}

/** 只要外观那部分(交给 TextLook、模板格子)。 */
export function subtitleLook(style: SubtitleStyle): TextStyle {
  return readTextStyle(style, SUBTITLE_DEFAULT_LOOK);
}

/** 锚点那条边换成元素自己的平移:底部锚点往上挪一个框高,居中挪半个,顶部不挪。 */
const ANCHOR_SHIFT: Record<SubtitleAnchor, string> = { bottom: "-100%", center: "-50%", top: "0%" };

/**
 * 字幕框摆在哪儿:left / top 是锚点,再按锚点那条边平移自己。开了安全区时整框拉进避让区 —— 框有多大排出来才知道,所以
 * 写成 CSS 的 max / min,由浏览器拿框自己的宽高(百分比)去算;框比安全区还宽 / 高时贴住左上角。
 * `moving` 是动效此刻的变换(位移是半帧单位),叠在定位后面。
 */
export function subtitlePlacementCss(
  style: Pick<SubtitleStyle, "x" | "y" | "anchor" | "safe_area">,
  size: { width: number; height: number },
  moving: Pick<Transform, "x" | "y" | "scale" | "rotation" | "opacity"> = { x: 0, y: 0, scale: 1, rotation: 0, opacity: 1 },
): React.CSSProperties {
  const [left, top] = [0.5 + style.x * 0.5, 0.5 + style.y * 0.5];
  //: 横竖都用 cqw(画幅宽的百分之一)记长度:画幅怎么缩放都对。
  const across = (share: number) => `${share * 100}cqw`;
  const down = (share: number) => across((share * size.height) / Math.max(size.width, 1));
  const insets = subtitleSafeInsets(size.width, size.height);
  const kept = (shift: string, low: string, high: string) => (style.safe_area ? `max(${low}, min(calc(${high} - 100%), ${shift}))` : shift);
  const x = kept("-50%", across(insets.left - left), across(1 - insets.right - left));
  const y = kept(ANCHOR_SHIFT[style.anchor], down(insets.top - top), down(1 - insets.bottom - top));
  return {
    position: "absolute",
    left: `${left * 100}%`,
    top: `${top * 100}%`,
    transform: `translate(calc(${x} + ${across(moving.x * 0.5)}), calc(${y} + ${down(moving.y * 0.5)})) scale(${moving.scale}) rotate(${moving.rotation}deg)`,
    transformOrigin: "center",
    opacity: moving.opacity,
  };
}

/** Target languages offered wherever translation appears (Google codes; the AI path takes the
    same codes as hints). Shared so the transcript and subtitle panels cannot drift apart. */
export const TRANSLATE_LANGS = ["en", "zh-CN", "zh-TW", "ja", "ko", "fr", "de", "es", "ru"] as const;
