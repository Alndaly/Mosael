import React from "react";
import { ImageOff, Paperclip } from "lucide-react";

import { assetFileUrl, assetPreviewUrl } from "@/api/client";
import { useAssetImage } from "@/components/app/useAssetImage";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { cn } from "@/lib/utils";
import { useImagePreview, type ImagePreviewItem } from "@/components/app/image-preview";
import { AudioPlayerBar, VideoPlayer } from "@/components/app/media-playback";
import { ViewFullSizeButton } from "@/components/app/view-full-size";

/**
 * 一份素材在灯箱里是哪一项 —— 图走预览地址(HEIC 这类浏览器解不了的原图,后端转好了一份),视频走原文件、
 * 标上 `video`(同一个灯箱换成播放器)。音频、文档没有画面,不进灯箱:返回 null。
 *
 * **点开的那一项和画廊里的那一项必须是同一个地址**:灯箱按 src 找「从第几张开始」,对不上就从第一张开始 ——
 * 点的是第三张,打开的却是第一张。所以缩略图点开时也走这里,不各写一份。
 */
export function assetPreviewItem(asset: { id: string; kind: string; name?: string | null; original_filename?: string | null }): ImagePreviewItem | null {
  const title = asset.name || asset.original_filename || undefined;
  //: `assetId` 一起带上:灯箱顶上那颗「保存到本地」按它取**原始文件**(src 对图来说是预览地址)。
  //: 从这里出去的每一项都是素材库里的,所以凡是走 assetPreviewItem / assetGallery 的地方自动就有。
  if (asset.kind === "image") return { src: assetPreviewUrl(asset.id), title, assetId: asset.id };
  if (asset.kind === "video") return { src: assetFileUrl(asset.id), title, video: true, assetId: asset.id };
  return null;
}

/** 一组素材里能进灯箱的那些,按原来的先后。 */
export function assetGallery(assets: readonly Parameters<typeof assetPreviewItem>[0][]): ImagePreviewItem[] {
  return assets.flatMap((asset) => assetPreviewItem(asset) ?? []);
}

/**
 * 一个素材的行内预览:图出图、视频出播放器、音频出音轨,其余退回文件胶囊。
 *
 * 抽出来是因为有两个消费方 —— 智能体对话里的附件,和工作流执行历史里的产物。此前只有前者
 * 有预览,后者把 `asset_id: 535f288eaeb4…` 一串裸 id 直接铺在文本块里:同一次生成,在对话里
 * 是一张图,在历史里是一串十六进制,用户还得自己去素材库翻。
 *
 * 尺寸交给调用方(`className`):对话气泡里可以铺得大些,历史面板那种窄列要压扁。
 */
/** 从 `<img>` 的尺寸类里挑出能用在块上的:`object-*`(`object-cover` 这类只对替换元素有意义)和 `block` 去掉,
 *  高宽圆角那些照旧 —— 占位仍占着原来那张图的位置,不跳版。 */
function boxClasses(className?: string): string {
  return (className ?? "")
    .split(/\s+/)
    .filter((one) => one && one !== "block" && !one.startsWith("object-"))
    .join(" ");
}

/**
 * 取不到的素材占位:一块安静的底 + 一个断图图标 + 一句「素材已删除」。
 *
 * 两点是按维护者截图定的(无限画布、工作流节点里的产出被删之后):调用方给的是**照 `<img>` 写的**类,
 * 照单全收会连 `object-cover` 一起吃进来;而内容用 `place-items-center` 时,高的盒子里两个网格行会被拉开 ——
 * 图标在上、字在下,中间一大片空。所以:尺寸类留下、图片专有的去掉,内容用 `place-content-center`
 * **当一整块居中**,窄的格子里字截断(完整名字在悬停说明里)。
 */
