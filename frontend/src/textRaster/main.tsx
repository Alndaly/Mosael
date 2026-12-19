// 导出时把文字渲成透明 PNG 的那张页(frontend/text-raster.html,ADR 0117 §2)。后端的 TextRasterizer
// (backend/app/media/text_render.py)用无头 Chromium 打开它,调 window.mosaelText.render(...),再截 #el。
// 花字和字幕用的都是监视器里那**同一个** TextLook 组件 —— 外观只有一份实现,导出和预览逐像素同源。
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "lxgw-wenkai-screen-webfont/lxgwwenkaigbscreen.css";
import "@/design/tokens.css";
import "@/app/styles.css";
import "./textRaster.css";

import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";

import { TextLook } from "@/features/editor/TextLook";
import type { GlyphPhase } from "@/features/editor/textAnimation";
import { rasterPadding, readTextStyle, type TextLayout } from "@/features/editor/textStyle";

export type TextRasterSpec = {
  text: string;
  /** clip.effects.text_style 的形状(后端 TextStyleSpec.view(),字号等已按导出画幅缩放)。 */
  style: unknown;
  /** 逐字入场的这一步:哪几个字在场、各是什么姿势。 */
  glyphs: GlyphPhase;
  frameWidth: number;
  /** 字幕的排版(最宽多少帧像素、行高);花字是 null。 */
  layout: TextLayout | null;
};

declare global {
  interface Window {
    mosaelText?: {
      /** 登记这次渲染用到的上传字体(主窗口里是 FontFaces 在做),等它们都加载完。读不了的字体直接报错,不悄悄换一种字。 */
      loadFonts(fonts: Array<{ family: string; url: string }>): Promise<void>;
      /** 回截图四周那圈边宽(像素,留给描边、投影和伸出行框的字):按框定位的字幕要减掉它。 */
      render(spec: TextRasterSpec): Promise<number>;
      /** 不是 TextLook 的那一种(「AI 生成」标识):后端给一段现成的 CSS。 */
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
  // auto_shrink 在字体就绪后重算一次字号;再等一帧让 React 提交新的尺寸再截图。
  await new Promise((resolve) => requestAnimationFrame(resolve));
}

/**
 * 字伸出排版盒子多远(帧像素,四边取最大)。行高压到 1 时,逗号和 g / y 的下半截落在行框外面;
 * 正在落下的字还放大着。截图按盒子裁,不量出来就把它们切掉了。
 */
function glyphReach(look: Element): number {
  const box = look.getBoundingClientRect();
  const range = document.createRange();
  const texts = document.createTreeWalker(look, NodeFilter.SHOW_TEXT);
  let reach = 0;
  while (texts.nextNode()) {
    // 占着位置不画的字不算:逐字入场时,每个在动的字都是放大着的一整行,只露出它自己。
    if (getComputedStyle(texts.currentNode.parentElement!).visibility === "hidden") continue;
    range.selectNodeContents(texts.currentNode);
    for (const glyphs of range.getClientRects()) {
      reach = Math.max(reach, box.left - glyphs.left, box.top - glyphs.top, glyphs.right - box.right, glyphs.bottom - box.bottom);
    }
  }
  return Math.ceil(reach);
}

window.mosaelText = {
  async loadFonts(fonts) {
    await Promise.all(
      fonts.map(async ({ family, url }) => document.fonts.add(await new FontFace(family, `url(${JSON.stringify(url)})`).load())),
    );
  },
  async render(spec) {
    const style = readTextStyle(spec.style);
    frame.style.width = `${spec.frameWidth}px`;
    flushSync(() =>
      root.render(
        // 两种画法各用各的 key:否则 React 复用同一个 #el,renderCss 留下的 cssText(连同会继承的
        // -webkit-text-stroke)会漏进下一条花字 —— 导出时字幕和花字正是交替着画的。
        <div key="look" id="el" style={{ display: "inline-block" }}>
          <TextLook style={style} frameWidth={spec.frameWidth} text={spec.text} glyphs={spec.glyphs} layout={spec.layout ?? undefined} />
        </div>,
      ),
    );
    await settle();
    const el = document.getElementById("el")!;
    const padding = rasterPadding(style) + glyphReach(el.firstElementChild!);
    el.style.padding = `${padding}px`;
    return padding;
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
