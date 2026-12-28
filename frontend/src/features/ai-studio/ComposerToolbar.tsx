import type { ReactNode } from "react";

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
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 pt-0.5">
      <div className="flex min-w-0 items-center gap-1.5 empty:hidden [&>:not(:first-child)]:shrink-0">{models}</div>
      <div className="flex min-w-0 flex-auto flex-wrap items-center gap-2">
        {tools && <div className="flex items-center gap-1.5">{tools}</div>}
        <div className="ml-auto flex min-w-0 items-center gap-2">{children}</div>
      </div>
    </div>
  );
}
