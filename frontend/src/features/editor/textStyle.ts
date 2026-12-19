import type React from "react";

import type { Transform } from "@/features/editor/TransformOverlay";

/**
 * 花字(独立文本元素)的逐条外观(ADR 0117 §2 的 TextLook)。区别于序列级统一、底部的字幕(SubtitleStyle):每条花字自带
 * 一套样式,并用 transform 任意定位/缩放/旋转/打关键帧。
 *
 * **预览和导出画的是同一个组件**:监视器里是 `TextLook`,导出时无头 Chromium 打开 `text-raster.html`,
 * 用同一个组件把每条字渲成透明 PNG(`backend/app/media/text_render.py`)。外观只在这一个文件里写一次。
 * 字号 / 描边 / 阴影是原生帧像素;渐变角度是度;底框的圆角、内边距与字间距按字号(em)算,换字号不用重调。
 */
export type TextGradient = { from: string; to: string; angle: number };
export type TextBox = { color: string; opacity: number; radius: number; padding_x: number; padding_y: number };

export type TextStyle = {
  font_size: number; // 原生帧像素;预览按 frame 宽度换算成 cqw
  color: string;
  emphasis_color: string; // 文字里 **词** 标出的重点词换这个颜色(ADR 0117 §6)
  stroke_color: string;
  stroke_width: number;
  shadow: number;
  shadow_color: string;
  bold: boolean;
  italic: boolean;
  align: "left" | "center" | "right";
  letter_spacing: number; // em
  /** 行高倍数;未写时沿用 1.2(cwq 盒子的默认值)。 */
  line_height?: number;
  /** 最大宽度占画幅比例(0 = 不限制);>0 时自动折行。 */
  max_width?: number;
  /** 超出 max_width 时自动缩小字号(导出与预览同一个测量函数)。 */
  auto_shrink?: boolean;
  gradient: TextGradient | null; // 有渐变时填充用它,color 只是兜底
  box: TextBox | null; // 底框(标签 / 气泡);有底框时阴影投在框上
  font_family: string; // CSS 字体栈;上传字体时为 uploadedFontStack(family)
  font_id: string; // 上传字体 id;"" = 内置字体栈(与字幕 font_id 同源)
};

export const DEFAULT_TEXT_STYLE: TextStyle = {
  font_size: 48,
  color: "#ffffff",
  emphasis_color: "#ffd166",
  stroke_color: "#000000",
  stroke_width: 0,
  shadow: 0,
  shadow_color: "#000000",
  bold: true,
  italic: false,
  align: "center",
  letter_spacing: 0,
  gradient: null,
  box: null,
  font_family: "",
  font_id: "",
};

const HEX = /^#[0-9a-fA-F]{6}$/;

function clampNumber(raw: unknown, lo: number, hi: number, fallback: number): number {
  if (typeof raw === "boolean") return fallback;
  const value = Number(raw);
  return raw != null && raw !== "" && Number.isFinite(value) ? Math.max(lo, Math.min(hi, value)) : fallback;
}

function hexOr(raw: unknown, fallback: string): string {
  const value = String(raw ?? "").trim();
  return HEX.test(value) ? value : fallback;
}

function readGradient(raw: unknown): TextGradient | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  const from = String(r.from ?? "").trim();
  const to = String(r.to ?? "").trim();
  if (!HEX.test(from) || !HEX.test(to)) return null;
  return { from, to, angle: clampNumber(r.angle, 0, 360, 90) };
}

function readBox(raw: unknown): TextBox | null {
  if (!raw || typeof raw !== "object") return null;
  const r = raw as Record<string, unknown>;
  const color = String(r.color ?? "").trim();
  if (!HEX.test(color)) return null;
  return {
    color,
    opacity: clampNumber(r.opacity, 0, 1, 1),
    radius: clampNumber(r.radius, 0, 1, 0.2),
    padding_x: clampNumber(r.padding_x, 0, 1, 0.3),
    padding_y: clampNumber(r.padding_y, 0, 1, 0.15),
  };
}

/** 一段可见文字,`emphasis` 说明它是不是 `**词**` 标出的重点词。 */
export type EmphasisSegment = { text: string; emphasis: boolean };

/**
 * 字幕 / 花字文字里的重点词(ADR 0117 §6):`**词**` 只换颜色,**标记本身不显示**、也不占排版。
 * 没有配对的 `**` 按普通文字原样留着(用户写星号就是星号);`****` 这种空内容同样按普通文字。
 * 后端 libass 回落有同一套切法(render_plan.emphasis_segments)。
 */
