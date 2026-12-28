import type { ReactNode } from "react";

/** 选模型后，右侧工具位置保持不变。窄输入栏为发送键留出空间。 */
export const COMPOSER_PICKER_WIDTH = "w-36 max-w-full @min-[26rem]:w-56";

/**
 * 两个输入栏都按模型、输入工具、提交的顺序排列。窄屏优先让工具和提交一起换行，
 * 没有工具或没有模型时不占位。模型组只有第一项可收缩，避免会话设置按钮变窄。
 */
export function ComposerToolbar({ models, tools, children }: {
  models: ReactNode;
  tools: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="@container flex flex-wrap items-center gap-1 pt-0.5">
      <div className="peer flex min-w-0 items-center gap-1 empty:hidden [&>:not(:first-child)]:shrink-0">{models}</div>
      {tools && <span aria-hidden className="mx-1 hidden h-4 w-px bg-border-strong peer-empty:hidden @min-[28rem]:block" />}
      <div className="flex min-w-0 flex-auto flex-wrap items-center gap-2">
        {tools && <div className="flex items-center gap-1">{tools}</div>}
        <div className="ml-auto flex min-w-0 items-center gap-2">{children}</div>
      </div>
    </div>
  );
}