function MissingImage({ name, label, className, plain, onRetry }: {
  name: string; label: string; className?: string;
  /** 画布节点里由外层容器统一收边(和图片那条路一致):不自己再描一圈。 */
  plain?: boolean;
  /** 一时取不到(不是被删了):给一颗「重试」。 */
  onRetry?: () => void;
}) {
  const t = useI18n();
  return (
    <Hint label={name}>
      <div
        data-asset-missing=""
        role="img"
        aria-label={`${name}: ${label}`}
        className={cn(
          "grid min-h-0 place-content-center overflow-hidden bg-control text-ui-2xs text-muted-foreground",
          !plain && "rounded-lg border border-border",
          boxClasses(className) || "min-h-16 w-full",
        )}
      >
        <span className="flex min-w-0 max-w-full flex-col items-center gap-1 px-2 text-center">
          <ImageOff size={16} aria-hidden />
          {/* 截断走全站那一个(见 components/ui/truncate):真被截断时悬停能看全 */}
          <Truncate>{label}</Truncate>
          {onRetry && (
            //: nodrag:画布节点里按下去是点它,不是拖那一格。
            <Button variant="inline" className="nodrag" onClick={(event) => { event.stopPropagation(); onRetry(); }}>
              {t("assetPreviewRetry")}
            </Button>
          )}
        </span>
      </div>
    </Hint>
  );
}

