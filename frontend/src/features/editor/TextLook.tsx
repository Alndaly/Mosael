import type React from "react";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

import { WHOLE_TEXT, type GlyphPhase, type GlyphPose } from "@/features/editor/textAnimation";
import { emphasisSegments, fitFontSize, textLookCss, type EmphasisSegment, type TextLayout, type TextStyle } from "@/features/editor/textStyle";

/**
 * 一条花字 / 一框字幕的外观(ADR 0117 §2、§3)。**监视器和导出用的是这同一个组件**:导出时无头 Chromium 打开 `text-raster.html`
 * (`src/textRaster/main.tsx`),用它把每条字渲成透明 PNG —— 外观不会有第二份实现。
 *
 * 结构:底框(可选) → 一个相对定位的字块,里面「描边 + 投影」那层垫在下面,填充层(纯色或渐变)盖在上面。
 * `glyphs` 给逐字入场用:没轮到的字照样占位(visibility: hidden),还在路上的字各按自己的姿势画,已经出来的字不会随后面的字挪动。
 * 文字里的 `**词**` 只换高亮色,标记本身不画(ADR 0117 §6)。
 */
export type TextLookProps = {
  style: TextStyle;
  frameWidth: number;
  text: string;
  glyphs?: GlyphPhase;
  /** 字幕的排版(会折行);花字不给。 */
  layout?: TextLayout;
} & Omit<React.HTMLAttributes<HTMLDivElement>, "style" | "children"> & {
    /** 叠在底框样式之前的外层样式(监视器里是定位 / 变换)。 */
    containerStyle?: React.CSSProperties;
  };

export function TextLook({ style, frameWidth, text, glyphs = WHOLE_TEXT, layout, containerStyle, ...rest }: TextLookProps) {
  const [fontPx, setFontPx] = useState(() => fitFontSize(style, frameWidth, text, layout));
  useEffect(() => {
    let alive = true;
    const apply = () => {
      if (alive) setFontPx(fitFontSize(style, frameWidth, text, layout));
    };
    apply();
    const fonts = typeof document !== "undefined" ? document.fonts : undefined;
    if (fonts?.ready) void fonts.ready.then(apply);
    return () => {
      alive = false;
    };
  }, [style, frameWidth, text, layout]);
  const effective = fontPx === style.font_size ? style : { ...style, font_size: fontPx };
  const css = textLookCss(effective, frameWidth, layout);
  const segments = emphasisSegments(text);
  //: 渐变填充是 `background-clip: text` + 透明字色,子段的 color 盖不过它;重点词要把填充色一起改掉。
  const fillEmphasis: React.CSSProperties = style.gradient
    ? { color: style.emphasis_color, WebkitTextFillColor: style.emphasis_color }
    : { color: style.emphasis_color };
  const underEmphasis: React.CSSProperties = { color: style.emphasis_color };
  const runs = glyphRuns([...segments.map((segment) => segment.text).join("")], glyphs);
  const line = useGlyphPivots();
  const layer = (look: React.CSSProperties, emphasis: React.CSSProperties, decorative?: true) => (
    <>
      <span aria-hidden={decorative} style={look}>{glyphNodes(segments, runs, "settled", emphasis)}</span>
      {glyphs.settling.map((pose, index) => (
        <span key={index} aria-hidden style={{ ...look, ...poseCss(pose, index) }}>
          {glyphNodes(segments, runs, index, emphasis)}
        </span>
      ))}
    </>
  );
  return (
    <div {...rest} style={{ ...containerStyle, ...css.box }}>
      <span ref={line} className="relative block">
        {css.under && layer(css.under, underEmphasis, true)}
        {layer(css.fill, fillEmphasis)}
      </span>
    </div>
  );
}

const pivotVar = (index: number) => `--glyph-pivot-${index}`;

