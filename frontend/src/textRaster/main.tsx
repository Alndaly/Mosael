// 导出时把文字渲成透明 PNG 的那张页(frontend/text-raster.html,ADR 0117 §2)。后端的 TextRasterizer
// (backend/app/media/text_render.py)用无头 Chromium 打开它,调 window.mosaelText.render(...),再截 #el。
// 花字用的是监视器里那**同一个** TextLook 组件 —— 外观只有一份实现,导出和预览逐像素同源。
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "lxgw-wenkai-screen-webfont/lxgwwenkaigbscreen.css";
import "@/design/tokens.css";
import "@/app/styles.css";
import "./textRaster.css";

import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";

import { TextLook } from "@/features/editor/TextLook";
import { rasterPadding, readTextStyle } from "@/features/editor/textStyle";

export type TextRasterSpec = {
  text: string;
  /** clip.effects.text_style 的形状(后端 TextStyleSpec.view(),字号等已按导出画幅缩放)。 */
  style: unknown;
  /** 打字机:只画前几个字;null = 全部。 */
  shown: number | null;
  frameWidth: number;
};

declare global {
  interface Window {
    mosaelText?: {
      render(spec: TextRasterSpec): Promise<void>;
      /** 还没换成 TextLook 的那几种(字幕、AI 标识):后端给一段现成的 CSS。 */
      renderCss(text: string, css: string): Promise<void>;
    };
  }
}

const frame = document.getElementById("frame")!;
const root = createRoot(frame);

async function settle(): Promise<void> {
  // 先强制排一次版再等字体:字体要到排版用上它时才开始加载,之前问 fonts.ready 会立刻放行,
  // 截下来的是回落字体(描边外圈量出来只有一半那次就是这样)。
  void frame.offsetWidth;
  await document.fonts.ready;
  await new Promise((resolve) => requestAnimationFrame(resolve));
}

window.mosaelText = {
  async render(spec) {
    const style = readTextStyle(spec.style);
    frame.style.width = `${spec.frameWidth}px`;
    flushSync(() =>
      root.render(
        // 两种画法各用各的 key:否则 React 复用同一个 #el,renderCss 留下的 cssText(连同会继承的
        // -webkit-text-stroke)会漏进下一条花字 —— 导出时字幕和花字正是交替着画的。
        <div key="look" id="el" style={{ display: "inline-block", padding: rasterPadding(style) }}>
          <TextLook style={style} frameWidth={spec.frameWidth} text={spec.text} shown={spec.shown} />
        </div>,
      ),
    );
    await settle();
  },
  async renderCss(text, css) {
    frame.style.width = "";
    flushSync(() =>
      root.render(
        <div
          key="css"
          id="el"
          // cssText 整段交给浏览器:字体栈里带引号("Inter Variable"),拼进属性会提前闭合。
          ref={(el) => {
            if (el) el.style.cssText = css;
          }}
        >
          {text}
        </div>,
      ),
    );
    await settle();
  },
};