export function AssetInlinePreview({
  assetId,
  name,
  kind,
  className,
  lazy = true,
  plain = false,
  preview = "click",
  hint = true,
  onNaturalSize,
  gallery,
  imageFallback,
  onOpenFile,
}: {
  assetId: string;
  name: string;
  kind: string;
  /** 覆盖媒体元素的尺寸约束。默认按对话气泡的刻度。 */
  className?: string;
  /** 去掉自带的边框与黑底。画布节点里由外层容器统一收边,元素各带一圈边框会显得碎。 */
  plain?: boolean;
  /**
   * 怎么开大图。
   * - `click`:点图就开(对话气泡、检查器 —— 那里点一下没有别的意思)。
   * - `button`:图不接管点击,角上压一颗「看大图」(工作流画布上的节点 —— 点一下的意思是「选中这个节点」,
   *   被预览抢走的话,节点的检查器就弹不出来了)。
   * - `off`:不开(画板的图片格:看大图走操作条上的「预览」;能力面板里那张认脸用的小图)。
   * 视频三种都由播放器自己的「全屏」那颗来开,`off` 时它退回浏览器原生全屏。
   */
  preview?: "click" | "button" | "off";
  /** 悬停时是否用 `name` 做提示。画布图片节点关掉 —— 那里的 `name` 往往是整段提示词，悬停会盖住节点。 */
  hint?: boolean;
  /** 懒加载。**画布节点里必须关掉**:React Flow 的视口是 transform 变换过的,浏览器据此
   *  判断"还没进视野"而迟迟不发请求,图片就一直是 0×0,节点上看着像没产出。 */
  lazy?: boolean;
  /** 媒体的**自然尺寸**加载出来时报一次。画布节点用它把自己的宽高比校正成画面的比例 ——
   *  不校正的话 16:9 的片子摆在 1.6:1 的框里,上下各留一条黑边。可选:别的消费方不关心。 */
  onNaturalSize?: (width: number, height: number) => void;
  /** 同一聊天/生成批次里的媒体。react-photo-view 用它提供左右翻页与计数。 */
  gallery?: ImagePreviewItem[];
  /** Scene cards can explain a missing preview instead of displaying a broken image. */
  imageFallback?: React.ReactNode;
  /** 文档这类只剩文件胶囊的素材,点开怎么看。给了胶囊就是一颗按钮;没给就只是个标签。
   *  详情弹窗住在素材功能里,这一层不认识它,所以由调用方传进来。 */
  onOpenFile?: () => void;
}) {
  const t = useI18n();
  const { openImagePreview } = useImagePreview();
  const image = useAssetImage(assetId);
  const src = kind === "image" ? image.src : assetFileUrl(assetId);
  const openPreview = () =>
    openImagePreview({
      src,
      title: name,
      //: 这一份是哪份素材 —— 灯箱顶上的「保存到本地」按它取原始文件(见 imagePreviewContext)。
      assetId,
      ...(kind === "video" ? { video: true } : {}),
      ...(gallery?.length ? { gallery } : {}),
    });

  if (kind === "image") {
    //: 预览地址和原文件都取不到:给一块正经的占位,不要浏览器那张破图。**默认就有**,不靠调用方传 —— 破图不是
    //: 「一种样式选择」,是界面坏了;要让某个调用方自己画(能力面板那张认脸的小图),用 imageFallback 覆盖。
    //: 只有服务端说这份素材不在了才写「已删除」;一时取不到(后端重启、网络抖)写「加载不出来」,给一颗重试(见 useAssetImage)。
    if (image.state === "gone") {
      return <>{imageFallback ?? <MissingImage name={name} label={t("assetPreviewGone")} className={className} plain={plain} />}</>;
    }
    if (image.state === "unavailable") {
      return <>{imageFallback ?? <MissingImage name={name} label={t("assetPreviewUnavailable")} className={className} plain={plain} onRetry={image.retry} />}</>;
    }
    const picture = (
      <img
        src={src}
        onError={image.onError}
        alt={name}
        loading={lazy ? "lazy" : "eager"}
        className={className ?? "block max-h-[180px] w-auto max-w-full object-contain"}
        onLoad={(event) => {
          const img = event.currentTarget;
          if (img.naturalWidth && img.naturalHeight) onNaturalSize?.(img.naturalWidth, img.naturalHeight);
        }}
      />
    );
    //: **不点开预览的时候连按钮都不要**。只把 onClick 摘掉的话,外面那层按钮和它的放大镜
    //: 光标还在 —— 鼠标一悬上去就说「这儿能点开」,点了却什么都不发生。
    if (preview === "off") return hint ? <Hint label={name}>{picture}</Hint> : picture;
    if (preview === "button") {
      return (
        <span className="group/preview relative block min-w-0">
          <Hint label={name}>{picture}</Hint>
          <ViewFullSizeButton name={name} onOpen={openPreview} className="right-1.5 top-1.5" />
        </span>
      );
    }
    return (
      <Hint label={name}>
        <button
          type="button"
          className={cn(
            "block max-w-full cursor-zoom-in overflow-hidden p-0",
            plain ? "w-full border-0 bg-transparent" : "w-fit rounded-lg border border-border bg-black",
          )}
          onClick={openPreview}
        >
          {picture}
        </button>
      </Hint>
    );
  }
  if (kind === "video") {
    return (
      <VideoPlayer
        key={assetId}
        assetSrc={src}
        compact
        className={cn("max-w-full", className ?? "h-[160px] w-[260px] rounded-lg")}
        onNaturalSize={onNaturalSize}
        onExpand={preview === "off" ? undefined : openPreview}
      />
    );
  }
  if (kind === "audio") {
    //: 不用原生 controls —— 全站共享的音频条(media-playback)。不挂 nodrag:播放键点一下
    //: 不是拖动,进度条的 nodrag 写在 Scrubber 自己内部。
    return <AudioPlayerBar src={src} className={cn("h-10 rounded-lg border border-border bg-panel", className ?? "w-[260px] max-w-full")} />;
  }
  const chip = "inline-flex max-w-full items-center gap-1.5 rounded-lg border border-border bg-panel px-2 py-1 text-ui-xs text-muted-foreground";
  const label = (
    <>
      <Paperclip size={12} className="shrink-0" />
      <Truncate>{name}</Truncate>
    </>
  );
  if (onOpenFile) {
    return (
      <button type="button" className={cn(chip, "cursor-pointer hover:bg-control hover:text-foreground")} onClick={onOpenFile}>
        {label}
      </button>
    );
  }
  return <span className={chip}>{label}</span>;
}
