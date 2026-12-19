/** @vitest-environment jsdom */
/**
 * 花字在 DOM 上的样子:预览不用 canvas 画字,是 Monitor 用 `TextLook` 把 `textLookCss` 的结果写成行内样式
 * (导出时 text-raster.html 用的也是这个组件)。所以「描边垫在下面、填充盖在上面」能不能生效,看的是**元素上真的有没有
 * 那条声明** —— 属性名写错一个字母,React 照样渲染、浏览器静默丢掉,而只看返回对象的单测是绿的。
 *
 * 另一半是检查器:描边按字号封顶之后,滑杆的上限要跟着字号走,存储值超出时要说明「按上限画」。
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { TextLook } from "@/features/editor/TextLook";
import { WHOLE_TEXT, type GlyphPhase } from "@/features/editor/textAnimation";
import { DEFAULT_TEXT_STYLE, type TextStyle } from "@/features/editor/textStyle";

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key, usePreferences: () => ({ locale: "zh-CN" }) }));
vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  listLuts: vi.fn(async () => []),
}));
vi.stubGlobal("ResizeObserver", class {
  observe() {}
  unobserve() {}
  disconnect() {}
});

import { Inspector } from "./Inspector";
import { hoverHint } from "@/test/hint";

/** 渲一条花字,返回 [描边层, 填充层](没有描边层时第一个是 null)。 */
function layers(style: TextStyle, text = "花字", glyphs: GlyphPhase = WHOLE_TEXT) {
  const { container } = render(<TextLook data-testid="title" style={style} frameWidth={1920} text={text} glyphs={glyphs} />);
  const spans = container.querySelectorAll<HTMLSpanElement>("[data-testid=title] > span > span");
  return (spans.length === 2 ? [spans[0], spans[1]] : [null, spans[0]]) as [HTMLSpanElement | null, HTMLSpanElement];
}

describe("预览里的花字描边", () => {
  it("描边单独一层垫在下面,线宽是外圈的两倍(随画幅缩放的 cqw);填充层不带描边", () => {
    const [under, fill] = layers({ ...DEFAULT_TEXT_STYLE, font_size: 96, stroke_width: 8, stroke_color: "#112233" });
    expect(under?.getAttribute("aria-hidden")).toBe("true");
    // 外圈 4px(存储线宽 8 的一半)→ 线宽 8px → 8/1920 个画幅宽
    expect(Number.parseFloat(under?.style.getPropertyValue("-webkit-text-stroke-width") ?? "")).toBeCloseTo((8 / 1920) * 100, 4);
    expect(under?.style.getPropertyValue("-webkit-text-stroke-color")).toBe("rgb(17, 34, 51)");
    expect(fill.style.getPropertyValue("-webkit-text-stroke-width")).toBe("");
  });

  it("超过字号上限时按上限画:字号 12、存储线宽 6 → 外圈 1.8px、线宽 3.6px", () => {
    const [under] = layers({ ...DEFAULT_TEXT_STYLE, font_size: 12, stroke_width: 6 });
    const width = under?.style.getPropertyValue("-webkit-text-stroke-width") ?? "";
    expect((parseFloat(width) / 100) * 1920).toBeCloseTo(3.6, 6);
  });

  it("没有描边也没有投影就只有填充那一层", () => {
    const [under, fill] = layers(DEFAULT_TEXT_STYLE);
    expect(under).toBeNull();
    expect(fill.textContent).toBe("花字");
  });
});

describe("艺术字(ADR 0117 §2)", () => {
  it("渐变涂在填充层的字形里,描边层仍在下面", () => {
    const [under, fill] = layers({ ...DEFAULT_TEXT_STYLE, stroke_width: 4, gradient: { from: "#ff7a59", to: "#ffd166", angle: 90 } });
    expect(fill.style.getPropertyValue("background-image")).toContain("linear-gradient(90deg");
    expect(fill.style.getPropertyValue("-webkit-text-fill-color")).toBe("transparent");
    expect(under?.style.getPropertyValue("-webkit-text-stroke-width")).not.toBe("");
  });

  it("有底框时投影投在框上,字上不再叠一层", () => {
    render(
      <TextLook
        data-testid="label"
        style={{ ...DEFAULT_TEXT_STYLE, shadow: 4, box: { color: "#000000", opacity: 0.5, radius: 0.25, padding_x: 0.3, padding_y: 0.15 } }}
        frameWidth={1920}
        text="标签"
      />,
    );
    const box = screen.getByTestId("label");
    expect(box.style.getPropertyValue("background")).toContain("rgba(0, 0, 0, 0.5)");
    expect(box.style.getPropertyValue("border-radius")).toBe("0.25em");
    expect(box.style.getPropertyValue("box-shadow")).not.toBe("");
    expect(box.querySelectorAll("[aria-hidden]")).toHaveLength(0);
  });

  it("打字机:没出来的字照样占位但看不见", () => {
    const [, fill] = layers(DEFAULT_TEXT_STYLE, "你好世界", { shown: 2, settling: [] });
    expect(fill.textContent).toBe("你好世界");
    expect(fill.querySelector(".invisible")?.textContent).toBe("世界");
  });

  it("还在路上的字:原来那一行一个字不少,动的是叠在上面的整行拷贝,只露出它自己", () => {
    const pose = { chars: 1, x: 0, y: 0, rotation: 0, scale: 1.6, opacity: 0.4 };
    const { container } = render(
      <TextLook data-testid="moving" style={DEFAULT_TEXT_STYLE} frameWidth={1920} text="你好世界" glyphs={{ shown: 3, settling: [pose, pose] }} />,
    );
    const lines = [...container.querySelectorAll<HTMLElement>("[data-testid=moving] > span > span")];
    const visible = (line: HTMLElement) => {
      const copy = line.cloneNode(true) as HTMLElement;
      for (const hidden of copy.querySelectorAll(".invisible")) hidden.remove();
      return copy.textContent;
    };
    expect(lines.map((line) => line.textContent)).toEqual(["你好世界", "你好世界", "你好世界"]);
    expect(lines.map(visible)).toEqual(["你", "好", "世"]);
    expect(lines[0].style.transform).toBe("");
    expect(lines.slice(1).every((line) => line.style.transform.includes("scale(1.6)") && line.ariaHidden === "true")).toBe(true);
  });
});

