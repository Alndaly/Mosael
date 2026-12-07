/** @vitest-environment jsdom */
import React from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render as rtlRender, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key, usePreferences: () => ({ locale: "zh-CN" }) }));
vi.stubGlobal("ResizeObserver", class {
  observe() {}
  unobserve() {}
  disconnect() {}
});

import { Inspector } from "./Inspector";

const client = new QueryClient({ defaultOptions: { queries: { retry: false, enabled: false } } });
const wrapper = ({ children }: { children: React.ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;
const render = (ui: React.ReactElement) => rtlRender(ui, { wrapper });

const base = { gain: 1, muted: false, effects: {}, transform: {}, speed: 1, timeline_start: 0, src_in: 0, src_out: 2 };

/** ADR 0117:字幕「转成花字」、网络素材「标场景示意」两个入口只在该出现的片段上出现。 */
describe("检查器里的花字入口", () => {
  it("字幕给「转成花字」,花字不给", () => {
    const onSubtitleToTitle = vi.fn();
    const subtitle = { ...base, id: "s1", asset_id: null, text_override: "你好" } as never;
    const { rerender } = render(
      <Inspector workspaceId="w1" selectedClip={subtitle} assets={[]} onDeleteClip={vi.fn()} onSetEffects={vi.fn()}
        onSetText={vi.fn()} onSubtitleToTitle={onSubtitleToTitle} fps={25} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /subtitleToTitle/ }));
    expect(onSubtitleToTitle).toHaveBeenCalledWith("s1");

    rerender(
      <Inspector workspaceId="w1" selectedClip={subtitle} isTitleText assets={[]} onDeleteClip={vi.fn()} onSetEffects={vi.fn()}
        onSetText={vi.fn()} onSubtitleToTitle={onSubtitleToTitle} fps={25} />,
    );
    expect(screen.queryByRole("button", { name: /subtitleToTitle/ })).toBeNull();
  });

  it("只有来自网络素材的画面给「标场景示意」", () => {
    const onMarkIllustration = vi.fn();
    const clip = { ...base, id: "c1", asset_id: "a1", asset_kind: "video" } as never;
    const stock = [{ id: "a1", name: "Sea", kind: "video", media_info: { stock: { provider: "pexels" } } }] as never;
    const { rerender } = render(
      <Inspector workspaceId="w1" selectedClip={clip} assets={stock} onDeleteClip={vi.fn()} onSetEffects={vi.fn()}
        onMarkIllustration={onMarkIllustration} fps={25} />,
    );
    fireEvent.click(screen.getByRole("button", { name: /illustrationMark/ }));
    expect(onMarkIllustration).toHaveBeenCalledWith("c1");

    const own = [{ id: "a1", name: "Mine", kind: "video", media_info: {} }] as never;
    rerender(
      <Inspector workspaceId="w1" selectedClip={clip} assets={own} onDeleteClip={vi.fn()} onSetEffects={vi.fn()}
        onMarkIllustration={onMarkIllustration} fps={25} />,
    );
    expect(screen.queryByRole("button", { name: /illustrationMark/ })).toBeNull();
  });
});
