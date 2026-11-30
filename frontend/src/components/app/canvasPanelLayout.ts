/** Shared geometry for controls and docked panels layered over a canvas. */
export const CANVAS_TOOLBAR_HEIGHT_PX = 42;
export const CANVAS_PANEL_GAP_PX = 8;
export const CANVAS_PANEL_EDGE_INSET_PX = 8;

/**
 * 画布上的工具条、节点内选中块、评论钉共用的材质:半透 + 背后模糊 + 一条很轻的描边。
 *
 * **贴着画布的东西不投影。** 节点、工具条、内嵌选中块贴在同一张无限画布上;边框和抬高的
 * 底色已经说明边界,再给 elevation 就会叠出一圈深色带,缩放后更像多层。
 * 真正浮在节点 / 画布之上的**窗口**另有一层柔光,见 `CANVAS_WINDOW_SURFACE_CLASS`。
 */
export const CANVAS_GLASS_SURFACE_CLASS =
  "canvas-overlay-surface border border-floating-border";

/**
 * 画布上的**浮窗**:合成器、评论卡、智能体面板、执行历史。
 *
 * 收成一处之前,同一张画布上并存着三套:生成合成器用模态表面(半透)、便签/音频/裁剪合成器和
 * 评论卡用 `FLOATING_SURFACE`(**实色 popover**)、面板用画布浮层 —— 三种背景、三种影子。
 * 挨在一起时一眼就看得出不是一套东西。
 *
 * 弹出菜单和气泡不在这里(仍走 FLOATING_SURFACE):它们贴着触发点、说完就走,而浮窗停在画布上,
 * 挡住的每一块都是用户还想看见的东西 —— 这条界线决定了要不要透。
 *
 * **窗口有一层 `--shadow-canvas-window`:** 它确实压在节点和画布之上,而且底下可能是任意
 * 一张图——菜单那档 0.10 的浅色柔光落在亮图上会直接消失,所以窗口单独取一档稍重的、
 * 仍是单层的柔光。节点卡片和工具条仍然保持平面,不把所有画布内元素重新叠成一串同心阴影。
 */
export const CANVAS_WINDOW_SURFACE_CLASS =
  "canvas-overlay-surface rounded-xl border border-floating-border shadow-[var(--shadow-canvas-window)]";

/** Keep the panel one standard gap below the floating toolbar. */
export function canvasPanelTop(toolbarTop: number): number {
  return toolbarTop + CANVAS_TOOLBAR_HEIGHT_PX + CANVAS_PANEL_GAP_PX;
}

/**
 * Geometry shared by every docked panel layered over a full-bleed canvas.
 *
 * Keep this as the single source of truth for both the panel and its resize
 * handle.  If callers calculate either edge independently, the visible grip
 * drifts even when the panel itself is aligned.
 */
export function canvasDockedPanelEdges(toolbarTop: number) {
  return {
    top: canvasPanelTop(toolbarTop),
    right: CANVAS_PANEL_EDGE_INSET_PX,
    bottom: CANVAS_PANEL_EDGE_INSET_PX,
  } as const;
}

/** Position a full-height resize handle immediately before a right dock. */
export function canvasRightDockHandleEdges(panelWidth: number, toolbarTop: number) {
  return {
    ...canvasDockedPanelEdges(toolbarTop),
    right: panelWidth + CANVAS_PANEL_EDGE_INSET_PX,
  } as const;
}

/** Width hidden by a right dock, including its outer inset and resize gutter. */
export function canvasRightDockOcclusion(panelWidth: number): number {
  return panelWidth + CANVAS_PANEL_EDGE_INSET_PX + CANVAS_PANEL_GAP_PX;
}
