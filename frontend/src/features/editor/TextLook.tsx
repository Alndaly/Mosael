import type React from "react";
import { useEffect, useState, type ReactNode } from "react";

import { emphasisSegments, fitFontSize, textLookCss, type EmphasisSegment, type TextLayout, type TextStyle } from "@/features/editor/textStyle";

/**
 * 一条花字 / 一框字幕的外观(ADR 0117 §2、§3)。**监视器和导出用的是这同一个组件**:导出时无头 Chromium 打开 `text-raster.html`
 * (`src/textRaster/main.tsx`),用它把每条字渲成透明 PNG —— 外观不会有第二份实现。
 *
 * 结构:底框(可选) → 一个相对定位的字块,里面「描边 + 投影」那层垫在下面,填充层(纯色或渐变)盖在上面。
 * `shown` 给打字机用:只画前几个字,其余的字照样占位(visibility: hidden),已经出来的字不会随后面的字挪动。
 * 文字里的 `**词**` 只换高亮色,标记本身不画(ADR 0117 §6)。
 */
export type TextLookProps = {
  style: TextStyle;
  frameWidth: number;
  text: string;
  shown?: number | null;
  /** 字幕的排版(会折行);花字不给。 */
  layout?: TextLayout;
} & Omit<React.HTMLAttributes<HTMLDivElement>, "style" | "children"> & {
    /** 叠在底框样式之前的外层样式(监视器里是定位 / 变换)。 */
    containerStyle?: React.CSSProperties;
  };

export function TextLook({ style, frameWidth, text, shown = null, layout, containerStyle, ...rest }: TextLookProps) {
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
  return (
    <div {...rest} style={{ ...containerStyle, ...css.box }}>
      <span className="relative block">
        {css.under && (
          <span aria-hidden style={css.under}>
            {glyphNodes(segments, shown, underEmphasis)}
          </span>
        )}
        <span style={css.fill}>{glyphNodes(segments, shown, fillEmphasis)}</span>
      </span>
    </div>
  );
}

/**
 * 分段画字。`shown` 按**可见**字(去掉 `**`)计数:重点词那段也只画已经到的那几个,
 * 其余照样占位,底框一开始就是整句那么宽。
 */
function glyphNodes(segments: EmphasisSegment[], shown: number | null, emphasisStyle: React.CSSProperties): ReactNode {
  let remaining = shown;
  return segments.map((segment, index) => {
    let body: ReactNode = segment.text;
    if (remaining != null) {
      const chars = [...segment.text];
      if (remaining <= 0) {
        body = <span className="invisible">{segment.text}</span>;
      } else if (remaining < chars.length) {
        body = (
          <>
            {chars.slice(0, remaining).join("")}
            <span className="invisible">{chars.slice(remaining).join("")}</span>
          </>
        );
      }
      remaining -= chars.length;
    }
    return (
      <span key={index} style={segment.emphasis ? emphasisStyle : undefined}>
        {body}
      </span>
    );
  });
}
