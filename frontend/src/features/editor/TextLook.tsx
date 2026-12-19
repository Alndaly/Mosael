import type React from "react";
import { useEffect, useState, type ReactNode } from "react";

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
  //: 还在路上的字自己成一块(inline-block),父级裁在字形里的渐变涂不进去 —— 那几个字自己带一份。
  const movingFill: React.CSSProperties | undefined = style.gradient
    ? { backgroundImage: css.fill.backgroundImage, WebkitBackgroundClip: "text", backgroundClip: "text" }
    : undefined;
  const fillEmphasis: React.CSSProperties = style.gradient
    ? { color: style.emphasis_color, WebkitTextFillColor: style.emphasis_color }
    : { color: style.emphasis_color };
  const underEmphasis: React.CSSProperties = { color: style.emphasis_color };
  return (
    <div {...rest} style={{ ...containerStyle, ...css.box }}>
      <span className="relative block">
        {css.under && (
          <span aria-hidden style={css.under}>
            {glyphNodes(segments, glyphs, underEmphasis)}
          </span>
        )}
        <span style={css.fill}>{glyphNodes(segments, glyphs, fillEmphasis, movingFill)}</span>
      </span>
    </div>
  );
}

/** 一小截字,和它此刻怎么画:已经落定、还在路上(带姿势)、没轮到(占位不画)。 */
type GlyphRun = { text: string; state: "settled" | "hidden" | GlyphPose };

/**
 * 把一句话按此刻的样子切成几截。按**可见**字(去掉 `**`)计数,从左到右:落定的、还在路上的、没轮到的。
 */
function glyphRuns(chars: string[], { shown, settling }: GlyphPhase): GlyphRun[] {
  const visible = shown ?? chars.length;
  let at = visible - settling.reduce((sum, pose) => sum + pose.chars, 0);
  const runs: GlyphRun[] = [{ text: chars.slice(0, at).join(""), state: "settled" }];
  for (const pose of settling) {
    runs.push({ text: chars.slice(at, at + pose.chars).join(""), state: pose });
    at += pose.chars;
  }
  runs.push({ text: chars.slice(visible).join(""), state: "hidden" });
  return runs.filter((run) => run.text !== "");
}

/**
 * 分段画字:重点词那段换色,段内再按逐字入场的进度切。底框一开始就是整句那么宽(没轮到的字占着位置)。
 */
function glyphNodes(
  segments: EmphasisSegment[], glyphs: GlyphPhase, emphasisStyle: React.CSSProperties, movingStyle?: React.CSSProperties,
): ReactNode {
  const runs = glyphRuns([...segments.map((segment) => segment.text).join("")], glyphs);
  let run = 0;
  let used = 0;
  return segments.map((segment, index) => {
    const parts: ReactNode[] = [];
    let left = segment.text;
    while (left && run < runs.length) {
      const { text, state } = runs[run];
      const piece = left.slice(0, text.length - used);
      parts.push(<GlyphPiece key={parts.length} text={piece} state={state} movingStyle={segment.emphasis ? undefined : movingStyle} />);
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

function GlyphPiece({ text, state, movingStyle }: GlyphRun & { movingStyle?: React.CSSProperties }) {
  if (state === "settled") return text;
  if (state === "hidden") return <span className="invisible">{text}</span>;
  // 空白不动:单独成块的空格会塌掉宽度,换行符成了块就不换行了。
  return text.split(/(\s+)/).map((piece, index) =>
    piece === "" || /^\s/.test(piece) ? (
      piece
    ) : (
      <span
        key={index}
        style={{
          ...movingStyle,
          display: "inline-block",
          transform: `translate(${state.x}em, ${state.y}em) rotate(${state.rotation}deg) scale(${state.scale})`,
          opacity: state.opacity,
        }}
      >
        {piece}
      </span>
    ),
  );
}
