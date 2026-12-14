import React from "react";
import { ChevronRight } from "lucide-react";

import { Marker, MarkerContent, MarkerIcon } from "@/components/ui/marker";
import { AGENT_ROW_CLASS } from "@/features/agent/agentRow";
import { cn } from "@/lib/utils";

/**
 * 时间线里**能展开的一行**:「已思考」「已处理 · N 步」和 hook 的每一次执行共用。图标栏、字号、靠右的状态与等宽耗时、
 * 最右的箭头都在这里定一次 —— 两处各写各的时候,「已处理」一行比旁边大一档、箭头跑到了左边。
 *
 * - `label` 是左边那段:一般就是一句话;要截断的名字(hook 名)由调用方包好 `Truncate` 再给进来;
 * - `status` 是耗时前面那个词(「已拦下」),没有就不写;
 * - `onToggle` 为 null = 没有可展开的内容(不画箭头、点不了)。
 */
export function FoldRow({ icon, label, status = null, elapsed, open, onToggle }: {
  icon: React.ReactNode;
  label: React.ReactNode;
  status?: string | null;
  elapsed: string | null;
  open: boolean;
  onToggle: (() => void) | null;
}) {
  return (
    <Marker
      asChild
      className={cn(AGENT_ROW_CLASS, "transition-colors duration-100 enabled:cursor-pointer enabled:hover:bg-muted")}
    >
      <button type="button" onClick={onToggle ?? undefined} aria-expanded={onToggle ? open : undefined} disabled={!onToggle}>
        <MarkerIcon className="inline-flex items-center justify-center">{icon}</MarkerIcon>
        <MarkerContent className="flex min-w-0 flex-1 items-baseline gap-1.5">
          <span className="flex min-w-0 items-baseline gap-1.5">{label}</span>
          <span className="min-w-0 flex-1" aria-hidden />
          {(status || elapsed) && (
            <span className="flex-none pl-1.5 text-ui-xs">
              {status}
              {status && elapsed && " · "}
              {elapsed && <span className="tabular-nums">{elapsed}</span>}
            </span>
          )}
        </MarkerContent>
        {onToggle && (
          <ChevronRight className={cn("size-3 flex-none transition-transform duration-100", open && "rotate-90")} aria-hidden />
        )}
      </button>
    </Marker>
  );
}