export function emphasisSegments(text: string): EmphasisSegment[] {
  const out: EmphasisSegment[] = [];
  const push = (value: string, emphasis: boolean) => {
    if (!value) return;
    const last = out[out.length - 1];
    if (last && last.emphasis === emphasis) {
      last.text += value;
      return;
    }
    out.push({ text: value, emphasis });
  };
  let cursor = 0;
  while (cursor < text.length) {
    const open = text.indexOf("**", cursor);
    if (open < 0) {
      push(text.slice(cursor), false);
      break;
    }
    push(text.slice(cursor, open), false);
    const close = text.indexOf("**", open + 2);
    if (close < 0) {
      push(text.slice(open), false);
      break;
    }
    if (close === open + 2) {
      // 中间一个字都没有:这对标记是字面星号,不是重点。
      push("**", false);
      cursor = open + 2;
      continue;
    }
    push(text.slice(open + 2, close), true);
    cursor = close + 2;
  }
  return out;
}

/** 去掉重点标记之后的可见文字(打字机按可见字计数,导出 ASS 的断行也按它量宽)。 */
export function emphasisVisibleText(text: string): string {
  return emphasisSegments(text).map((segment) => segment.text).join("");
}

/**
 * clip.effects.text_style → 归一化后的样式,逐字段回落 `defaults`(字幕传它自己的默认)。
 * 与后端 _read_text_style 由 contracts/text-style-cases.json 钉住。
 */
export function readTextStyle(raw: unknown, defaults: TextStyle = DEFAULT_TEXT_STYLE): TextStyle {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const d = defaults;
  const align = String(r.align ?? d.align);
  const style: TextStyle = {
    font_size: clampNumber(r.font_size, 4, 800, d.font_size),
    color: hexOr(r.color, d.color),
    emphasis_color: hexOr(r.emphasis_color, d.emphasis_color),
    stroke_color: hexOr(r.stroke_color, d.stroke_color),
    stroke_width: clampNumber(r.stroke_width, 0, 40, d.stroke_width),
    shadow: clampNumber(r.shadow, 0, 40, d.shadow),
    shadow_color: hexOr(r.shadow_color, d.shadow_color),
    bold: r.bold == null ? d.bold : Boolean(r.bold),
    italic: r.italic == null ? d.italic : Boolean(r.italic),
    align: align === "left" || align === "right" ? align : "center",
    letter_spacing: clampNumber(r.letter_spacing, -0.1, 0.5, d.letter_spacing),
    // 缺的回落默认;写成 null 是「不要」(没有渐变 / 不要底框)。
    gradient: "gradient" in r ? readGradient(r.gradient) : d.gradient,
    box: "box" in r ? readBox(r.box) : d.box,
    font_family: String(r.font_family ?? d.font_family).slice(0, 200),
    font_id: String(r.font_id ?? d.font_id).slice(0, 64),
  };
  if ("line_height" in r) style.line_height = clampNumber(r.line_height, 0.8, 3.0, d.line_height ?? 1.2);
  if ("max_width" in r) style.max_width = clampNumber(r.max_width, 0, 1, d.max_width ?? 0);
  if ("auto_shrink" in r) style.auto_shrink = r.auto_shrink == null ? (d.auto_shrink ?? false) : Boolean(r.auto_shrink);
  return style;
}

/**
 * 套一个花字模板(目录 `text_presets.json`):模板是一整份**外观**,字体、字号、对齐、斜体是这条字自己的,留着;
 * 模板没写到的外观字段回到默认(否则上一个模板的底框、字间距会残留下来)。后端 `text_looks.apply_preset` 同义。
 */
export function applyTextPreset(style: TextStyle, preset: Record<string, unknown>): TextStyle {
  const { font_size, font_family, font_id, align, italic, line_height, max_width, auto_shrink } = style;
  const layout: Record<string, unknown> = {};
  if (line_height !== undefined) layout.line_height = line_height;
  if (max_width !== undefined) layout.max_width = max_width;
  if (auto_shrink !== undefined) layout.auto_shrink = auto_shrink;
  return readTextStyle({ ...preset, ...layout, font_size, font_family, font_id, align, italic });
}

/**
 * 外描边的上限:字形轮廓外那一圈最宽是字号的多少。描边画在字外,再粗字芯也还在;过了这条线,
 * 笔画之间的空隙被糊成一整块,尖角处的斜接尖刺也开始比字还显眼(霞鹜文楷实测)。
 * 后端 render_plan.TEXT_STROKE_MAX_OUTER_RATIO 是同一个数,两份都对着
 * contracts/text-stroke-cases.json 的 max_outer_ratio 测。
 */
export const TEXT_STROKE_MAX_OUTER_RATIO = 0.15;

