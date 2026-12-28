/**
 * 语义色的对比度:正文不低于 4.5:1,焦点不低于 3:1,点阵这类底纹允许 1.3–1.8。
 *
 * 颜色是写在 tokens.css 里的数字。改一个前景色、或给按钮换一组前景 / 底色,屏幕上未必看得出,
 * 可读性却已经没了。这条把**算出来的对比度**钉住,不靠「看着还行」。
 *
 * 三档,按用途分:
 *
 * - **正文** ≥ 4.5:1 —— 浅 / 深两套主题都算;每个内容面和浮起面都走一遍
 *   (背景、卡片、浮层、次级底、字段、两种面板),以及剪辑时间线四类片段的标签和刻度,
 *   免得只在背景上够、换个面就不够。success / warning 也得在浮层上站得住。
 * - **聚焦环与勾选控件** ≥ 3:1。常态字段描边和分隔线按层级控制强度。
 * - **底纹** 1.3–1.8 —— 画布点阵对底色:下限是「看得见」,上限是「只是底纹,别抢线」;
 *   连线对底色 ≥ 3:1,对点阵还要 ≥ 2:1(线不能糊进点里)。
 *
 * 另外两条不是对比度,是「别混成一种」:「运行走过」的线不许和真 / 假、数据线、警示同色;
 * 「要改的那一块」的蒙版色在浅 / 深主题里各是一个十六进制值,而且两条值不同 —— 它当着主题色用,
 * 同一个红就等于没跟主题走(见 lib/maskPixels 的 MASK_TINT_TOKEN)。
 */
// 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
export const RATCHET = true;
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { MASK_TINT_TOKEN } from "@/lib/maskPixels";

const css = readFileSync(join(import.meta.dirname, "tokens.css"), "utf8");

function block(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`${escaped} \\{([\\s\\S]*?)\\n\\s*\\}`));
  if (!match) throw new Error(`Missing ${selector} token block`);
  return match[1];
}

function token(source: string, name: string): string {
  const match = source.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`));
  if (!match) throw new Error(`Missing or non-hex --${name}`);
  return match[1];
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((offset) => Number.parseInt(hex.slice(offset, offset + 2), 16) / 255);
  const linear = channels.map((channel) => channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4);
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (light + 0.05) / (dark + 0.05);
}

/** 半透明前景色叠在表面上的实际颜色(和浏览器 color-mix 的 sRGB 合成一致)。 */
function composite(foreground: string, background: string, alpha: number): string {
  const fg = [1, 3, 5].map((offset) => Number.parseInt(foreground.slice(offset, offset + 2), 16));
  const bg = [1, 3, 5].map((offset) => Number.parseInt(background.slice(offset, offset + 2), 16));
  return `#${fg.map((channel, index) => Math.round(channel * alpha + bg[index] * (1 - alpha)).toString(16).padStart(2, "0")).join("")}`;
}

