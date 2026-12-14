import React from "react";
import { Ban, Check, CircleAlert, Clock, Loader2, Webhook, type LucideIcon } from "lucide-react";

import type { MessageKey } from "@/app/messages";
import { useI18n } from "@/app/preferences";
import { Truncate } from "@/components/ui/truncate";
import { AGENT_ROW_BODY_CLASS, AGENT_ROW_ICON_CLASS } from "@/features/agent/agentRow";
import { FoldRow } from "@/features/agent/FoldRow";
import { useToolHookRuns, type HookRun } from "@/features/agent/hookRunsContext";
import { formatElapsedSeconds } from "@/lib/time";
import { cn } from "@/lib/utils";

/** hook 的每一次执行在对话时间线上的那一行(ADR 0126 决定 4)。数据形状和按工具调用分好的 context 在 hookRunsContext。 */

const MOMENT_LABELS: Record<HookRun["moment"], MessageKey> = {
  turn_start: "agentHooksMomentTurnStart",
  before_tool: "agentHooksMomentBeforeTool",
  after_tool: "agentHooksMomentAfterTool",
  turn_end: "agentHooksMomentTurnEnd",
};

/** 成功不写字(勾已经说了);别的状态写一个词 —— 拦下、失败要把视线拉过来。 */
const STATUS: Record<HookRun["status"], { icon: LucideIcon; className?: string; word: MessageKey | null }> = {
  running: { icon: Loader2, word: "agentHookRunning" },
  ok: { icon: Check, className: "text-success", word: null },
  started: { icon: Clock, word: "agentHookStarted" },
  blocked: { icon: Ban, className: "text-warning", word: "agentHookBlocked" },
  failed: { icon: CircleAlert, className: "text-warning", word: "agentHookFailed" },
  timed_out: { icon: CircleAlert, className: "text-warning", word: "agentHookTimedOut" },
};

/**
 * 一行 hook:和工具行、思考行同一种行(FoldRow)。折叠态是「hook · 名字」、时刻、状态和用时;有输出才能展开。
 * **拦下的自动展开** —— 那句原因正是模型改做法的依据,人也该一眼看到。
 */
export function HookRunRow({ run, showMoment = true }: { run: HookRun; showMoment?: boolean }) {
  const t = useI18n();
  const status = STATUS[run.status] ?? STATUS.failed;
  const [open, setOpen] = React.useState(run.status === "blocked");
  const Icon = run.status === "ok" ? Webhook : status.icon;
  return (
    <div className="w-full min-w-0" data-hook-run={run.id} data-hook-status={run.status}>
      <FoldRow
        icon={<Icon className={cn(AGENT_ROW_ICON_CLASS, status.className, run.status === "running" && "animate-mosael-spin")} />}
        label={
          <>
            <Truncate className="min-w-0 shrink text-foreground">{t("agentHookRow").replace("{name}", run.label)}</Truncate>
            {showMoment && <span className="flex-none text-muted-foreground">{t(MOMENT_LABELS[run.moment])}</span>}
          </>
        }
        status={status.word ? t(status.word) : null}
        elapsed={typeof run.usage?.duration_seconds === "number" ? formatElapsedSeconds(run.usage.duration_seconds) : null}
        open={open}
        onToggle={run.output ? () => setOpen((value) => !value) : null}
      />
      {open && run.output && (
        <div className={cn(AGENT_ROW_BODY_CLASS, "mt-1")} data-hook-output="">
          <pre className="m-0 whitespace-pre-wrap break-words font-mono text-ui-xs leading-[1.6] text-muted-foreground">{run.output}</pre>
        </div>
      )}
    </div>
  );
}

/** 挂在一次工具调用下面的那几条 hook:缩进到工具行的明细那一列,写时刻(之前 / 之后)不写工具名 —— 工具名就在上一行。 */
export function ToolHookRuns({ toolCallId }: { toolCallId: string }) {
  const runs = useToolHookRuns(toolCallId);
  if (runs.length === 0) return null;
  return (
    <div className="ml-[13px] grid min-w-0 gap-1 pl-3" data-tool-hooks="">
      {runs.map((run) => (
        <HookRunRow key={run.id} run={run} />
      ))}
    </div>
  );
}
