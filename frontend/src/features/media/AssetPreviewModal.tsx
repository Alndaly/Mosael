import * as React from "react";
import { useQuery } from "@tanstack/react-query";
import { assetKeys } from "@/api/queryKeys";
import { ArrowLeft, Check, Copy, Download, Maximize2 } from "lucide-react";
import { toast } from "sonner";

import { assetFileUrl, assetPreviewUrl, getAsset, getAssetUsage, type Asset, type AssetUsage } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { useI18n } from "@/app/preferences";
import { ActionMenu, type MenuAction } from "@/components/app/ActionMenu";
import { Badge } from "@/components/ui/badge";
import { FallbackImage } from "@/components/ui/fallback-image";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Hint } from "@/components/ui/tooltip";
import { Truncate } from "@/components/ui/truncate";
import { useImagePreview } from "@/components/app/image-preview";
import { MediaPreviewPlayer } from "@/components/app/MediaPreviewPlayer";
import { AssetEntitiesList } from "@/features/entities/AssetEntities";
import { AssetLineageList } from "@/features/media/AssetLineage";
import { ScrubActionButton, ScrubMetadataPanel, useScrubRun } from "@/features/media/ScrubMetadata";
import { ShotBreakdownPanel } from "@/features/media/ShotBreakdownPanel";
import { assetOriginKey, showsContainsAi } from "@/lib/assetOrigin";
import { saveAssetToDisk } from "@/lib/download";
import { cn } from "@/lib/utils";
import { assetKindKey } from "@/lib/assetKinds";
import { DocumentReader } from "@/features/media/DocumentReader";
import { documentFacts } from "@/lib/assetKinds";
import { formatTimecode, parseServerTime } from "@/lib/time";
import { boardHref, openBoard } from "@/lib/deepLink";

/** 后端时间是无时区的 UTC ISO 串;补 Z 再按本地时区显示到分钟。 */
function formatDateTime(iso: string): string {
  const date = parseServerTime(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${p(date.getMonth() + 1)}-${p(date.getDate())} ${p(date.getHours())}:${p(date.getMinutes())}`;
}

/** 最大公约数,用来把 1920×1080 化简成 16:9 之类的宽高比。 */
function aspectRatio(w: number, h: number): string {
  const gcd = (a: number, b: number): number => (b === 0 ? a : gcd(b, a % b));
  const g = gcd(w, h) || 1;
  return `${Math.round(w / g)}:${Math.round(h / g)}`;
}

function InfoRow({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[88px_minmax(0,1fr)] items-baseline gap-3">
      <dt className="text-ui-xs text-muted-foreground">{label}</dt>
      <dd className="m-0 min-w-0 text-ui-sm text-foreground [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

/** 入库时记下的出处:网页来源与外部参考库的作者 / 许可。它们不参与筛选,但删改前要看得见。 */
function ProvenanceRows({ media }: { media: Asset["media_info"] }) {
  const t = useI18n();
  const raw = media as Record<string, unknown>;
  const external = raw.external_source && typeof raw.external_source === "object"
    ? raw.external_source as Record<string, unknown>
    : null;
  const sourceUrl = typeof raw.source_url === "string" ? raw.source_url : "";
  const pageUrl = typeof raw.page_url === "string" ? raw.page_url : "";
  const pageTitle = typeof raw.page_title === "string" ? raw.page_title : "";
  const externalUrl = typeof external?.url === "string" ? external.url : "";
  const externalAuthor = typeof external?.author === "string" ? external.author : "";
  const externalLicense = typeof external?.license === "string" ? external.license : "";
  const externalTitle = typeof external?.title === "string" ? external.title : "";
  const link = (href: string, label: string) => (
    <a href={href} target="_blank" rel="noreferrer" className="text-primary hover:underline">
      {label || href}
    </a>
  );
  return (
    <>
      {sourceUrl && <InfoRow label={t("assetSourceUrl")}>{link(sourceUrl, sourceUrl)}</InfoRow>}
      {pageUrl && (
        <InfoRow label={t("assetSourcePage")}>
          {link(pageUrl, pageTitle || pageUrl)}
        </InfoRow>
      )}
      {(externalTitle || externalAuthor || externalLicense || externalUrl) && (
        <InfoRow label={t("assetExternalTitle")}>
          <div className="grid gap-0.5">
            {externalTitle && <span>{externalTitle}</span>}
            {externalAuthor && <span>{t("assetExternalAuthor")}: {externalAuthor}</span>}
            {externalLicense && <span>{t("assetExternalLicense")}: {externalLicense}</span>}
            {externalUrl && link(externalUrl, externalUrl)}
          </div>
        </InfoRow>
      )}
    </>
  );
}

/** 素材用在哪里:画板格、工作流节点、时间线片段。删除前的影响面就在这里。 */
function AssetUsageRows({ assetId }: { assetId: string }) {
  const t = useI18n();
  const usage = useQuery({
    queryKey: assetKeys.usage(assetId),
    queryFn: () => getAssetUsage(assetId),
  });
  if (usage.isPending) return <span className="text-muted-foreground">{t("pageLoading")}</span>;
  if (usage.isError) return <span className="text-muted-foreground">{usage.error.message}</span>;
  const data: AssetUsage = usage.data;
  const groups = [
    {
      label: t("assetUsageBoards"),
      rows: data.boards.map((one) => ({ id: one.id, name: one.name, href: boardHref(one.id), onOpen: () => openBoard(one.id) })),
    },
    {
      label: t("assetUsageWorkflows"),
      rows: data.workflows.map((one) => ({ id: one.id, name: one.name, href: `#/workflows?workflow=${encodeURIComponent(one.id)}`, onOpen: undefined })),
    },
    {
      label: t("assetUsageSequences"),
      rows: data.sequences.map((one) => ({
        id: one.id,
        name: `${one.project_name} / ${one.name} · ${t("assetUsageClips").replace("{n}", String(one.clips))}`,
        href: `#/editor?p=${encodeURIComponent(one.project_id)}&s=${encodeURIComponent(one.id)}`,
        onOpen: undefined,
      })),
    },
  ].filter((group) => group.rows.length > 0);
  if (groups.length === 0) return <span className="text-muted-foreground">{t("assetUsageNone")}</span>;
  return (
    <div className="grid gap-1.5">
      {groups.map((group) => (
        <div key={group.label} className="grid gap-0.5">
          <span className="text-ui-xs text-muted-foreground">{group.label}</span>
          {group.rows.map((row) => (
            <a key={row.id} href={row.href} onClick={row.onOpen ? (event) => { event.preventDefault(); row.onOpen(); } : undefined} className="text-ui-sm text-primary hover:underline">
              {row.name}
            </a>
          ))}
        </div>
      ))}
    </div>
  );
}

