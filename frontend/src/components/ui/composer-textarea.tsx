import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * 输入卡里的正文框:没有自己的边框和底色(外面那张卡画),**高度跟着内容走**,
 * 最矮两行、最高 220px,再多就在框里滚。对话页的编辑器(ChatComposer)是同一组尺寸。
 *
 * ## 为什么用 `field-sizing: content`,不在 onChange 里量 scrollHeight
 *
 * 之前三处(生成会话、语音、播客)各自在 `onChange` 里写 `style.height = scrollHeight`。
 * 那条路只在**用户敲字**时跑:发送后程序把值清成 `""`、套一个模板、从别处带一段提示词进来,
 * 都不触发 onChange —— 内联高度停在上一次撑到的地方,输入框扩开后就回不去了(维护者截图)。
 * 浏览器原生的 `field-sizing: content` 每次布局都按当前内容算高度,不管值是谁改的;
 * 没有内联样式要回收,也就没有「忘了回收」这种错。
 */
const ComposerTextarea = React.forwardRef<HTMLTextAreaElement, Omit<React.ComponentProps<"textarea">, "rows">>(
  ({ className, ...props }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        "block max-h-[220px] min-h-11 w-full min-w-0 resize-none overflow-y-auto border-0 bg-transparent px-0 pb-1.5 pt-0.5 text-ui-md leading-[1.55] text-foreground shadow-none outline-none field-sizing-content placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:text-muted-foreground",
        className,
      )}
      {...props}
    />
  ),
);
ComposerTextarea.displayName = "ComposerTextarea";

export { ComposerTextarea };
