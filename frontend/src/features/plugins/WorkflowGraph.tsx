import React from "react";

import type { WorkflowFileGraph } from "@/api/client";
import { cn } from "@/lib/utils";

/**
 * 工作流的节点图缩略预览(ADR 0035):照插件给的图摘要画 —— 节点的位置、大小、种类,连线,分组 —— 不截 ComfyUI 的图。
 * 整张图按比例塞进框里(`meet`),宽的图上下留白、高的图左右留白,不裁。
 *
 * 卡片上只画形状(几十个节点的字缩到卡片大小看不清,只是噪点);详情里大一号,带节点标题和分组名。
 * 颜色按种类:读素材、加载模型、采样、提示词、产出、缺的各一种。缩略图用填充区分，详情用描边和淡底，保持标题清晰。
 *
 * 盒子多大由调用方给(`className` 的宽高);给了 `hug` 就由图自己的比例定高(见那个参数)。
 */

const ROLE_COLOR: Record<string, string> = {
  input: "text-[color:var(--chart-image)]",
  model: "text-primary",
  sampler: "text-[color:var(--chart-video)]",
  text: "text-[color:var(--chart-audio)]",
  output: "text-success",
  missing: "text-destructive",
  note: "text-muted-foreground",
  other: "text-muted-foreground",
};
const ROLE_OPACITY: Record<string, number> = { note: 0.25, other: 0.45 };
const PADDING = 40;

function bounds(graph: WorkflowFileGraph | undefined): { x: number; y: number; w: number; h: number } | null {
  const boxes = [...(graph?.nodes ?? []), ...(graph?.groups ?? [])];
  if (boxes.length === 0) return null;
  const left = Math.min(...boxes.map((one) => one.x));
  const top = Math.min(...boxes.map((one) => one.y));
  const right = Math.max(...boxes.map((one) => one.x + one.w));
  const bottom = Math.max(...boxes.map((one) => one.y + one.h));
  return { x: left - PADDING, y: top - PADDING, w: Math.max(right - left, 1) + PADDING * 2, h: Math.max(bottom - top, 1) + PADDING * 2 };
}

/** 一根连线:从上游节点右边、离顶一截的地方,弯到下游节点左边。 */
function linkPath(from: { x: number; y: number; w: number; h: number }, to: { x: number; y: number; w: number; h: number }) {
  const startX = from.x + from.w;
  const startY = from.y + Math.min(from.h / 2, 40);
  const endX = to.x;
  const endY = to.y + Math.min(to.h / 2, 40);
  const bend = Math.max(Math.abs(endX - startX) / 2, 40);
  return `M${startX},${startY} C${startX + bend},${startY} ${endX - bend},${endY} ${endX},${endY}`;
}

const shortTitle = (title: string) => (title.length > 28 ? `${title.slice(0, 27)}…` : title);

export function WorkflowGraphView({
  graph,
  detailed = false,
  hug = false,
  label,
  className,
}: {
  graph: WorkflowFileGraph | undefined;
  /** 详情里那一张:带节点标题和分组名。 */
  detailed?: boolean;
  /**
   * 盒子按**图自己**的比例走(详情页左栏那一张):吃满栏宽之后不再给自己留上下两条空 —— 图宽就矮、
   * 图方就高,画出来的那一块和盒子一样大。卡片上**不给**:卡片是一样大的格子,一格一个比例对不齐。
   * 给不出比例(空图)时退回 4:3,不然盒子没有高度。
   */
  hug?: boolean;
  /** 读屏念的(「人像的节点图」)。 */
  label: string;
  className?: string;
}) {
  const box = bounds(graph);
  const nodes = graph?.nodes ?? [];
  return (
    <svg
      data-workflow-graph=""
      role="img"
      aria-label={label}
      viewBox={box ? `${box.x} ${box.y} ${box.w} ${box.h}` : "0 0 100 100"}
      preserveAspectRatio="xMidYMid meet"
      style={hug ? { aspectRatio: box ? `${box.w} / ${box.h}` : "4 / 3" } : undefined}
      className={cn("block bg-panel-inset", className)}
    >
      {(graph?.groups ?? []).map((group, index) => (
        <g key={`g${index}`}>
          <rect
            x={group.x}
            y={group.y}
            width={group.w}
            height={group.h}
            rx={12}
            className={group.color ? undefined : "fill-muted-foreground"}
            style={group.color ? { fill: group.color } : undefined}
            opacity={0.14}
          />
          {detailed && group.title && (
            // 字号是图里的坐标单位(跟着整张图一起缩放),不是界面字号
            <text x={group.x + 14} y={group.y + 30} fontSize={22} className="fill-foreground font-semibold">
              {shortTitle(group.title)}
            </text>
          )}
        </g>
      ))}
      {(graph?.links ?? []).map(([from, to], index) =>
        nodes[from] && nodes[to] ? (
          <path
            key={`l${index}`}
            data-graph-link=""
            d={linkPath(nodes[from], nodes[to])}
            fill="none"
            className="stroke-muted-foreground"
            strokeWidth={detailed ? 1.5 : 1}
            strokeOpacity={detailed ? 0.85 : 0.55}
            vectorEffect="non-scaling-stroke"
          />
        ) : null,
      )}
      {nodes.map((node, index) => (
        <g key={`n${index}`} data-graph-node="" data-role={node.role} data-muted={node.muted ? "" : undefined}>
          <rect
            x={node.x}
            y={node.y}
            width={node.w}
            height={node.h}
            rx={10}
            className={ROLE_COLOR[node.role] ?? ROLE_COLOR.other}
            fill={detailed ? "color-mix(in srgb, currentColor 14%, var(--surface-solid))" : "currentColor"}
            fillOpacity={detailed ? 1 : (ROLE_OPACITY[node.role] ?? 0.75) * (node.muted ? 0.35 : 1)}
            stroke={detailed ? "currentColor" : undefined}
            strokeDasharray={detailed && node.muted ? "4 3" : undefined}
            vectorEffect="non-scaling-stroke"
          />
          {detailed && node.title && (
            <text x={node.x + 12} y={node.y + 28} fontSize={20} className="fill-foreground font-medium">
              {shortTitle(node.title)}
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}