/**
 * 素材详情预览:顶部标题和分类,下方媒体与元数据;窄窗口将元数据移到媒体下方。
 * 图片可继续点开全屏,视频和音频共用播放控件。
 */
export function AssetPreviewModal({
  asset,
  onClose,
  actions,
}: {
  asset: Asset | null;
  onClose: () => void;
  /**
   * 这一份能做的事(改名、打标签、设为参考图、转 GIF、分离音轨、删除……),和卡片的 ⋯ / 右键同一组。头部前三个摆成按钮,其余收进 ⋯。
   * 此前详情里一个操作都没有:从 ⌘K、深链、通知跳过来看完想改名、删掉,只能关掉再去几百张的网格里找(体检 UM-13)。
   * 不给就只剩弹窗自带的那颗「保存到本地」(见下面 headerActions)。只对打开的那一份给,顺着「来自」点进去看的出处不给。
   */
  actions?: (asset: Asset) => MenuAction[];
}) {
  const t = useI18n();
  const { openImagePreview, isImagePreviewOpen } = useImagePreview();
  const [copied, setCopied] = React.useState(false);
  //: 点镜头表里某一镜那一行时,左栏播放器要跳到第几秒(ADR 0061 §5)。每次点都给一个新的对象 ——
  //: 同一个秒数连点两下也要跳第二次(见 MediaPreviewPlayer 的 seekTo)。
  const [seekTo, setSeekTo] = React.useState<{ seconds: number; seq: number } | null>(null);
  //: 左栏播放器现在在第几秒 —— 右栏的节奏条据此高亮当前镜(ADR 0061 §5)。播放器自己的 `at` 报上来,
  //: 不另开一路时间状态;换一份素材就归零。
  const [playhead, setPlayhead] = React.useState(0);
  //: 「清除元数据」(ADR 0062)那一份状态:**整份详情只拿一次**,头部那颗按钮和右栏那一块读的是同一条
  //: 任务(两处各拉一次列表,两边会在轮询之间看到不同的进度)。不是视频时它自己什么都不做。
  const scrub = useScrubRun(asset);
  //: 那个确认面板开着没有 —— 由头部那颗按钮开、面板自己关。
  const [scrubOpen, setScrubOpen] = React.useState(false);
  // 顺着「来自」点进去看的出处:栈顶是正在看的那一份,「返回上一份」退一格。换了一份素材就清空。
  // 点的那一刻取一次就够(不进查询缓存):这张弹窗在很多地方是独立挂的,不该为了它要求外面有查询上下文。
  const [trail, setTrail] = React.useState<Asset[]>([]);
  const shownId = trail.at(-1)?.id ?? asset?.id;
  React.useEffect(() => {
    setTrail([]);
  }, [asset?.id]);
  React.useEffect(() => {
    setCopied(false);
    setSeekTo(null);
    setPlayhead(0);
    setScrubOpen(false);
  }, [shownId]);

  if (!asset) return <Dialog open={false} onOpenChange={(open) => !open && onClose()} />;

  const shown = trail.at(-1) ?? asset;
  const openSource = (id: string) => {
    getAsset(id).then(
      (source) => setTrail((now) => [...now, source]),
      (error: unknown) => toast.error(errorText(error)),
    );
  };
  const media = shown.media_info ?? {};
  const width = Number(media.width) || 0;
  const height = Number(media.height) || 0;
  const fps = Number(media.fps) || 0;
  const duration = media.duration != null ? Number(media.duration) : null;
  // Chromium does not decode HEIC/HEIF. Images must use the backend's browser-compatible
  // representation; video and audio still stream the untouched original file.
  const src = shown.kind === "image" ? assetPreviewUrl(shown.id) : assetFileUrl(shown.id);
  const kindLabel = t(assetKindKey(shown.kind));
  const tags = shown.tags ?? [];

  const copyId = () => {
    void navigator.clipboard.writeText(shown.id).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    });
  };

  const handleOpenChange = (open: boolean) => {
    // PhotoSlider lives in its own portal above this Dialog. Its Esc and pointer events are
    // "outside" from Radix's perspective, so both modal layers otherwise close together.
    if (!open && !isImagePreviewOpen) onClose();
  };

  //: **每一份素材的详情里都有「保存到本地」。** 此前这一颗只有素材管理页那颗(以及 AI 工作台的音频结果):
  //: 从 ⌘K、通知、对话附件、工具结果、画板参考槽点开看完想存下来,得先自己知道去素材库翻出同一张。
  //:
  //: 摆在**弹窗自己**身上,不要求每个调用方记得传 —— 以后新开一个入口自动就有。调用方那一组里
  //: 已经有一条同名的(素材管理页给的就是它)就只留一条:头一排只有三个位子,重复的那条会把
  //: 它后面的「改名」「打标签」挤进 ⋯。
  //:
  //: 存的是**正在看的这一份**(顺着「来自」点进去看的出处也一样),走 `/file` 取原始字节。
  const headerActions: MenuAction[] = [
    { label: t("assetSaveLocal"), icon: <Download />, onSelect: () => saveAssetToDisk(shown) },
    ...(actions && shown.id === asset.id ? actions(asset) : []).filter((action) => action.label !== t("assetSaveLocal")),
  ];

  return (
    <Dialog open onOpenChange={handleOpenChange}>
      <DialogContent className={cn("w-[min(1040px,calc(100vw-32px))] max-w-[calc(100vw-32px)] grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] gap-0 overflow-hidden p-0", shown.kind === "audio" ? "h-[min(480px,86dvh)] md:w-[min(880px,calc(100vw-32px))]" : shown.kind === "document" ? "h-[min(900px,90dvh)] md:w-[min(1480px,calc(100vw-32px))]" : "h-[min(720px,86dvh)]")}>
        {/* 「让路给右上角那颗 X」的内边距只属于标题那一行(pr-10);整颗 header 都 pr 的话,
            下面那排动作钮的右缘会悬空 56px,和角上的 X 对不上(维护者截图:奇怪的间距)。 */}
        <header className="grid min-w-0 gap-2 border-b border-divider px-5 py-4">
          {trail.length > 0 && (
            <button
              type="button"
              className="inline-flex w-fit cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-ui-xs text-muted-foreground hover:text-foreground"
              onClick={() => setTrail((now) => now.slice(0, -1))}
            >
              <ArrowLeft size={12} /> {t("assetLineageBack")}
            </button>
          )}
          <DialogTitle className="min-w-0 max-h-24 overflow-y-auto whitespace-normal pr-10 text-ui-lg leading-snug [overflow-wrap:anywhere]">{shown.name}</DialogTitle>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant="secondary">{kindLabel}</Badge>
            <Badge variant="outline">{t(assetOriginKey(shown))}</Badge>
            {showsContainsAi(shown) && <Badge variant="outline">{t("mediaSourceContainsAi")}</Badge>}
          </div>
        </header>
        <div className="grid min-h-0 min-w-0 grid-cols-[minmax(0,1fr)] grid-rows-[minmax(200px,1fr)_minmax(0,180px)] md:grid-cols-[minmax(0,1fr)_300px] md:grid-rows-[minmax(0,1fr)]">
          <div className="relative grid min-h-0 min-w-0 grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,1fr)] overflow-hidden bg-workspace-subtle">
            {(shown.kind === "video" || shown.kind === "audio") && (
              <MediaPreviewPlayer
                key={shown.id}
                kind={shown.kind}
                src={src}
                assetId={shown.id}
                seekTo={shown.kind === "video" ? seekTo : null}
                onTime={setPlayhead}
              />
            )}
            {shown.kind === "document" && <DocumentReader assetId={shown.id} />}
            {shown.kind === "image" && (
              // 悬停时右下角那块「点击查看大图」就是说明,不再另挂一条。
              <button
                type="button"
                className="group/zoom relative grid h-full min-h-0 w-full min-w-0 cursor-zoom-in place-items-center border-0 bg-transparent p-4"
                onClick={() => openImagePreview({ src, title: shown.name, assetId: shown.id })}
              >
                <FallbackImage className="h-full min-h-0 w-full min-w-0 object-contain" src={src} alt={shown.name} />
                <span className="pointer-events-none absolute bottom-3 right-3 inline-flex items-center gap-1 rounded-md bg-black/60 px-2 py-1 text-ui-xs text-white opacity-0 transition-opacity duration-160 group-hover/zoom:opacity-100 group-focus-visible/zoom:opacity-100">
                  <Maximize2 size={12} /> {t("assetClickToZoom")}
                </span>
              </button>
            )}
          </div>
          <div className="grid min-h-0 min-w-0 grid-cols-[minmax(0,1fr)] content-start gap-5 overflow-y-auto border-t border-divider bg-workspace-panel p-5 md:border-l md:border-t-0">
            {tags.length > 0 && (
              <div className="grid gap-1">
                <span className="text-ui-xs text-muted-foreground">{t("assetTagsLabel")}</span>
                <div className="flex flex-wrap gap-1">
                  {tags.map((tag) => (
                    <span
                      className="inline-flex max-w-full items-center break-all rounded-full bg-control px-2 py-px text-ui-xs text-muted-foreground"
                      key={tag}
                    >
                      {tag}
                    </span>
                  ))}
                </div>
              </div>
            )}
            <dl className="m-0 grid min-w-0 gap-4">
              {width > 0 && height > 0 && (
                <InfoRow label={t("assetDimensions")}>
                  <span className="font-mono tabular-nums">{width}×{height}</span>
                  <span className="ml-1.5 text-muted-foreground">({aspectRatio(width, height)})</span>
                </InfoRow>
              )}
              {shown.kind !== "image" && duration != null && duration > 0 && (
                <InfoRow label={t("duration")}>
                  <span className="font-mono tabular-nums">{formatTimecode(duration)}</span>
                </InfoRow>
              )}
              {shown.kind === "video" && fps > 0 && (
                <InfoRow label={t("assetFps")}>
                  <span className="font-mono tabular-nums">{Math.round(fps)}fps</span>
                </InfoRow>
              )}
              {shown.kind === "document" && (
                <InfoRow label={t("assetFormat")}>
                  <span className="font-mono tabular-nums">{documentFacts(shown)}</span>
                </InfoRow>
              )}
              {shown.original_filename && shown.original_filename !== shown.name && (
                <InfoRow label={t("assetOriginalName")}>{shown.original_filename}</InfoRow>
              )}
              <ProvenanceRows media={media} />
              {/* 它是从哪几份、经过什么操作做出来的(截取、转 GIF、导出成片……),点一下看那一份。 */}
              {(shown.derived_from?.length ?? 0) > 0 && (
                <InfoRow label={t("assetLineageTitle")}>
                  <AssetLineageList assetId={shown.id} onOpen={openSource} />
                </InfoRow>
              )}
              {/* 这张图是哪些资产的参考图(ADR 0027)。删这份素材时,它们各少一张参考图。 */}
              {(shown.kind === "image" || shown.kind === "video") && (
                <InfoRow label={t("assetEntitiesTitle")}>
                  <AssetEntitiesList asset={shown} />
                </InfoRow>
              )}
              <InfoRow label={t("assetUsageTitle")}>
                <AssetUsageRows assetId={shown.id} />
              </InfoRow>
              {shown.created_at && (
                <InfoRow label={t("assetCreated")}>
                  <span className="font-mono tabular-nums">{formatDateTime(shown.created_at)}</span>
                </InfoRow>
              )}
              <InfoRow label="ID">
                <Hint label={copied ? t("assetIdCopied") : t("assetCopyId")}>
                  <button
                    type="button"
                    onClick={copyId}
                    className="group/id inline-flex max-w-full items-center gap-1 rounded-sm text-left font-mono text-ui-xs tabular-nums text-muted-foreground transition-colors hover:text-foreground"
                  >
                    <Truncate>{shown.id}</Truncate>
                    {copied ? (
                      <Check size={12} className="shrink-0 text-success" />
                    ) : (
                      <Copy size={12} className={cn("shrink-0 opacity-0 transition-opacity group-hover/id:opacity-100")} />
                    )}
                  </button>
                </Hint>
              </InfoRow>
            </dl>
            {/* 镜头表(ADR 0061 §5)只对视频有:一列镜头,点一行让上面的播放器跳到那一镜。 */}
            {shown.kind === "video" && (
              <ShotBreakdownPanel
                asset={shown}
                playhead={playhead}
                onSeek={(seconds) => setSeekTo((now) => ({ seconds, seq: (now?.seq ?? 0) + 1 }))}
              />
            )}
            {/* 清除元数据(ADR 0062)跑完之后的那几样出口:打开新素材 / 看对账 / 十道门 / 清掉了什么。 */}
            <ScrubMetadataPanel asset={shown} run={scrub} onOpenAsset={openSource} />
            {/* 「把它交出去」的那几个动作(保存/改名/打标签/⋯)住在信息面板底部 —— 维护者定:
                不放头部那一排(右侧要悬空避开关闭钮,看着奇怪)。 */}
            <div className="mt-auto border-t border-divider pt-4">
              <DetailActions
                actions={headerActions}
                label={t("studioActions")}
                pinned={
                  shown.kind === "video"
                    ? <ScrubActionButton asset={shown} run={scrub} open={scrubOpen} onOpenChange={setScrubOpen} />
                    : null
                }
              />
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/**
 * 右侧信息面板底部那一排:前三个(下载、改名、打标签)摆成按钮,其余收进 ⋯ —— 和卡片的菜单同一组,不另起一套。
 *
 * `pinned` 是**详情自己带的那一颗**(视频的「清除元数据…」):它排在「保存到本地」前面 ——
 * 这份素材上"把它交出去"的两个动作挨着。**它也占那一排的三个位子之一**(见下面那两句注释):
 * 视频上是「清除元数据 / 保存到本地 / <调用方的第一个动作>」,图片上是原来那三个。
 */
function DetailActions({ actions, label, pinned }: { actions: MenuAction[]; label: string; pinned?: React.ReactNode }) {
  //: `pinned` 是一颗**真的**会渲染出来的按钮时它占一个位子(视频);渲染成 `null` 时(图片、音频、
  //: 文档)不占 —— 否则那三个位子里会空掉一个,「打标签」被白白挤进 ⋯。
  const slots = pinned ? 2 : 3;
  const shown = actions.filter((action) => !action.destructive).slice(0, slots);
  const rest = actions.filter((action) => !shown.includes(action));
  return (
    <div data-asset-detail-actions="" className="ml-auto flex flex-wrap items-center gap-1">
      {pinned}
      {shown.map((action) => (
        //: 摆成按钮的那几个照样说得出为什么点不了(只读成员,见 MenuAction.disabledReason):菜单里写在条目下面,这里悬停说。
        <Hint key={action.label} disabledReason={action.disabledReason}>
          <Button variant="outline" size="xs" disabled={Boolean(action.disabled || action.disabledReason)} onClick={action.onSelect}>
            {action.icon}
            {action.label}
          </Button>
        </Hint>
      ))}
      {rest.length > 0 && <ActionMenu label={label} actions={rest} />}
    </div>
  );
}
