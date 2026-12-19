/** @vitest-environment jsdom */
/** 多边形蒙版的小编辑器:预设一步到位;拖角只在松手时写一次;播放中的重渲染不打断拖动;方向键能微调。 */
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));

import type { MaskPoint } from "@/features/editor/clipAppearance";
import { MASK_PRESETS, MaskPolygonEditor } from "@/features/editor/MaskPolygonEditor";

const triangle = (): MaskPoint[] => [[0, 0], [1, 0], [0.5, 1]];

beforeAll(() => {
  // jsdom 没有布局,也没有指针捕获。
  HTMLElement.prototype.getBoundingClientRect = () => ({ left: 0, top: 0, width: 200, height: 100 }) as DOMRect;
  HTMLElement.prototype.setPointerCapture = vi.fn();
  HTMLElement.prototype.hasPointerCapture = () => true;
});

describe("MaskPolygonEditor", () => {
  it("点预设直接写那几个角", () => {
    const onCommit = vi.fn();
    render(<MaskPolygonEditor points={triangle()} thumbnailUrl={null} onCommit={onCommit} />);
    fireEvent.click(screen.getByRole("button", { name: "maskPresetSlant" }));
    expect(onCommit).toHaveBeenCalledExactlyOnceWith(MASK_PRESETS[1].points);
  });

  it("拖角:途中只动本地,重渲染(播放中)不弹回,松手写一次", () => {
    const onCommit = vi.fn();
    const editor = () => <MaskPolygonEditor points={triangle()} thumbnailUrl={null} onCommit={onCommit} />;
    const { rerender } = render(editor());
    const corner = screen.getAllByRole("slider")[2];
    fireEvent.pointerDown(corner, { pointerId: 1 });
    fireEvent.pointerMove(corner, { pointerId: 1, clientX: 50, clientY: 80 });
    rerender(editor());
    expect(corner).toHaveAttribute("aria-valuetext", "25%, 80%");
    expect(onCommit).not.toHaveBeenCalled();
    fireEvent.pointerUp(corner, { pointerId: 1 });
    expect(onCommit).toHaveBeenCalledExactlyOnceWith([[0, 0], [1, 0], [0.25, 0.8]]);
  });

  it("没拖动就松手不写;方向键挪一小步,出不了画面", () => {
    const onCommit = vi.fn();
    render(<MaskPolygonEditor points={triangle()} thumbnailUrl={null} onCommit={onCommit} />);
    const [first] = screen.getAllByRole("slider");
    fireEvent.pointerDown(first, { pointerId: 1 });
    fireEvent.pointerUp(first, { pointerId: 1 });
    expect(onCommit).not.toHaveBeenCalled();
    fireEvent.keyDown(first, { key: "ArrowRight", shiftKey: true });
    expect(onCommit).toHaveBeenLastCalledWith([[0.05, 0], [1, 0], [0.5, 1]]);
    fireEvent.keyDown(first, { key: "ArrowUp" });
    expect(onCommit).toHaveBeenLastCalledWith([[0, 0], [1, 0], [0.5, 1]]);
  });
});
