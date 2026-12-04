import React from "react";
import { assetKeys, jobKeys, stockKeys } from "@/api/queryKeys";
import type { WriteBlock } from "@/components/layout/useWriteBlocked";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AudioWaveform, ChevronLeft, ChevronRight, CircleDot, Download, FileAudio, FileImage, FileVideo, Globe2, ImagePlus, ListPlus, Loader2, Pencil, Plus, Scissors, Sparkles, Tag, Trash2 } from "lucide-react";
import { toast } from "sonner";

import {
  assetThumbnailUrl,
  beautifyAsset,
  deleteAsset,
  importStockMedia,
  listStockProviders,
  renameAsset,
  searchStockMedia,
  setAssetTags,
  type AssetCard,
  type StockItem,
  type StockKind,
  type StockOrientation,
  type StockProvider,
} from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { useI18n } from "@/app/preferences";
import { ContextMenu, ContextMenuContent, ContextMenuItem, ContextMenuSeparator, ContextMenuTrigger } from "@/components/ui/context-menu";
import { IconButton } from "@/components/ui/icon-button";
import { MenuItemBody } from "@/components/ui/menu";
import { Truncate } from "@/components/ui/truncate";
import { ConfirmDialog, NoticeDialog, RenameDialog } from "@/components/app/modals";
import { TagsDialog } from "@/components/app/TagsDialog";
import { ActiveTagChips, TagFilter } from "@/components/app/TagFilter";
import { TagChips } from "@/features/media/TagChips";
import { TAG_MATCHES, tagsOf, sortedTagCounts, type TagMatch } from "@/lib/tags";
import { useImagePreview } from "@/components/app/image-preview";
import { assetGallery, assetPreviewItem } from "@/components/app/asset-preview";
import { SearchInput } from "@/components/ui/search-input";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { gotoSettings } from "@/lib/deepLink";
import { formatTimecode } from "@/lib/time";
import { cn } from "@/lib/utils";
import { saveAssetToDisk } from "@/lib/download";
import { usePersistentSet, usePersistentTab } from "@/lib/usePersistentTab";
import { useAssetFacets, useAssetPages } from "@/lib/assetQueries";
import { useDebouncedValue } from "@/lib/useDebouncedValue";
import { useReachEnd } from "@/lib/useReachEnd";
import { useDraggable } from "@dnd-kit/core";
import { assetKindKey, kindHasSound, kindIsVisual, MEDIA_KINDS } from "@/lib/assetKinds";
import { useAssetAudioActions } from "@/features/media/useAssetAudioActions";

const KIND_FILTERS = ["all", "video", "audio", "image"] as const;
type KindFilter = (typeof KIND_FILTERS)[number];

const STOCK_KINDS: readonly StockKind[] = ["image", "video", "audio"];
const STOCK_ORIENTATIONS: readonly StockOrientation[] = ["", "landscape", "portrait", "square"];
const STOCK_PROVIDERS = ["openverse", "pexels", "pixabay"] as const;
type PoolSource = "assets" | "stock";

type MediaPoolProps = {
  workspaceId: string;
  /** 这个项目里的素材,连同工作区级的(素材库里导入的那些)。 */
  projectId: string;
  uploading: boolean;
  /** 只读成员:导入、录制和改素材的条目收成灰的,说明为什么(见 useWriteBlocked)。 */
  writeBlocked?: WriteBlock | null;
  onImportFiles: (files: File[]) => void;
  onRecord: () => void;
  onAddToTimeline: (asset: AssetCard) => void;
};

/**
 * 素材面板的两页:**我的素材**与**网络素材**(ADR 0117 §4)。
 *
 * 网络素材是另一个数据源,不是筛选条件 —— 所以是页签,不是塞进类型筛选里的第四种。
 * 两页各自的搜索 / 筛选状态分开记;切回「我的素材」时不带着上一轮网络搜索的词。
 */
