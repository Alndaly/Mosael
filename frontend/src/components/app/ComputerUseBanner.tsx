import React from "react";
import { Hand } from "lucide-react";

import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";

/**
 * Computer Use 急停之后的窗口内提示条(ADR 0075 安全 4):「已停止」+「恢复」。
 *
 * **运行中不在这里画**:那时屏幕四角的红边和主屏顶部的状态胶囊(带「停止」按钮,见 electron/computerUseOverlay.cjs)
 * 已经在说「谁在操作、怎么停」,窗口里再来一条一样的话就是同一件事画了两遍,还会压住侧栏底部。
 * 急停之后那两样都熄了，而后续动作一律被挡到用户点「恢复」—— 这个状态和它的出口只有这里有。
 *
 * 状态来自主进程的一条事件(见 computerUseGuard.cjs):`stopped` = 已急停。
 */
export function ComputerUseBanner() {
  const t = useI18n();
  const [stopped, setStopped] = React.useState(false);

  React.useEffect(() => {
    const bridge = window.mosaelDesktop;
    if (!bridge?.onComputerUseState) return;
    return bridge.onComputerUseState((state) => setStopped(state.stopped));
  }, []);

  if (!stopped) return null;

  return (
    <div
      role="status"
      aria-live="polite"
      data-computer-use-banner="stopped"
      // 底部居中：左下是侧栏的设置与账号，右下是提示条与悬浮面板。
      className="fixed bottom-4 left-1/2 z-[80] flex max-w-[min(420px,calc(100vw-32px))] -translate-x-1/2 items-center gap-2 rounded-lg border border-warning/40 bg-[color-mix(in_srgb,var(--warning)_14%,var(--panel))] px-3 py-2 text-ui-sm text-warning shadow-[var(--shadow-raised)]"
    >
      <Hand size={15} className="shrink-0" aria-hidden />
      <span className="min-w-0 flex-1">{t("computerUseStopped")}</span>
      <Button variant="outline" size="xs" className="shrink-0" onClick={() => void window.mosaelDesktop?.resumeComputerUse?.()}>
        {t("computerUseResumeAction")}
      </Button>
    </div>
  );
}