/**
 * 描边在字形轮廓**外**那一圈的宽度(帧像素)。预览、导出 PNG、libass 回落三条路径都只画这一圈
 * (契约 contracts/text-stroke-cases.json)。
 *
 * stroke_width 是历史上「居中描边」的线宽 —— 一半在字外、一半压进字里,细笔画字体的白芯因此被
 * 吃掉。外圈取它的一半,正好是那时向外伸出的部分:已有花字的外轮廓不动,还回来的只有字芯。
 * 再按字号封顶;超出时按上限画,存储值不动。
 */
export function outerStrokePx(style: Pick<TextStyle, "font_size" | "stroke_width">): number {
  return Math.min(style.stroke_width / 2, style.font_size * TEXT_STROKE_MAX_OUTER_RATIO);
}

/** 描边滑杆的上限:这个字号下还画得出差别的最大存储值(外圈封顶 × 2),最多到原来的 20。 */
export function strokeSliderMax(fontSize: number): number {
  return Math.max(1, Math.min(20, Math.floor(fontSize * TEXT_STROKE_MAX_OUTER_RATIO * 2)));
}

/** 原生帧像素 → 相对帧宽的 cqw(frame 是 container-query 容器),让文字/描边随预览缩放。 */
function cqw(px: number, frameWidth: number): string {
  return `${(px / Math.max(frameWidth, 1)) * 100}cqw`;
}

function rgba(hex: string, alpha: number): string {
  const value = Number.parseInt(hex.slice(1), 16);
  return `rgba(${(value >> 16) & 255},${(value >> 8) & 255},${value & 255},${alpha})`;
}

/** 投影的透明度:历史上花字阴影就是 0.65 的黑。 */
const SHADOW_ALPHA = 0.65;

/**
 * 花字的定位:文字中心放到 transform 位置(与后端 \an5+\pos 一致),再叠加缩放/旋转/透明度。
 * 定位用 left/top 百分比 + translate(-50%,-50%) 做中心锚点。外观见 textLookCss。
 */
export function textPlacementCss(tf: Transform): React.CSSProperties {
  return {
    position: "absolute",
    left: `${(0.5 + tf.x * 0.5) * 100}%`,
    top: `${(0.5 + tf.y * 0.5) * 100}%`,
    transform: `translate(-50%,-50%) scale(${tf.scale}) rotate(${tf.rotation}deg)`,
    transformOrigin: "center",
    opacity: tf.opacity,
  };
}

export type TextLookCss = {
  /** 最外层:字号(底框的 em 按它算)、底框的底色 / 圆角 / 内边距 / 投影。 */
  box: React.CSSProperties;
  /** 字形:排版 + 填充(纯色或渐变)。 */
  fill: React.CSSProperties;
  /** 垫在填充下面的同一串字:描边与投影。没有描边也没有字投影时为 null。 */
  under: React.CSSProperties | null;
};

/**
 * 花字外观 → 三层样式。**填充和描边分两层画**:渐变是 `background-clip: text` 涂在字形里,描边若和它画在同一层,
 * 向内的那半圈会盖住渐变、把字压细;垫在下面的那层只负责「字外一圈 + 投影」,填充层原样盖在上面。
 * 纯色字也走同一个结构,于是描边外圈、投影、渐变的组合都只有一种画法。
 */
/**
 * 字幕独有的排版(ADR 0117 §3):字幕会折行 —— 框最宽多少(帧像素)、行高几倍。花字不折行,不给。
 */
export type TextLayout = { maxWidth: number; lineHeight: number };