export function MediaPool(props: MediaPoolProps) {
  const t = useI18n();
  const [source, setSource] = usePersistentTab<PoolSource>("editor-pool-source", "assets", ["assets", "stock"]);
  return (
    <section aria-label={t("media")} className="editor-pane grid min-h-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] overflow-hidden bg-workspace-panel">
      <div className="border-b border-divider px-2 py-2">
        <Segmented<PoolSource>
          value={source}
          onValueChange={setSource}
          size="sm"
          fill
          aria-label={t("mediaPoolSourceGroup")}
          options={[
            { value: "assets", label: t("mediaPoolMyAssets") },
            { value: "stock", label: t("mediaPoolStock") },
          ]}
        />
      </div>
      {source === "assets" ? (
        <AssetPool {...props} />
      ) : (
        <StockPool workspaceId={props.workspaceId} projectId={props.projectId} writeBlocked={props.writeBlocked ?? null} />
      )}
    </section>
  );
}

function AssetPool({
  workspaceId,
  projectId,
  uploading,
  writeBlocked = null,
  onImportFiles,
  onRecord,
  onAddToTimeline,
}: MediaPoolProps) {
  const t = useI18n();
  const qc = useQueryClient();
  const [renaming, setRenaming] = React.useState<AssetCard | null>(null);
  const [editingTags, setEditingTags] = React.useState<AssetCard | null>(null);
  const [deleting, setDeleting] = React.useState<AssetCard | null>(null);
  //: 删不掉时的原因(还在发布的素材删不了、没有权限……),单独一个框说,不留在「确认删除?」里。
  const [deleteRefused, setDeleteRefused] = React.useState<string | null>(null);
  // 人声分离 / 降噪处理的是整份素材、产出进素材库 —— 和素材库那边是同一个实现。
  const audioActions = useAssetAudioActions();
  // 类型、标签筛选和素材库一个规矩:记住,切走再回来还在。键和素材库分开 —— 这里看的是
  // 当前工程的素材,那边是整个工作区的,两处各筛各的。
  const [kindFilter, setKindFilter] = usePersistentTab<KindFilter>("editor-pool-kind", "all", KIND_FILTERS);
  const [search, setSearch] = React.useState("");
  const settledSearch = useDebouncedValue(search.trim());
  //: 标签候选和总数:这个项目范围里的(见后端 domain/assets/listing.facets),不跟着搜索走。
  const facets = useAssetFacets(workspaceId, { projectId });
  const tagCount = React.useMemo(() => sortedTagCounts(facets.data?.tags ?? {}), [facets.data]);
  const allTags = React.useMemo(() => [...tagCount.keys()], [tagCount]);
  // 存着一个已经没有素材带着的标签时当作没勾(usePersistentSet 自己验),面板不会空得莫名其妙。
  const [tagFilter, setTagFilter] = usePersistentSet("editor-pool-tags", facets.data === undefined ? undefined : allTags);
  const [tagMatch, setTagMatch] = usePersistentTab<TagMatch>("editor-pool-tag-match", "all", TAG_MATCHES);
  //: 种类、搜索、标签交给服务端,一页页往下取。只列能放上时间线的(MEDIA_KINDS):文档(ADR 0031)
  //: 没有画面和声音,在素材库里看、给智能体读。
  const pool = useAssetPages({
    workspace_id: workspaceId,
    project_id: projectId,
    kind: kindFilter === "all" ? [...MEDIA_KINDS] : [kindFilter],
    q: settledSearch || undefined,
    tag: tagFilter.length > 0 ? tagFilter : undefined,
    tag_match: tagMatch,
  });
  const visibleAssets = pool.items;
  //: 点缩略图看大图,左右翻的是**眼下这份清单**(同样的类型、标签、搜索筛过的那些)里的图和视频。
  const { openImagePreview } = useImagePreview();
  const gallery = React.useMemo(() => assetGallery(visibleAssets), [visibleAssets]);
  const preview = (asset: AssetCard) => {
    const item = assetPreviewItem(asset);
    if (item) openImagePreview({ ...item, gallery });
  };
  const end = useReachEnd<HTMLDivElement>(
    pool.hasNextPage ? () => void (pool.isFetchingNextPage || pool.fetchNextPage()) : undefined,
    visibleAssets.length,
  );
  //: 能放上时间线的一共几份(不含文档)。
  const mediaTotal = facets.data ? MEDIA_KINDS.reduce((sum, kind) => sum + (facets.data.kinds[kind] ?? 0), 0) : undefined;
  // 头上那个数要说清楚是什么:没筛就是「N 个素材」,筛了就是「剩几个 / 一共几个」。
  const filtering = kindFilter !== "all" || tagFilter.length > 0 || search.trim() !== "";
  const shown = pool.total ?? visibleAssets.length;
  const countLabel = filtering
    ? t("mediaPoolCountFiltered").replace("{shown}", String(shown)).replace("{total}", String(mediaTotal ?? "—"))
    : t("mediaPoolCount").replace("{count}", String(mediaTotal ?? shown));
  const kindLabel: Record<KindFilter, string> = {
    all: t("kindAll"),
    video: t("kindVideo"),
    audio: t("kindAudio"),
    image: t("kindImage"),
  };
  // 两个对话框都在 onSettled 里关,不在 onSuccess 里:失败时对话框停在那儿、确认键又能点,
  // 于是连点就是连发请求(素材库那边踩过同一下)。失败原因由全局兜底报出来。
  const beautify = useMutation({
    mutationFn: (assetId: string) => beautifyAsset(assetId, { strength: "medium" }),
    onSuccess: () => toast.success(t("beautifyQueued")),
    onError: (error) => toast.error(errorText(error)),
  });

  const rename = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => renameAsset(id, name),
    onSuccess: () => void qc.invalidateQueries({ queryKey: assetKeys.everywhere() }),
    onSettled: () => setRenaming(null),
  });
  const saveTags = useMutation({
    mutationFn: ({ id, tags }: { id: string; tags: string[] }) => setAssetTags(id, tags),
    onSuccess: () => void qc.invalidateQueries({ queryKey: assetKeys.everywhere() }),
    onSettled: () => setEditingTags(null),
  });
  const remove = useMutation({
    mutationFn: (id: string) => deleteAsset(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: assetKeys.everywhere() }),
    //: 成没成都先关掉确认框:没成的话再点「确认」只是又被拒一次。
    onSettled: () => setDeleting(null),
    onError: (error) => setDeleteRefused(String((error as Error).message)),
  });
  return (
    // 三行:头 / 筛选条 / 列表(列表占满余高并自滚)。头和筛选条左右都是 px-3;列表的左右留白
    // 见 .editor-pool-list(滚动条的位置两边各留一份,左右才对称)。
    <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_auto_minmax(0,1fr)] overflow-hidden bg-workspace-panel">
      <div className="editor-pane-header flex items-center justify-between gap-2 px-3">
        <Truncate className="text-ui-xs tabular-nums text-muted-foreground" data-pool-count>{countLabel}</Truncate>
        <div className="ml-auto flex shrink-0 gap-1">
          {/* Keep import and recording reachable in every panel width. */}
          {writeBlocked ? (
            <IconButton variant="ghost" size="icon-sm" className="text-muted-foreground" disabled disabledReason={writeBlocked?.reason} label={t("import")}>
              <ImagePlus size={14} />
            </IconButton>
          ) : <IconButton asChild variant="ghost" size="icon-sm" className="text-muted-foreground hover:text-foreground" disabled={uploading} label={t("import")}>
            <label>
              <input
                type="file"
                // 字幕文件(.srt / .vtt)也从这里进:剪辑台认出来后导入成一条字幕轨,不当素材上传。
                accept="video/*,audio/*,image/*,.srt,.vtt"
                multiple
                className="hidden"
                onChange={(event) => {
                  const files = [...(event.currentTarget.files ?? [])];
                  if (files.length > 0) onImportFiles(files);
                  event.currentTarget.value = "";
                }}
              />
              <ImagePlus size={14} />
            </label>
          </IconButton>}
          <IconButton
            variant="ghost"
            size="icon-sm"
            className="text-muted-foreground hover:text-foreground"
            disabled={Boolean(writeBlocked)}
            disabledReason={writeBlocked?.reason}
            onClick={onRecord}
            label={t("record")}
          >
            <CircleDot size={14} />
          </IconButton>
        </div>
      </div>
      <div className="grid gap-2 px-3 pb-3">
        <div className="flex items-center gap-2">
          <SearchInput className="min-w-0 flex-1" size="sm" value={search} placeholder={t("searchAssets")} onChange={(event) => setSearch(event.target.value)} aria-label={t("searchAssets")} />
          {allTags.length > 0 && <TagFilter compact counts={tagCount} value={tagFilter} onChange={setTagFilter} match={tagMatch} onMatchChange={setTagMatch} />}
        </div>
        <ActiveTagChips value={tagFilter} onChange={setTagFilter} match={tagMatch} />
        {/* 四等分,字放不下就省略 —— 面板最窄 180px 时一格只有三十来像素,不能让字顶出格子。 */}
        <div className="grid grid-cols-4 gap-1" role="group" aria-label={t("mediaKindGroup")}>
          {KIND_FILTERS.map((kind) => (
            <button key={kind} type="button" aria-pressed={kindFilter === kind} className={cn("flex h-8 min-w-0 cursor-pointer items-center justify-center rounded-md px-1 text-ui-xs text-muted-foreground hover:bg-secondary hover:text-foreground", kindFilter === kind && "bg-accent font-medium text-accent-foreground hover:bg-accent hover:text-accent-foreground")} onClick={() => setKindFilter(kind)}>
              <Truncate>{kindLabel[kind]}</Truncate>
            </button>
          ))}
        </div>
      </div>
      <div className="editor-pool-list grid content-start gap-1 overflow-y-auto px-1 pb-2 [&:has(>.empty-inline:only-child)]:content-stretch [&:has(>.empty-inline:only-child)]:h-full">
        {visibleAssets.map((asset) => (
          <ContextMenu key={asset.id}>
            <ContextMenuTrigger asChild>
              <div>
                <PoolItem asset={asset} onAdd={() => onAddToTimeline(asset)} onPreview={() => preview(asset)} />
              </div>
            </ContextMenuTrigger>
            <ContextMenuContent>
              <ContextMenuItem onSelect={() => onAddToTimeline(asset)}>
                <MenuItemBody icon={<ListPlus />} label={t("addToTimeline")} />
              </ContextMenuItem>
              <ContextMenuItem onSelect={() => saveAssetToDisk(asset)}>
                <MenuItemBody icon={<Download />} label={t("assetSaveLocal")} />
              </ContextMenuItem>
              <ContextMenuItem disabled={Boolean(writeBlocked)} onSelect={() => setRenaming(asset)}>
                <MenuItemBody icon={<Pencil />} label={t("rename")} description={writeBlocked?.brief} />
              </ContextMenuItem>
              <ContextMenuItem disabled={Boolean(writeBlocked)} onSelect={() => setEditingTags(asset)}>
                <MenuItemBody icon={<Tag />} label={t("editTags")} description={writeBlocked?.brief} />
              </ContextMenuItem>
              {asset.kind === "video" && (
                <ContextMenuItem disabled={beautify.isPending || Boolean(writeBlocked)} onSelect={() => beautify.mutate(asset.id)}>
                  <MenuItemBody icon={beautify.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />} label={t("beautifyAction")} description={writeBlocked?.brief} />
                </ContextMenuItem>
              )}
              {kindHasSound(asset.kind) && (
                <ContextMenuItem disabled={Boolean(writeBlocked)} onSelect={() => audioActions.denoise(asset.id)}>
                  <MenuItemBody icon={<AudioWaveform />} label={t("denoiseAction")} description={writeBlocked?.brief} />
                </ContextMenuItem>
              )}
              {kindHasSound(asset.kind) && (
                <ContextMenuItem disabled={audioActions.separate.isPending || Boolean(writeBlocked)} onSelect={() => audioActions.separate.mutate(asset.id)}>
                  <MenuItemBody icon={audioActions.separate.isPending ? <Loader2 className="animate-spin" /> : <Scissors />} label={t("separateAudio")} description={writeBlocked?.brief} />
                </ContextMenuItem>
              )}
              <ContextMenuSeparator />
              <ContextMenuItem className="text-destructive focus:text-destructive" disabled={Boolean(writeBlocked)} onSelect={() => setDeleting(asset)}>
                <MenuItemBody icon={<Trash2 />} label={t("delete")} description={writeBlocked?.brief} />
              </ContextMenuItem>
            </ContextMenuContent>
          </ContextMenu>
        ))}
        {pool.hasNextPage && <div ref={end} aria-hidden="true" className="h-px" />}
        {mediaTotal === 0 && <div className="empty-inline m-auto grid max-w-60 place-items-center px-3 py-5 text-center text-ui-sm leading-[1.6] text-muted-foreground">{t("mediaEmptyBody")}</div>}
        {Boolean(mediaTotal) && pool.isSuccess && visibleAssets.length === 0 && <div className="empty-inline m-auto grid max-w-60 place-items-center px-3 py-5 text-center text-ui-sm leading-[1.6] text-muted-foreground">{t("mediaNoMatchingAssets")}</div>}
      </div>

      {audioActions.denoiseDialog}
      <RenameDialog
        open={renaming !== null}
        title={t("renameAsset")}
        initialValue={renaming?.name ?? ""}
        onCancel={() => setRenaming(null)}
        pending={rename.isPending}
        onSubmit={(name) => renaming && rename.mutate({ id: renaming.id, name })}
      />
      <TagsDialog
        open={editingTags !== null}
        title={t("editTags")}
        initialTags={editingTags?.tags ?? []}
        onCancel={() => setEditingTags(null)}
        // 标签对话框没有 pending 态:请求还在路上时再点确认不重发。
        onSubmit={(tags) => editingTags && !saveTags.isPending && saveTags.mutate({ id: editingTags.id, tags })}
      />
      <ConfirmDialog
        open={deleting !== null}
        title={t("deleteConfirmTitle")}
        body={t("deleteAssetBody")}
        onCancel={() => setDeleting(null)}
        pending={remove.isPending}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      />
      <NoticeDialog
        open={deleteRefused !== null}
        title={t("deleteAssetRefusedTitle")}
        body={deleteRefused ?? ""}
        onClose={() => setDeleteRefused(null)}
      />
    </div>
  );
}

