import React from "react";
import { CircleAlert, X } from "lucide-react";

import { useI18n } from "@/app/preferences";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FallbackImage } from "@/components/ui/fallback-image";
import { IconButton } from "@/components/ui/icon-button";
import { Truncate } from "@/components/ui/truncate";
import { Hint } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

/**
 * 输入框里那排**这次要带上去的东西**。
 *
 * 附件、笔记引用此前分成两排:附件在输入卡**外面**、笔记在里面,而且两处的小条各写了一份
 * 样式(一个有边框、`py-0.5`,一个没边框、`py-1`)。可它们回答的是同一个问题 —— 我这条
 * 消息里带了什么。分成两排的结果是:输入框上方浮着一排来路不明的东西,和下面那个框看不出
 * 关系;而两种小条挨着时又明显不是一套。
 *
 * 所以收成一排,放进输入卡里 —— 挨着正文,和「发送」在同一个框内,它们的去向才是清楚的。
 *
 * 这里只管**怎么显示**:缩略图、名字、去掉、点开。每一样东西怎么来的、点开该看到什么,
 * 由提供它的那一方在 ComposerChip 里说明(媒体走全局灯箱,文本和笔记走这里的只读弹层)。
 */
import type { ComposerChip } from "@/lib/composerChip";

export type { ComposerChip };

export function ComposerChips({
  chips,
  uploading,
  className,
}: {
  chips: ComposerChip[];
  uploading?: boolean;
  className?: string;
}) {
  const t = useI18n();
  const [reading, setReading] = React.useState<ComposerChip["text"] | null>(null);
  if (!chips.length && !uploading) return null;
  return (
    <>
      <div className={cn("flex flex-wrap items-center gap-1 pb-1.5", className)}>
        {chips.map((chip) => {
          const openable = Boolean(chip.onOpen || chip.text);
          return (
            // 一个 div 装两个按钮,而不是按钮套按钮:后者是非法 HTML,浏览器会把它拆开,
            // 键盘走到哪一个都不确定。
            <span
              key={chip.id}
              data-composer-chip=""
              className="inline-flex max-w-52 items-center rounded-md border border-border bg-badge pr-1 text-ui-xs text-foreground"
            >
              <button
                type="button"
                disabled={!openable}
                onClick={() => (chip.text ? setReading(chip.text) : chip.onOpen?.())}
                className={cn(
                  "inline-flex min-w-0 items-center gap-1.5 rounded-l-md border-0 bg-transparent py-0.5 pl-0.5 pr-1 text-left text-inherit",
                  openable ? "cursor-pointer" : "cursor-default",
                )}
              >
                {/* 缩略图和图标占同一个方格 —— 一排里有图有文件时,名字仍然从同一列开始。 */}
                <span className="grid size-5 shrink-0 place-items-center overflow-hidden rounded bg-muted text-muted-foreground">
                  {chip.thumbnail ? (
                    <FallbackImage src={chip.thumbnail} alt="" className="size-5 object-cover" loading="lazy" />
                  ) : (
                    chip.icon
                  )}
                </span>
                <Truncate>{chip.label}</Truncate>
              </button>
              {chip.warning && (
                <Hint label={chip.warning}>
                  <span data-composer-warning="" className="ml-1 grid size-3.5 shrink-0 place-items-center text-warning">
                    <CircleAlert size={14} aria-hidden />
                  </span>
                </Hint>
              )}
              {chip.accessory}
              <IconButton
                unstyled
                className="inline-flex cursor-pointer border-0 bg-transparent p-0 text-muted-foreground hover:text-foreground"
                label={`${t("close")} ${chip.label}`}
                onClick={chip.onRemove}
              >
                <X size={11} />
              </IconButton>
            </span>
          );
        })}
        {uploading && <span className="text-ui-xs text-muted-foreground">{t("composerUploading")}</span>}
      </div>

      <Dialog open={Boolean(reading)} onOpenChange={(open) => !open && setReading(null)}>
        <DialogContent className="max-w-[min(46rem,calc(100vw-2rem))]">
          <DialogHeader>
            <DialogTitle className="truncate">{reading?.title}</DialogTitle>
          </DialogHeader>
          {/* 原样显示,不渲染 markdown:这里要看的是"我到底带上去了什么",而渲染过的版本
              和真正发出去的那段字不是一一对应的。弹窗自己就是一层表面,里面不再套底色框;
              同色系底框只会看起来像多出一层内边距,用一条左边条分组。 */}
          <pre className="m-0 max-h-[60vh] overflow-auto whitespace-pre-wrap break-words border-l-2 border-border-strong pl-3 font-sans text-ui-sm leading-relaxed text-foreground">
            {reading?.body}
          </pre>
        </DialogContent>
      </Dialog>
    </>
  );
}