describe("semantic status colors", () => {
  it("exports warning and keeps success/warning readable on light and dark popovers", () => {
    expect(css).toContain("--color-warning: var(--warning)");

    for (const theme of [block(":root"), block(".dark")]) {
      const surface = token(theme, "popover");
      expect(contrast(token(theme, "success"), surface)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(token(theme, "warning"), surface)).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("keeps small badge surfaces distinct from every surface and their text readable", () => {
    const alpha = Number(css.match(/--badge:\s*color-mix\(in srgb, var\(--foreground\) (\d+)%, transparent\)/)![1]) / 100;
    for (const theme of [block(":root"), block(".dark")]) {
      const surfaces = ["background", "card", "popover", "panel-subtle", "secondary", "panel-inset"];
      for (const surface of surfaces) {
        const fill = composite(token(theme, "foreground"), token(theme, surface), alpha);
        expect(contrast(fill, token(theme, surface)), `badge on ${surface}`).toBeGreaterThanOrEqual(1.18);
        expect(contrast(token(theme, "secondary-foreground"), fill), `badge text on ${surface}`).toBeGreaterThanOrEqual(4.5);
      }
      const selected = composite(token(theme, "primary"), token(theme, "card"), 0.08);
      const selectedFill = composite(token(theme, "foreground"), selected, alpha);
      expect(contrast(selectedFill, selected), "badge on selected row").toBeGreaterThanOrEqual(1.18);
      expect(contrast(token(theme, "secondary-foreground"), selectedFill), "badge text on selected row").toBeGreaterThanOrEqual(4.5);
    }
  });

  it("keeps strong content rules visible on cards and modals", () => {
    for (const theme of [block(":root"), block(".dark")]) {
      for (const surface of ["card", "modal-solid"]) {
        expect(contrast(token(theme, "border-strong"), token(theme, surface)), `strong rule on ${surface}`).toBeGreaterThanOrEqual(1.4);
      }
    }
  });

  for (const selector of [":root", ".dark"]) {
    const theme = block(selector);
    const color = (name: string) => token(theme, name);
    const worstBackdrop = selector === ":root" ? "#000000" : "#ffffff";
    const surfaces = ["background", "card", "popover", "secondary", "field", "muted", "accent",
      "panel-subtle", "panel-inset", "modal-solid", "canvas-window-solid"];

    function readable(label: string, fill: string, muted = "muted-foreground") {
      for (const name of ["foreground", muted, "primary", "success", "warning", "destructive"]) {
        expect.soft(contrast(color(name), fill), `${name} on ${label}`).toBeGreaterThanOrEqual(4.5);
      }
      for (const edge of ["input", "ring"]) {
        expect.soft(contrast(color(edge), fill), `${edge} on ${label}`).toBeGreaterThanOrEqual(3);
      }
    }

    it(`${selector} keeps resting fields quiet and focus distinct`, () => {
      for (const surface of surfaces) {
        readable(surface, color(surface));
      }
      for (const surface of ["field", "card", "background", "modal-solid", "popover"]) {
        const edge = contrast(color("field-border"), color(surface));
        expect(edge, surface).toBeGreaterThanOrEqual(1.3);
        expect(edge, surface).toBeLessThan(2.5);
        expect(edge, surface).toBeLessThan(contrast(color("ring"), color(surface)));
      }
    });

    it(`${selector} keeps content readable with the most transparent wallpaper setting`, () => {
      const glass = block(selector === ":root" ? ':root[data-appearance="glass"]' : ':root[data-appearance="glass"].dark');
      function glassSurface(name: string, backdrop: string) {
        const [, tint, opacity] = glass.match(new RegExp(`--${name}: color-mix[(]in srgb, (#[a-f0-9]+) var[(](--glass-[a-z]+-opacity)[)]`))!;
        const [, base, scale] = css.match(new RegExp(`${opacity}: calc[(]([0-9]+)% [+] var[(]--app-surface-opacity, [0-9.]+[)] [*] ([0-9]+)%[)]`))!;
        return composite(tint, backdrop, (Number(base) + 0.35 * Number(scale)) / 100);
      }
      for (const surface of ["background", "panel", "panel-inset", "popover", "ruler-bg"]) {
        readable(surface, glassSurface(surface, worstBackdrop), "overlay-muted-foreground");
      }
      expect(block(':root[data-appearance="glass"]')).toContain("--muted-foreground: var(--overlay-muted-foreground)");
    });

    it(`${selector} keeps floating surfaces readable over opposite-color content`, () => {
      for (const name of ["modal-tint", "canvas-window-tint"]) {
        const [, r, g, b, alpha] = theme.match(new RegExp(`--${name}: rgb[(]([0-9]+) ([0-9]+) ([0-9]+) / ([0-9.]+)[)]`))!;
        const tint = "#" + [r, g, b].map((v) => Number(v).toString(16).padStart(2, "0")).join("");
        const surface = composite(tint, worstBackdrop, Number(alpha));
        readable(name, surface, name === "modal-tint" ? "muted-foreground" : "overlay-muted-foreground");
        if (name === "canvas-window-tint") {
          expect(block(".canvas-overlay-surface")).toContain("--muted-foreground: var(--overlay-muted-foreground)");
          expect(block(":root")).toContain("--modal-input: var(--field-border)");
        }
      }
    });

    it(`${selector} keeps segmented labels, pressed edges and status badges legible`, () => {
      expect(contrast(color("accent-foreground"), color("card"))).toBeGreaterThanOrEqual(4.5);
      expect(contrast(color("card"), color("panel-inset"))).toBeLessThan(1.4);
      expect(contrast(color("primary"), color("accent"))).toBeGreaterThanOrEqual(3);
      for (const name of ["action", "primary", "accent", "destructive", "warning"]) {
        expect(contrast(color(name + "-foreground"), color(name)), name).toBeGreaterThanOrEqual(4.5);
      }
      for (const name of ["primary", "success", "warning", "destructive"]) {
        const fill = css.match(new RegExp(`--color-${name}-soft: color-mix[(]in srgb, var[(]--${name}[)] ([0-9]+)%, var[(]--surface-solid[)][)]`));
        expect(fill, name).toBeTruthy();
        const soft = composite(color(name), color("surface-solid"), Number(fill![1]) / 100);
        expect(contrast(color(name), soft), `${name} on its own tint`).toBeGreaterThanOrEqual(4.5);
        for (const base of ["card", "popover", "panel-inset", "accent"]) {
          const tint = composite(color(name), color(base), 0.15);
          expect.soft(contrast(color(name), tint), `${name} tint on ${base}`).toBeGreaterThanOrEqual(4.5);
        }
      }
    });

    it(`${selector} keeps timeline labels and ticks visible`, () => {
      for (const kind of ["video", "audio", "subtitle", "overlay"]) {
        expect(contrast(color(`track-${kind}-text`), color(`track-${kind}-bg`)), kind).toBeGreaterThanOrEqual(4.5);
      }
      expect(contrast(color("ruler-text"), color("ruler-bg"))).toBeGreaterThanOrEqual(4.5);
      expect(contrast(color("ruler-tick"), color("ruler-bg"))).toBeGreaterThanOrEqual(3);
    });
  }

  it("画布上连线压得住点阵:点阵是底纹,连线对底色 ≥3:1、对点阵也拉得开", () => {
    //: 此前点阵是 xyflow 默认的 #91919a、线是 --border-strong,深色主题下线比点还暗 —— 线糊进了点里。
    for (const theme of [block(":root"), block(".dark")]) {
      const paper = token(theme, "background");
      const dot = contrast(token(theme, "canvas-dot"), paper);
      const edge = contrast(token(theme, "canvas-edge"), paper);
      expect(dot, "点阵还看得见").toBeGreaterThanOrEqual(1.3);
      expect(dot, "点阵只是底纹").toBeLessThanOrEqual(1.8);
      expect(edge, "连线对底色").toBeGreaterThanOrEqual(3);
      expect(contrast(token(theme, "canvas-edge"), token(theme, "canvas-dot")), "连线对点阵").toBeGreaterThanOrEqual(2);
    }
  });

  it("「运行走过」的线有自己的颜色:看得清,也和条件的真 / 假、数据线、警示不是同一种", () => {
    //: 此前它借 --success,和「真」那一路同一种绿,只能靠粗细分。
    for (const theme of [block(":root"), block(".dark")]) {
      const run = token(theme, "canvas-edge-run");
      expect(contrast(run, token(theme, "background")), "对底色").toBeGreaterThanOrEqual(3);
      for (const other of ["success", "destructive", "primary", "warning", "canvas-edge"]) {
        expect(run.toLowerCase(), other).not.toBe(token(theme, other).toLowerCase());
      }
    }
  });

  it("「要改的那一块」的蒙版色是语义 token:浅 / 深各一个**十六进制**值,而且两套不同", () => {
    //: 维护者报的那一条:「#e5484d 是写死的字面量,浅 / 深主题都同一个红」。蒙版把它当**主题色**用
    //: (canvas 那头解析的就是这个 token,见 lib/themeColor / lib/maskPixels 的 MASK_TINT_TOKEN),
    //: 所以这里钉两头:它在两种主题里都定义着,而且两条值不一样 —— 同一个红就等于没跟主题走。
    //: `token()` 只认 `#rrggbb`:写成 color-mix 那种表达式 canvas 的 fillStyle 会静默不生效。
    const name = MASK_TINT_TOKEN.replace(/^--/, "");
    const light = token(block(":root"), name);
    const dark = token(block(".dark"), name);
    expect(light.toLowerCase()).not.toBe(dark.toLowerCase());
  });

});