/** 一个还在路上的字:整行的一份拷贝,只露出它,绕着它的中心动。 */
function poseCss(pose: GlyphPose, index: number): React.CSSProperties {
  return {
    position: "absolute",
    inset: 0,
    transformOrigin: `var(${pivotVar(index)})`,
    transform: `translate(${pose.x}em, ${pose.y}em) rotate(${pose.rotation}deg) scale(${pose.scale})`,
    opacity: pose.opacity,
  };
}

/**
 * 量出每个还在路上的字的中心,写成这一行上的 CSS 变量。记百分比:画幅缩放时不用重量。
 * 用 offset* 而不用 getBoundingClientRect:后者带着片段自己的旋转和缩放。
 */
function useGlyphPivots(): React.RefObject<HTMLSpanElement | null> {
  const line = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    let alive = true;
    const measure = () => {
      const el = line.current;
      if (!alive || !el) return;
      for (const glyph of el.querySelectorAll<HTMLElement>("[data-moving-glyph]")) {
        const x = (glyph.offsetLeft + glyph.offsetWidth / 2) / (el.offsetWidth || 1);
        const y = (glyph.offsetTop + glyph.offsetHeight / 2) / (el.offsetHeight || 1);
        el.style.setProperty(pivotVar(Number(glyph.dataset.movingGlyph)), `${x * 100}% ${y * 100}%`);
      }
    };
    measure();
    // 字体到了宽度会变,再量一次。
    const fonts = typeof document !== "undefined" ? document.fonts : undefined;
    if (fonts?.ready) void fonts.ready.then(measure);
    return () => {
      alive = false;
    };
  });
  return line;
}

/** 一小截字,和它此刻的样子:已经落定、没轮到(占位不画)、或者是第几个还在路上的。 */
type GlyphRun = { text: string; state: "settled" | "hidden" | number };

/**
 * 把一句话按此刻的样子切成几截。按**可见**字(去掉 `**`)计数,从左到右:落定的、还在路上的、没轮到的。
 */
function glyphRuns(chars: string[], { shown, settling }: GlyphPhase): GlyphRun[] {
  const visible = shown ?? chars.length;
  let at = visible - settling.reduce((sum, pose) => sum + pose.chars, 0);
  const runs: GlyphRun[] = [{ text: chars.slice(0, at).join(""), state: "settled" }];
  settling.forEach((pose, index) => {
    runs.push({ text: chars.slice(at, at + pose.chars).join(""), state: index });
    at += pose.chars;
  });
  runs.push({ text: chars.slice(visible).join(""), state: "hidden" });
  return runs.filter((run) => run.text !== "");
}

/**
 * 画一整行,只露出 `showing` 那些字,其余的占着位置不画。重点词那段换色。
 *
 * 还在路上的字**不能**从行里拿出来单独动:那样它和左右的字距微调就断了,落定时又接上 —— 每落一个字,整行都被挤得左右晃一两个
 * 像素。所以每一份都是同一整行,字的位置、折行、渐变和落定之后完全一样。
 */
function glyphNodes(
  segments: EmphasisSegment[], runs: GlyphRun[], showing: "settled" | number, emphasisStyle: React.CSSProperties,
): ReactNode {
  let run = 0;
  let used = 0;
  return segments.map((segment, index) => {
    const parts: ReactNode[] = [];
    let left = segment.text;
    while (left && run < runs.length) {
      const { text, state } = runs[run];
      const piece = left.slice(0, text.length - used);
      parts.push(
        state === showing ? (
          piece
        ) : (
          <span
            key={parts.length}
            className="invisible"
            data-moving-glyph={showing === "settled" && typeof state === "number" ? state : undefined}
          >
            {piece}
          </span>
        ),
      );
      left = left.slice(piece.length);
      used += piece.length;
      if (used === text.length) {
        run += 1;
        used = 0;
      }
    }
    return (
      <span key={index} style={segment.emphasis ? emphasisStyle : undefined}>
        {parts}
      </span>
    );
  });
}
