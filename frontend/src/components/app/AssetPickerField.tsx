import React from "react";
import { ChevronDown, Image as ImageIcon, Video } from "lucide-react";

import { useAssetSearch } from "@/lib/assetQueries";
import { useI18n } from "@/app/preferences";
import { AssetGridPicker, type GridAsset } from "@/components/app/AssetGridPicker";
import { Button } from "@/components/ui/button";
import { Truncate } from "@/components/ui/truncate";
import { cn } from "@/lib/utils";

/**
 * 发布页的「成片素材」——**点开弹窗挑一份**。
 *
 * 此前是一个就地展开的下拉(几十份素材的名字排成一列,滚起来像日志;和「从素材库里挑素材」这件事在
 * 应用里别处长的样子也不一样)。应用里挑媒体只有一种样子:那个**缩略图当主角的弹窗**
 * (见 `components/app/AssetGridPicker`,画板、参考图、换素材都用它)。
 *
 * 所以这里只做一件事:一个长得像输入框的触发器(显示当前成片名)+ 那个共用弹窗,单选,
 * 点一格就选中并关窗。素材库的筛选、搜索、翻页、上传都在弹窗里(和画板挑素材同一套)。
 */
export function AssetPickerField({
  workspaceId,
  value,
  label,
  placeholder,
  onChange,
  kind = ["video"],
  dialogTitle,
  dialogDescription,
  emptyTitle,
  emptyBody,
  allowClear = false,
  clearLabel,
}: {
  workspaceId: string;
  /** 选中的素材 id(空 = 还没挑)。 */
  value: string;
  /** 当前成片的名字(调用方已经知道,不必为本字段再查一次)。 */
  label: string;
  placeholder: string;
  onChange: (assetId: string, name: string) => void;
  /** 挑哪一种素材;默认是发布成片(视频)。 */
  kind?: readonly ("video" | "image" | "audio" | "document")[];
  dialogTitle?: string;
  dialogDescription?: string;
  emptyTitle?: string;
  emptyBody?: string;
  /** 允许清空选择(可选字段)。 */
  allowClear?: boolean;
  clearLabel?: string;
}) {
  const t = useI18n();
  const [open, setOpen] = React.useState(false);
  const library = useAssetSearch(
    { workspace_id: workspaceId, kind: [...kind] },
    { enabled: open },
  );
  const icon = kind.includes("image") && !kind.includes("video") ? <ImageIcon size={14} className="shrink-0 text-muted-foreground" /> : <Video size={14} className="shrink-0 text-muted-foreground" />;
  const title = dialogTitle ?? t("publishPickVideoTitle");
  const description = dialogDescription ?? t("publishPickVideoDesc");
  const noResultsTitle = emptyTitle ?? t("publishNoVideos");
  const fallbackName = kind.includes("image") && !kind.includes("video") ? t("publishPickCoverFallback") : t("publishAssetFallbackName");

  const pick = (asset: GridAsset) => {
    onChange(asset.id, asset.name || asset.original_filename || fallbackName);
    setOpen(false);
  };

  return (
    <>
      {/*: 触发器用共用的 Button(不手写 `<button>`,见 design/nativeButtons):外形仍是「一个字段」——
          和旁边的输入框同高同描边,右边一枚箭头;它点开的是一整个挑素材的弹窗。 */}
      <Button
        variant="outline"
        //: Button 的默认档就是 40px(和字段同高),不必再写 size。
        className="w-full justify-between font-normal"
        data-asset-picker=""
        aria-label={placeholder}
        onClick={() => setOpen(true)}
      >
        <span className="flex min-w-0 items-center gap-2">
          {icon}
          <Truncate className={cn("min-w-0", !value && "text-muted-foreground")}>{value ? label : placeholder}</Truncate>
        </span>
        <ChevronDown size={14} className="shrink-0 text-muted-foreground" />
      </Button>
      {/*: 弹窗**开着才挂**:`AssetGridPicker` 要用图片预览的上下文(它自己那层 Provider 在弹窗里),
          常挂着会在没有预览 Provider 的地方渲染 —— 单测里就是一句 "useImagePreview must be used inside"。 */}
      {open && (
      <AssetGridPicker
        open={open}
        onOpenChange={setOpen}
        title={title}
        description={description}
        searchLabel={t("searchAssets")}
        query={library.text}
        onQueryChange={library.search}
        items={library.items}
        onActivate={pick}
        pending={library.isLoading}
        error={library.isError ? library.error.message : null}
        onRetry={() => void library.refetch()}
        onReachEnd={library.hasNextPage ? () => void (library.isFetchingNextPage || library.fetchNextPage()) : undefined}
        loadingMore={library.isFetchingNextPage}
        empty={
          library.text.trim()
            ? { icon: kind.includes("image") && !kind.includes("video") ? <ImageIcon /> : <Video />, title: t("studioNoMatches"), body: t("studioNoMatchesHint") }
            : { icon: kind.includes("image") && !kind.includes("video") ? <ImageIcon /> : <Video />, title: noResultsTitle, body: emptyBody ?? description }
        }
        footer={
          <div className="flex items-center gap-2">
            {allowClear && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => {
                  onChange("", "");
                  setOpen(false);
                }}
              >
                {clearLabel ?? t("publishCoverNone")}
              </Button>
            )}
            <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
              {t("close")}
            </Button>
          </div>
        }
      />
      )}
    </>
  );
}