export function textLookCss(style: TextStyle, frameWidth: number, layout?: TextLayout): TextLookCss {
  const px = (value: number) => cqw(value, frameWidth);
  const maxWidth = layout?.maxWidth ?? (style.max_width && style.max_width > 0 ? frameWidth * style.max_width : 0);
  const wraps = maxWidth > 0;
  const lineHeight = layout?.lineHeight ?? style.line_height ?? 1.2;
  const shadowCss = (target: "text" | "box") =>
    target === "box"
      ? `0 ${px(style.shadow)} ${px(style.shadow * 1.5)} ${rgba(style.shadow_color, SHADOW_ALPHA)}`
      : `drop-shadow(0 ${px(style.shadow)} ${px(style.shadow * 1.5)} ${rgba(style.shadow_color, SHADOW_ALPHA)})`;
  const outer = outerStrokePx(style);
  const box: React.CSSProperties = {
    fontSize: px(style.font_size),
    lineHeight,
    // 按内容定宽、到最宽处折行(绝对定位的元素默认只拿到包含块剩下的宽度,长句会提前折行)。
    ...(wraps && { width: "max-content", maxWidth: px(maxWidth) }),
    ...(style.box && {
      background: rgba(style.box.color, style.box.opacity),
      borderRadius: `${style.box.radius}em`,
      padding: `${style.box.padding_y}em ${style.box.padding_x}em`,
      boxShadow: style.shadow > 0 ? shadowCss("box") : undefined,
    }),
  };
  const glyphs: React.CSSProperties = {
    display: "block",
    fontWeight: style.bold ? 700 : 400,
    fontStyle: style.italic ? "italic" : "normal",
    fontFamily: style.font_family || undefined,
    textAlign: style.align,
    whiteSpace: wraps ? "pre-wrap" : "pre",
    letterSpacing: style.letter_spacing ? `${style.letter_spacing}em` : undefined,
  };
  const fill: React.CSSProperties = style.gradient
    ? {
        ...glyphs,
        position: "relative",
        color: style.gradient.from,
        backgroundImage: `linear-gradient(${style.gradient.angle}deg, ${style.gradient.from}, ${style.gradient.to})`,
        WebkitBackgroundClip: "text",
        backgroundClip: "text",
        WebkitTextFillColor: "transparent",
      }
    : { ...glyphs, position: "relative", color: style.color };
  const textShadow = style.shadow > 0 && !style.box;
  const under: React.CSSProperties | null =
    outer > 0 || textShadow
      ? {
          ...glyphs,
          position: "absolute",
          inset: 0,
          // 描边居中骑在轮廓上,线宽给外圈的两倍;填充层盖回向内的那一半,只剩字外一圈。
          color: outer > 0 ? style.stroke_color : (style.gradient?.from ?? style.color),
          WebkitTextStrokeWidth: outer > 0 ? px(outer * 2) : undefined,
          WebkitTextStrokeColor: outer > 0 ? style.stroke_color : undefined,
          filter: textShadow ? shadowCss("text") : undefined,
        }
      : null;
  return { box, fill, under };
}

/** 推斜的字比字宽多伸出多少(em):倾角 20°,从基线推到字顶。 */
const SLANT_OVERHANG_EM = 0.35;

/**
 * 导出 PNG 四周要留的边(帧像素):字外的描边、投影都画在排版盒子外面,截图要把它们框进来。
 * 四边相等,文字中心仍在图片中心(导出按中心对位)。倾斜是浏览器把字推斜的,推出去的那一截不算进字宽,也留出来。
 */
export function rasterPadding(style: TextStyle): number {
  const slant = style.italic ? Math.ceil(style.font_size * SLANT_OVERHANG_EM) : 0;
  return Math.max(Math.round(style.shadow * 3), Math.round(outerStrokePx(style) * 2), 6) + slant;
}

type MeasureWidth = (text: string, fontSize: number) => number | null;

function canvasMeasure(style: TextStyle, visible: string, fontSize: number): number | null {
  if (typeof document === "undefined") return null;
  try {
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d");
    if (!ctx) return null;
    const family = style.font_family || "system-ui, sans-serif";
    ctx.font = `${style.italic ? "italic " : ""}${style.bold ? "700 " : "400 "}${fontSize}px ${family}`;
    const width = ctx.measureText(visible).width;
    return width + Math.max(0, [...visible].length - 1) * style.letter_spacing * fontSize;
  } catch {
    return null;
  }
}

/** 超出 max_width 时按最长一行二分缩小字号;没有 max_width、没有 auto_shrink 或无法测量时原样返回。 */
export function fitFontSize(
  style: TextStyle,
  frameWidth: number,
  text: string,
  layout?: TextLayout,
  measure?: MeasureWidth,
): number {
  const maxWidth = layout?.maxWidth ?? (style.max_width && style.max_width > 0 ? frameWidth * style.max_width : 0);
  if (!style.auto_shrink || maxWidth <= 0) return style.font_size;
  const visible = emphasisVisibleText(text);
  const lines = visible.split("\n");
  const widthAt = (size: number): number | null => {
    let widest: number | null = 0;
    for (const line of lines) {
      const width = measure ? measure(line, size) : canvasMeasure(style, line, size);
      if (width == null) return null;
      widest = Math.max(widest ?? 0, width);
    }
    return widest;
  };
  const fits = (size: number) => {
    const width = widthAt(size);
    return width == null ? true : width <= maxWidth;
  };
  if (fits(style.font_size)) return style.font_size;
  let lo = 4;
  let hi = style.font_size;
  for (let step = 0; step < 14; step += 1) {
    const mid = (lo + hi) / 2;
    if (fits(mid)) lo = mid;
    else hi = mid;
  }
  return Math.max(4, Math.floor(lo * 10) / 10);
}
