import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const css = readFileSync(new URL("../src/styles.css", import.meta.url), "utf8");
const [light, dark] = css.split("@media (prefers-color-scheme: dark)");

type Color = number[];

function over(ink: Color, paper: Color, alpha: number) {
  return ink.map((channel, index) => channel * alpha + paper[index] * (1 - alpha));
}

function luminance(color: Color) {
  const [r, g, b] = color.map((byte) => {
    const c = byte / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(ink: Color, paper: Color) {
  const a = luminance(ink);
  const b = luminance(paper);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

describe.each([["light", light], ["dark", dark]])("%s side panel", (_, styles) => {
  function color(name: string) {
    const hex = styles.match(new RegExp(`--${name}:\\s*#([0-9a-f]{6});`, "i"))?.[1];
    if (!hex) throw new Error(`Missing color token: ${name}`);
    return [0, 2, 4].map((index) => Number.parseInt(hex.slice(index, index + 2), 16));
  }

  it("keeps labels, placeholders and timestamps readable on tinted rows", () => {
    const cue = over(color("primary"), color("background"), 0.15);
    for (const surface of ["background", "card", "secondary", "field"]) {
      expect(contrast(color("muted-foreground"), color(surface)), surface).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast(color("muted-foreground"), cue)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(color("primary"), cue)).toBeGreaterThanOrEqual(4.5);
    expect(contrast(color("foreground"), over(color("primary"), cue, 0.25))).toBeGreaterThanOrEqual(4.5);
  });

  it("keeps resting outlines distinct from dividers and quieter than keyboard focus", () => {
    for (const surface of ["background", "field", "card"]) {
      const resting = contrast(color("input"), color(surface));
      expect(resting).toBeGreaterThan(contrast(color("border"), color(surface)));
      expect(resting).toBeGreaterThanOrEqual(1.5);
      expect(resting).toBeLessThanOrEqual(2.1);
      expect(contrast(color("ring"), color(surface))).toBeGreaterThanOrEqual(3);
    }
  });

  it("keeps buttons, search matches, errors and keyboard navigation discernible", () => {
    const background = color("background");
    const primary = color("primary");
    const danger = color("destructive");
    for (const fill of [primary, over(primary, background, 0.9)]) {
      expect(contrast(color("primary-foreground"), fill)).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast(danger, over(danger, background, 0.1))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(color("accent-foreground"), color("accent"))).toBeGreaterThanOrEqual(4.5);
  });
});