function StockPool({ workspaceId, projectId, writeBlocked }: { workspaceId: string; projectId: string; writeBlocked: WriteBlock | null }) {
  const t = useI18n();
  const qc = useQueryClient();
  const [kind, setKind] = usePersistentTab<StockKind>("editor-stock-kind", "image", STOCK_KINDS);
  const [orientation, setOrientation] = usePersistentTab<StockOrientation>("editor-stock-orientation", "", STOCK_ORIENTATIONS);
  const [provider, setProvider] = usePersistentTab<string>("editor-stock-provider", "openverse", STOCK_PROVIDERS);
  const [query, setQuery] = React.useState("");
  const [page, setPage] = React.useState(1);
  const settled = useDebouncedValue(query.trim());
  const providers = useQuery({ queryKey: stockKeys.providers(), queryFn: listStockProviders });
  const options = React.useMemo(
    () => (providers.data ?? []).filter((one) => one.kinds?.includes(kind)),
    [providers.data, kind],
  );
  const selected = options.find((one) => one.id === provider) ?? options.find((one) => one.configured) ?? options[0];
  const selectedId = selected?.id ?? "";
  React.useEffect(() => {
    if (selectedId && selectedId !== provider) setProvider(selectedId);
  }, [selectedId, provider, setProvider]);
  React.useEffect(() => {
    setPage(1);
  }, [settled, kind, orientation, selectedId]);
  const canSearch = Boolean(settled && selectedId && selected?.configured);
  const results = useQuery({
    queryKey: stockKeys.search({ workspaceId, query: settled, kind, orientation, provider: selectedId, page }),
    queryFn: () => searchStockMedia({ workspace_id: workspaceId, query: settled, kind, orientation, provider: selectedId, page }),
    enabled: canSearch,
    retry: false,
  });
  const importOne = useMutation({
    mutationFn: (item: StockItem) =>
      importStockMedia({
        workspace_id: workspaceId,
        project_id: projectId,
        provider: item.provider,
        item_id: item.id,
        kind: item.kind as StockKind,
      }),
    onSuccess: (_, item) => {
      toast.success(t("stockImportQueued").replace("{title}", item.title));
      void qc.invalidateQueries({ queryKey: assetKeys.all(workspaceId) });
      void qc.invalidateQueries({ queryKey: jobKeys.all() });
    },
    onError: (error) => toast.error(errorText(error)),
  });

  const kindLabel: Record<StockKind, string> = {
    image: t("kindImage"),
    video: t("kindVideo"),
    audio: t("kindAudio"),
  };
  const orientationLabel: Record<StockOrientation, string> = {
    "": t("stockOrientationAny"),
    landscape: t("stockOrientationLandscape"),
    portrait: t("stockOrientationPortrait"),
    square: t("stockOrientationSquare"),
  };
  const items = results.data?.items ?? [];

  return (
    <div className="grid min-h-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_auto_minmax(0,1fr)] overflow-hidden">
      <div className="grid gap-2 px-3 py-3">
        <SearchInput
          size="sm"
          value={query}
          placeholder={t("stockSearchPlaceholder")}
          onChange={(event) => setQuery(event.target.value)}
          aria-label={t("stockSearchPlaceholder")}
        />
        <Select value={selectedId} onValueChange={setProvider}>
          <SelectTrigger size="sm" className="w-full" aria-label={t("stockProvider")}>
            <SelectValue placeholder={t("stockProvider")} />
          </SelectTrigger>
          <SelectContent>
            {options.map((one: StockProvider) => (
              <SelectItem key={one.id} value={one.id}>
                {one.label}{one.configured ? "" : ` · ${t("stockKeyMissingShort")}`}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {selected && !selected.configured && (
          <div className="grid gap-1 rounded-md bg-secondary px-2.5 py-2 text-ui-xs leading-relaxed text-muted-foreground">
            <span>{t("stockProviderNeedsKey").replace("{provider}", selected.label)}</span>
            <Button variant="link" size="text-row" className="w-fit justify-start" onClick={() => gotoSettings("stock-media")}>
              {t("stockGoToSettings")}
            </Button>
          </div>
        )}
      </div>
      <div className="grid gap-2 px-3 pb-3">
        <Segmented<StockKind>
          value={kind}
          onValueChange={setKind}
          size="sm"
          fill
          aria-label={t("mediaKindGroup")}
          options={STOCK_KINDS.map((value) => ({ value, label: kindLabel[value] }))}
        />
        <Segmented<StockOrientation>
          value={orientation}
          onValueChange={setOrientation}
          size="sm"
          fill
          aria-label={t("stockOrientation")}
          options={STOCK_ORIENTATIONS.map((value) => ({ value, label: orientationLabel[value] }))}
        />
      </div>
      <div className="editor-pool-list overflow-y-auto px-3 pb-3">
        {!settled && (
          <div className="empty-inline m-auto grid max-w-60 place-items-center gap-2 px-3 py-8 text-center text-ui-sm leading-[1.6] text-muted-foreground">
            <Globe2 size={20} />
            <span>{t("stockSearchHint")}</span>
          </div>
        )}
        {results.isError && (
          <div className="grid gap-2 px-1 py-4 text-ui-sm text-muted-foreground">
            <span>{errorText(results.error)}</span>
            <Button size="sm" variant="outline" className="w-fit" onClick={() => void results.refetch()}>{t("retry")}</Button>
          </div>
        )}
        {settled && canSearch && results.isSuccess && items.length === 0 && (
          <div className="empty-inline m-auto grid max-w-60 place-items-center px-3 py-8 text-center text-ui-sm leading-[1.6] text-muted-foreground">{t("stockNoResults")}</div>
        )}
        {items.length > 0 && (
          <div className="grid grid-cols-[repeat(auto-fill,minmax(150px,1fr))] content-start gap-2">
            {items.map((item) => (
              <StockCard
                key={`${item.provider}-${item.id}`}
                item={item}
                pending={importOne.isPending && importOne.variables?.id === item.id}
                blocked={Boolean(writeBlocked)}
                onImport={() => importOne.mutate(item)}
              />
            ))}
          </div>
        )}
        {results.data && (page > 1 || results.data.has_more) && (
          <div className="flex items-center justify-between gap-2 px-1 pt-3">
            <Button size="sm" variant="ghost" disabled={page <= 1 || results.isFetching} onClick={() => setPage((value) => Math.max(1, value - 1))}>
              <ChevronLeft size={14} /> {t("stockPrevious")}
            </Button>
            <small className="text-ui-xs tabular-nums text-muted-foreground">{t("stockPage").replace("{page}", String(page))}</small>
            <Button size="sm" variant="ghost" disabled={!results.data.has_more || results.isFetching} onClick={() => setPage((value) => value + 1)}>
              {t("stockNext")} <ChevronRight size={14} />
            </Button>
          </div>
        )}
      </div>
      {writeBlocked && <div className="px-3 pb-2 text-ui-xs text-muted-foreground">{writeBlocked.reason}</div>}
    </div>
  );
}

function StockCard({ item, pending, blocked, onImport }: { item: StockItem; pending: boolean; blocked: boolean; onImport: () => void }) {
  const t = useI18n();
  const videoRef = React.useRef<HTMLVideoElement | null>(null);
  const { setNodeRef, listeners, attributes } = useDraggable({
    id: `stock-${item.provider}-${item.id}`,
    data: { stock: item },
    disabled: blocked,
  });
  return (
    <article className="group/stock grid min-w-0 overflow-hidden rounded-md border border-border bg-panel">
      <div
        ref={setNodeRef}
        {...listeners}
        {...attributes}
        className="relative aspect-video cursor-grab overflow-hidden bg-panel-inset active:cursor-grabbing"
        onMouseEnter={() => void videoRef.current?.play().catch(() => undefined)}
        onMouseLeave={() => {
          videoRef.current?.pause();
          if (videoRef.current) videoRef.current.currentTime = 0;
        }}
      >
        {item.kind === "video" && item.preview_url ? (
          <video ref={videoRef} src={item.preview_url} poster={item.thumbnail_url || undefined} muted loop playsInline preload="none" className="h-full w-full object-cover" />
        ) : item.thumbnail_url ? (
          <img src={item.thumbnail_url} alt="" loading="lazy" className="h-full w-full object-cover" />
        ) : (
          <div className="grid h-full place-items-center text-muted-foreground"><FileAudio size={18} /></div>
        )}
        <span className="absolute left-1.5 top-1.5 rounded bg-black/65 px-1.5 py-0.5 text-[10px] font-medium leading-none text-white">{item.provider}</span>
      </div>
      <div className="grid min-w-0 gap-1 p-2">
        <Truncate as="strong" className="text-ui-xs font-medium">{item.title}</Truncate>
        <Truncate as="small" className="text-ui-xs text-muted-foreground">
          {[item.creator, item.license].filter(Boolean).map((line, index) => (
            <React.Fragment key={line}>
              {index > 0 && " · "}
              {line === item.creator && item.creator_url ? (
                <a href={item.creator_url} target="_blank" rel="noreferrer noopener" className="hover:text-primary hover:underline">{line}</a>
              ) : line === item.license && item.license_url ? (
                <a href={item.license_url} target="_blank" rel="noreferrer noopener" className="hover:text-primary hover:underline">{line}</a>
              ) : line}
            </React.Fragment>
          ))}
          {!item.creator && !item.license && item.kind}
        </Truncate>
        {(item.width > 0 || item.height > 0 || item.duration > 0) && (
          <small className="text-ui-xs tabular-nums text-muted-foreground">
            {[item.width > 0 && item.height > 0 ? `${item.width}×${item.height}` : "", item.duration > 0 ? formatTimecode(item.duration) : ""].filter(Boolean).join(" · ")}
          </small>
        )}
        <div className="mt-1 flex items-center gap-1">
          <Button size="sm" variant="outline" className="flex-1" loading={pending} disabled={blocked} onClick={onImport}>
            {t("stockImport")}
          </Button>
          {item.page_url && (
            <IconButton asChild label={t("stockOpenSource")}>
              <a href={item.page_url} target="_blank" rel="noreferrer noopener">
                <Globe2 size={13} />
              </a>
            </IconButton>
          )}
        </div>
      </div>
    </article>
  );
}

function PoolItem({ asset, onAdd, onPreview }: { asset: AssetCard; onAdd: () => void; onPreview: () => void }) {
  const t = useI18n();
  // dnd-kit(指针驱动):原生 HTML5 拖拽在 Electron + Radix 包裹下不可靠,这里全面换掉。
  const { setNodeRef, listeners, attributes } = useDraggable({ id: `asset-${asset.id}`, data: { asset } });
  const [thumbFailed, setThumbFailed] = React.useState(false);
  //: 静帧不写时长:探出来的 duration 是一帧那么长(25fps 下 0.04s),此前照样写「00:00.0」,像一段坏掉的零长视频。
  //: 图片至少两帧(动图)才写时长,视频、音频有长度就写;不写的写种类。
  const duration = asset.media_info.duration;
  const frames = typeof duration === "number" ? duration * (asset.media_info.fps || 25) : 0;
  const timed = typeof duration === "number" && duration > 0 && (asset.kind !== "image" || frames >= 2);
  const hasThumb = asset.media_info.has_thumbnail && !thumbFailed;
  return (
    <div
      ref={setNodeRef}
      {...listeners}
      {...attributes}
      data-pool-item={asset.id}
      className="group/pool relative grid cursor-grab select-none grid-cols-[80px_minmax(0,1fr)] items-center gap-3 rounded-lg px-2 py-2 transition-colors duration-160 hover:bg-control active:cursor-grabbing"
      onDoubleClick={onAdd}
    >
      {/* 缩略图必须 absolute 铺满(而不是 h-full/w-full):容器是 grid + place-items-center,
          行高按内容 auto 算且不拉伸,百分比高度因此没有参照、退化成图片固有高度 —— 竖图会
          撑成 64×96 溢出 36px 的框,被 overflow-hidden 从下方切掉,只剩顶部(实测如此)。
          absolute inset-0 让图精确等于框,object-cover 才真的从中心裁切。 */}
      {/* 图和视频的缩略图是一颗「看大图」按钮(键盘走得到、读屏念得出);这一行别处的点击、拖动、双击照旧。
          拖动不受它影响:起拖要挪够 6px,原地点一下才是点。 */}
      {kindIsVisual(asset.kind) ? (
        <IconButton
          unstyled
          label={t("viewFullSizeOf").replace("{name}", asset.name)}
          data-pool-preview={asset.id}
          className={cn(POOL_THUMB, "cursor-zoom-in p-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring")}
          onClick={(event) => {
            event.stopPropagation();
            onPreview();
          }}
        >
          {hasThumb ? <img src={assetThumbnailUrl(asset.id)} alt="" loading="lazy" onError={() => setThumbFailed(true)} /> : kindIcon(asset.kind)}
        </IconButton>
      ) : (
        <div className={POOL_THUMB}>
          {hasThumb ? <img src={assetThumbnailUrl(asset.id)} alt="" loading="lazy" onError={() => setThumbFailed(true)} /> : kindIcon(asset.kind)}
        </div>
      )}
      <div className="min-w-0 [&_small]:text-ui-xs [&_small]:text-muted-foreground">
        <Truncate as="strong" className="text-ui-sm font-medium">{asset.name}</Truncate>
        {/* 标签和时长同一行,有没有标签行高都一样;挤不下的标签收成「+N」,面板拖到最窄时
            标签先被截掉,不把行撑出面板。 */}
        <span className="flex min-w-0 items-center gap-1.5">
          <small className="timecode shrink-0">{timed ? formatTimecode(duration) : t(assetKindKey(asset.kind))}</small>
          <TagChips tags={tagsOf(asset)} tone="surface" className="overflow-hidden" />
        </span>
      </div>
      <IconButton
        unstyled
        className="absolute right-2 top-1/2 grid h-8 w-8 -translate-y-1/2 cursor-pointer place-items-center rounded-md bg-popover text-muted-foreground opacity-0 transition-[opacity,color,background-color] duration-160 hover:text-primary group-hover/pool:opacity-100 group-focus-within/pool:opacity-100"
        label={t("addToTimeline")}
        onClick={(event) => {
          event.stopPropagation();
          onAdd();
        }}
      >
        <Plus size={13} />
      </IconButton>
    </div>
  );
}

/** 缩略图那一格。见 PoolItem 里那段:absolute 铺满才裁得对。 */
const POOL_THUMB =
  "relative grid aspect-video place-items-center overflow-hidden rounded-sm border-0 bg-panel-inset text-muted-foreground [&_img]:absolute [&_img]:inset-0 [&_img]:h-full [&_img]:w-full [&_img]:object-cover";

function kindIcon(kind: string) {
  if (kind === "audio") return <FileAudio size={16} />;
  if (kind === "image") return <FileImage size={16} />;
  return <FileVideo size={16} />;
}
