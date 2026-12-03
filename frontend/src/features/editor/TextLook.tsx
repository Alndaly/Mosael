import type React from "react";

import { textLookCss, type TextLayout, type TextStyle } from "@/features/editor/textStyle";

/**
 * 一条花字 / 一框字幕的外观(ADR 0117 §2、§3)。**监视器和导出用的是这同一个组件**:导出时无头 Chromium 打开 `text-raster.html`
 * (`src/textRaster/main.tsx`),用它把每条字渲成透明 PNG —— 外观不会有第二份实现。
 *
 * 结构:底框(可选) → 一个相对定位的字块,里面「描边 + 投影」那层垫在下面,填充层(纯色或渐变)盖在上面。
 * `shown` 给打字机用:只画前几个字,其余的字照样占位(visibility: hidden),已经出来的字不会随后面的字挪动。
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
  const css = textLookCss(style, frameWidth, layout);
  const glyphs = revealed(text, shown);
  return (
    <div {...rest} style={{ ...containerStyle, ...css.box }}>
      <span className="relative block">
        {css.under && (
          <span aria-hidden style={css.under}>
            {glyphs}
          </span>
        )}
        <span style={css.fill}>{glyphs}</span>
      </span>
    </div>
  );
}

function revealed(text: string, shown: number | null): React.ReactNode {
  if (shown == null) return text;
  const chars = [...text];
  if (shown >= chars.length) return text;
  return (
    <>
      {chars.slice(0, shown).join("")}
      <span className="invisible">{chars.slice(shown).join("")}</span>
    </>
  );
}