function renderTitleInspector(textStyle: Record<string, unknown>) {
  const clip = {
    id: "t1", asset_id: null, asset_kind: "", timeline_start: 0, src_in: 0, src_out: 3, speed: 1, gain: 1,
    muted: false, text_override: "花字", effects: { text_style: textStyle }, transform: {},
  } as never;
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Inspector
        workspaceId="w1"
        selectedClip={clip}
        assets={[]}
        isTitleText
        onDeleteClip={vi.fn()}
        onSetEffects={vi.fn()}
        onSetTransform={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

/** 描边那一行的滑杆:标签 span 带悬停说明,滑杆在它右边。 */
function strokeSlider(): HTMLElement {
  const label = screen.getByText("textStroke");
  const slider = label.parentElement?.querySelector<HTMLElement>("[role=slider]");
  if (!slider) throw new Error("描边那一行没有滑杆");
  return slider;
}

describe("检查器的描边滑杆", () => {
  it("上限跟着字号走:默认字号 48 时最大 14(外圈封顶 7.2px)", () => {
    renderTitleInspector({ font_size: 48, stroke_width: 6 });
    expect(strokeSlider().getAttribute("aria-valuemax")).toBe("14");
    expect(strokeSlider().getAttribute("aria-valuenow")).toBe("6");
    expect(screen.queryByText("textStrokeCapped")).toBeNull();
  });

  it("描边的标签悬停说明描边画在哪、最粗多少", async () => {
    renderTitleInspector({ font_size: 48, stroke_width: 6 });
    const label = screen.getByText("textStroke");
    expect(await hoverHint(label)).toBe("textStrokeHint");
  });

  it("存储值超过这个字号的上限:滑杆停在上限,并说明按上限绘制(存储值不动)", () => {
    renderTitleInspector({ font_size: 12, stroke_width: 6 });
    expect(strokeSlider().getAttribute("aria-valuemax")).toBe("3");
    expect(strokeSlider().getAttribute("aria-valuenow")).toBe("3");
    expect(screen.getByText("textStrokeCapped")).toBeTruthy();
  });
});

describe("预览里的重点词(ADR 0117 §6)", () => {
  it("**词** 只换高亮色,标记不画;打字机按可见字计数,没到的那截仍占位", () => {
    const { container } = render(
      <TextLook data-testid="title" style={DEFAULT_TEXT_STYLE} frameWidth={1920} text="好**的**" glyphs={{ shown: 1, settling: [] }} />,
    );
    const fill = container.querySelector<HTMLElement>("[data-testid=title] > span > span")!;
    expect(fill.textContent).toBe("好的");
    expect(fill.textContent).not.toContain("*");
    expect(container.querySelector(".invisible")?.textContent).toBe("的");
    const emphasized = [...container.querySelectorAll<HTMLElement>("span")].filter(
      (span) => span.style.color === "rgb(255, 209, 102)",
    );
    expect(emphasized.map((span) => span.textContent)).toContain("的");
  });

  it("渐变填充时重点词仍用高亮色", () => {
    const style = { ...DEFAULT_TEXT_STYLE, gradient: { from: "#ff7a59", to: "#ffd166", angle: 90 } };
    const { container } = render(<TextLook data-testid="title" style={style} frameWidth={1920} text="**重点**" />);
    const span = container.querySelector<HTMLElement>("[data-testid=title] > span > span > span");
    expect(span?.textContent).toBe("重点");
    expect(span?.style.color).toBe("rgb(255, 209, 102)");
  });
});
