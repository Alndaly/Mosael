import fs from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

import { FLOATING_SURFACE, MODAL_SURFACE } from "@/components/ui/floating";

// 直接读取页面和浮层的分隔线透明度，核对叠在各自底色上的实际效果。
const CSS = fs.readFileSync(path.join(__dirname, "tokens.css"), "utf-8").replace(/\/\*[\s\S]*?\*\//g, "");

/** 取某个块(`:root` / `.dark`)里声明的字面色值。只认 `#rrggbb`,派生值不在这条测试的范围内。 */
function palette(selector: string) {
  const start = CSS.indexOf(`\n${selector} {`);
  expect(start, `tokens.css 里找不到 ${selector}`).toBeGreaterThan(-1);
  const end = CSS.indexOf("\n}", start);
  const block = CSS.slice(start, end);
  const out: Record<string, string> = {};
  for (const [, name, value] of block.matchAll(/--([\w-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) {
    out[name] = value.toLowerCase();
  }
  return { colors: out, alpha: dividerAlpha(block) };
}

const rgb = (hex: string) =>
  [1, 3, 5].map((i) => Number.parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];

const channel = (v: number) => {
  const s = v / 255;
  return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
};

const luminance = (hex: string) => {
  const [r, g, b] = rgb(hex);
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
};

const contrast = (a: string, b: string) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
};

/** `color-mix(in srgb, fg alpha%, transparent)` 画在 bg 上之后的实际颜色。 */
const composite = (fg: string, bg: string, alpha: number) => {
  const f = rgb(fg);
  const b = rgb(bg);
  return `#${f.map((c, i) => Math.round(c * alpha + b[i] * (1 - alpha)).toString(16).padStart(2, "0")).join("")}`;
};

function dividerAlpha(block: string) {
  const match = block.match(/--divider:\s*color-mix\(in srgb, var\(--foreground\) (\d+)%, transparent\)/);
  expect(match, "分隔线应使用前景色与透明色混合").not.toBeNull();
  return Number(match![1]) / 100;
}

const floating = CSS.match(/([^{}]*)\{\s*(--divider:\s*color-mix\([^;]*\);)\s*\}/);

describe.each([
  ["浅色", ":root"],
  ["深色", ".dark"],
])("%s主题的分隔线", (_label, selector) => {
  const { colors, alpha } = palette(selector);
  const floatingAlpha = dividerAlpha(floating![2]);

  it.each([
    ["页面", "background", alpha],
    ["卡片", "card", alpha],
    ["侧栏", "panel-subtle", alpha],
    ["内凹面", "panel-inset", alpha],
    ["浮层", "popover", floatingAlpha],
    ["弹窗", "modal-solid", floatingAlpha],
    ["画布浮窗", "canvas-window-solid", floatingAlpha],
  ] as const)("%s 的细线应能看清，且比控件描边更轻", (_where, surface, opacity) => {
    const base = colors[surface];
    const ratio = contrast(base, composite(colors.foreground, base, opacity));
    expect(ratio).toBeGreaterThan(1.1);
    expect(ratio).toBeLessThan(1.4);
    expect(ratio).toBeLessThan(contrast(base, colors["field-border"]));
  });
});

it("三种浮层共用更轻的分组线", () => {
  expect(floating).not.toBeNull();
  for (const cls of [".floating-surface", ".canvas-overlay-surface", ".modal-surface"]) {
    expect(floating![1]).toContain(cls);
  }
  expect(FLOATING_SURFACE.split(" ")).toContain("floating-surface");
  expect(MODAL_SURFACE.split(" ")).toContain("modal-surface");
});

it("笔记的列表和属性栏沿用编辑面底色，只靠半透明线分栏", () => {
  const notes = fs.readFileSync(path.join(__dirname, "../features/notes/notes.css"), "utf-8");
  for (const name of [".notes-index", ".note-properties"]) {
    const rules = notes.split(name + " {").slice(1).map(part => part.split("}")[0]);
    expect(rules.some(rule => rule.includes("1px solid var(--divider)"))).toBe(true);
    expect(rules[0]).not.toMatch(/background(?:-color)?:/);
  }
});
