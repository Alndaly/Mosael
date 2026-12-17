import React from "react";
import { Maximize2, Minimize2, Pause, Play, Repeat, SkipBack, SkipForward, StepBack, StepForward, Volume2, VolumeX } from "lucide-react";

import { type Asset, type Clip, type Sequence } from "@/api/client";
import { assetPreviewUrl, assetThumbnailUrl } from "@/api/domains/assets";
import { useI18n } from "@/app/preferences";
import { IconButton } from "@/components/ui/icon-button";
import { Slider } from "@/components/ui/slider";
import { Hint } from "@/components/ui/tooltip";
import { clipEnd, formatFrameTimecode, frameAt, frameTime, sequenceDuration, snapToFrame } from "@/domain/timeline/geometry";
import { computeFilters, type ClipEffects } from "@/features/editor/monitorFilters";
import { useLookCatalog } from "@/features/editor/looks";
import { FilmGrain } from "@/features/editor/FilmGrain";
import { CanvasCompositor, type CompositorLayer } from "@/features/editor/playback/CanvasCompositor";
import { sceneLayersAt } from "@/features/editor/playback/sceneModel";
import { WebAudioMixer } from "@/features/editor/playback/WebAudioMixer";
import { audioProxyPending, buildAudioSources } from "@/features/editor/playback/audioMix";
import { compositorSupported } from "@/features/editor/playback/compositorFlag";
import { PreviewUnavailable } from "@/features/editor/playback/PreviewUnavailable";
import { blockingPreviewState, resolvesOnItsOwn } from "@/features/editor/playback/previewReadiness";
import { stackedSubtitleText, subtitleFrames, textLayers } from "@/features/editor/playback/textLayers";
import { readSubtitleStyle, subtitleLayout, subtitleLook, subtitlePlacementCss, subtitleSafeInsets } from "@/features/editor/subtitleStyle";
import { animateTransform, readAnimation, revealedCount } from "@/features/editor/textAnimation";
import { useTextCatalog } from "@/features/editor/textCatalog";
import { TextLook } from "@/features/editor/TextLook";
import { emphasisVisibleText, readTextStyle, textLookCss, textPlacementCss } from "@/features/editor/textStyle";
import { applyTransformCommit, clipProgress, hasActiveKeyframes, sampleTransform } from "@/features/editor/keyframes";
import { TransformOverlay, readTransform, type Transform } from "@/features/editor/TransformOverlay";
import { useEditorStore } from "@/features/editor/editorStore";
import { cn } from "@/lib/utils";
import { isImeKeystroke } from "@/lib/shortcuts";

/**
 * 监视器。画面**只有一条路**:WebCodecs 解代理 → CanvasCompositor 合成到一张 canvas。
 *
 * 曾经还有一条 `<video>`/`<img>` 元素路作兜底,已删除——两条路的取景、层级、调色都对不齐,
 * 于是"预览长什么样"取决于当时走了哪条,同一个问题要按两套语义各查一遍。画不出来时改为
 * **明说**(PreviewUnavailable:转码中 / 失败 / 本机解不动 / 环境不支持),而不是悄悄退化成
 * 另一套画法。播放头由 WebAudioMixer 的 AudioContext 驱动(唯一主时钟)。
 */
/**
 * 提前多久给下一段预热解码(按 Range 取它的第一个 GOP、解出第一帧)。素材已经在用时只差一个 GOP,
 * 一秒绰绰有余;冷素材还得先读开头的样本表,而样本表随代理时长线性变大(一小时约 1MB),所以按素材
 * 时长加时 —— 一小时的素材提前三秒。
 */
const PREWARM_BASE_SEC = 1;
const PREWARM_EXTRA_SEC_PER_HOUR = 2;
function prewarmHorizon(asset: Asset | undefined): number {
  const duration = Number((asset?.media_info as { duration?: number } | undefined)?.duration) || 0;
  return PREWARM_BASE_SEC + Math.min(PREWARM_EXTRA_SEC_PER_HOUR, (duration / 3600) * PREWARM_EXTRA_SEC_PER_HOUR);
}
export function Monitor({
  sequence,
  subtitleStyleOverride,
  assets,
  onSetTransform,
  onSetSubtitleStyle,
  onSetText,
  onRefreshAssets,
}: {
  sequence: Sequence;
  /** In-progress style from the subtitle panel, so dragging a slider previews live. */
  subtitleStyleOverride?: Record<string, unknown> | null;
  /** 在画面上把字幕拖到新位置后提交(ADR 0117 §3):整份字幕样式,只改了 x / y。 */
  onSetSubtitleStyle?: (style: Record<string, unknown>) => void;
  assets: Asset[];
  /** 提交画布上拖出来的变换。回一个 Promise 的话,失败时监视器丢掉草稿、画面回到已保存的样子。 */
  onSetTransform?: (clipId: string, transform: Transform) => unknown;
  /** 双击花字在画布上就地编辑文字后提交。 */
  onSetText?: (clipId: string, text: string) => void;
  /** 重新拉取素材。代理转码中时按秒轮询,重试代理后也立刻调一次——服务端实体归 React Query
      持有(见 ARCHITECTURE 的前端约定),所以 Monitor 只发信号,不自己取数。 */
  onRefreshAssets?: () => void;
}) {
  const t = useI18n();
  const selectedClipIds = useEditorStore((state) => state.selectedClipIds);
  const playing = useEditorStore((state) => state.playing);
  const [paintedPicture, setPaintedPicture] = React.useState("");
  const loop = useEditorStore((state) => state.loop);
  const playbackRate = useEditorStore((state) => state.playbackRate);
  const volume = useEditorStore((state) => state.volume);
  const masterMuted = useEditorStore((state) => state.muted);
  const { setPlayhead, togglePlaying, toggleLoop, cyclePlaybackRate, setVolume, toggleMuted } =
    useEditorStore.getState();
  const stageRef = React.useRef<HTMLDivElement | null>(null);
  const monitorShellRef = React.useRef<HTMLDivElement | null>(null);
  const [isFullscreen, setIsFullscreen] = React.useState(false);

  React.useEffect(() => {
    const sync = () => setIsFullscreen(document.fullscreenElement === monitorShellRef.current);
    document.addEventListener("fullscreenchange", sync);
    sync();
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);
  const scrubRef = React.useRef<HTMLDivElement | null>(null);

  const videoTracks = React.useMemo(
    () =>
      (sequence.tracks ?? [])
        .filter((item) => item.kind === "video")
        .sort((a, b) => a.position - b.position),
    [sequence],
  );
  // 视频轨上的全部片段:场景键要扫的就是它们(画面层由 sceneLayersAt 在其中挑)。
  const videoTrackClips = React.useMemo(() => videoTracks.flatMap((track) => track.clips ?? []), [videoTracks]);
  
  // 字幕与花字画哪些由 textLayers 决定(导出侧同一条规则,contracts/text-layer-cases.json):
  // 隐藏的字幕轨不画;静音只管声音,静音视频轨上的花字照旧。花字作为最上层 DOM 叠加渲染(与
  // compositor/element 视频路径解耦,和字幕同理),用 transform 定位、随关键帧动画,匹配后端 ASS 烧录。
  const { subtitles: subtitleClips, titles: textOverlayClips, subtitleLanes } = React.useMemo(
    () => textLayers(sequence.tracks ?? []),
    [sequence],
  );
  const totalDuration = React.useMemo(
    () => sequenceDuration((sequence.tracks ?? []).flatMap((track) => track.clips ?? [])),
    [sequence],
  );

  // **监视器不订阅播放头本身。** 播放时它一秒变二十几次,而监视器的 DOM(片段层、字幕、花字、脱机提示、
  // 预热)只在「播放头下是哪几段」变化时才需要变 —— 那是几秒一次。此前整个监视器每一帧重渲。
  // 这里的选择器把播放头折成一个低频的场景键(在场片段 id + 即将到来的预热片段 id),字符串 === 可比,
  // 不变就不重渲。逐帧要动的只有进度条和时间码(各自是独立的小订阅者),画面本身由合成器的 rAF 画。
  const assetById = React.useMemo(() => new Map(assets.map((asset) => [asset.id, asset])), [assets]);
  const sceneIndex = React.useMemo<SceneIndex>(() => {
    const present: Clip[] = [];
    const seen = new Set<string>();
    for (const clip of [...videoTrackClips, ...subtitleClips, ...textOverlayClips]) {
      if (!seen.has(clip.id)) {
        seen.add(clip.id);
        present.push(clip);
      }
    }
    // 脱机片段可能在任何轨上(音频轨也算),一并收进来。
    for (const track of sequence.tracks ?? []) {
      for (const clip of track.clips ?? []) {
        if (clip.offline_asset && !seen.has(clip.id)) {
          seen.add(clip.id);
          present.push(clip);
        }
      }
    }
    const upcoming = videoTracks.flatMap((track) =>
      (track.clips ?? [])
        .filter((clip) => clip.asset_id && assetById.get(clip.asset_id)?.kind === "video")
        .map((clip) => ({ clip, horizon: prewarmHorizon(assetById.get(clip.asset_id!)) })),
    );
    return { present, upcoming };
  }, [videoTrackClips, subtitleClips, textOverlayClips, sequence, videoTracks, assetById]);
  const sceneKey = useEditorStore((state) => monitorSceneKey(sceneIndex, state.playhead));
  const [presentKey, prewarmKey] = sceneKey.split("|");
  const presentIds = React.useMemo(() => new Set(presentKey ? presentKey.split(",") : []), [presentKey]);

  const activeTextClips = React.useMemo(
    () => textOverlayClips.filter((clip) => presentIds.has(clip.id)),
    [textOverlayClips, presentIds],
  );
  // 文字动效(ADR 0117 §2):烘焙进这条花字的关键帧轨,和导出(render_plan)同一套算法、同一份目录。
  const textAnimations = useTextCatalog()?.animations;
  const animatedTexts = React.useMemo(
    () =>
      activeTextClips.map((clip) => {
        const duration = (clip.src_out - clip.src_in) / (clip.speed || 1);
        const plan = readAnimation((clip.effects as { text_animation?: unknown } | undefined)?.text_animation, duration, textAnimations);
        return { clip, plan, duration, transform: animateTransform(readTransform(clip.transform), plan, duration) };
      }),
    [activeTextClips, textAnimations],
  );
  // 此刻画面上有哪些层、哪一层是底图:**只问 sceneLayersAt**(与导出侧 scene.py 跑同一份契约语料)。
  // 监视器此前自己判一遍 —— 把字面上最底下那条视频轨当底图,于是最底下是一条只有花字的轨时,
  // 真正的画面被降成叠加层;底图轨此刻空着时,画中画又被合成器当成底图去吃填充方式。
  // 只在场景键里的「在场片段」变了时重算:哪几段在场一定,层序与底图就一定;此刻的播放头只用来
  // 让 sceneLayersAt 挑出这几段,读的是和场景键同一次 store 状态。
  const sceneLayers = React.useMemo(
    () => sceneLayersAt(sequence.tracks ?? [], assetById, useEditorStore.getState().playhead),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [presentKey, sequence.tracks, assetById],
  );
  const activeClip = sceneLayers.find((layer) => layer.isBase)?.clip ?? null;
  // 首帧占位:代理 decode 到第一帧之前,先铺底层素材的缩略图,不再让监视器先黑一段。
  // 真帧画出来后由 CanvasCompositor.onFramePainted 按底图素材去重收掉;播放中不显示占位。
  const baseAsset = (sceneLayers.find((layer) => layer.isBase) ?? sceneLayers[0])?.asset ?? null;
  const pictureKey = baseAsset?.id ?? "";
  const posterSrc = React.useMemo(() => {
    if (playing || !baseAsset || paintedPicture === pictureKey) return "";
    if (baseAsset.kind === "image") return assetPreviewUrl(baseAsset.id);
    const hasThumbnail = Boolean((baseAsset.media_info as { has_thumbnail?: boolean } | undefined)?.has_thumbnail);
    return hasThumbnail ? assetThumbnailUrl(baseAsset.id) : "";
  }, [playing, baseAsset, paintedPicture, pictureKey]);
  //: 播放头下有脱机片段(素材被删了)。合成器拿不到源,画出来的是一片黑 —— 而"一片黑"
  //: 和"这里本来就没内容"长得一模一样。达芬奇在这里画一块写着 MEDIA OFFLINE 的红屏,
  //: 就是为了让它不可能被当成正常画面。
  const offlineClip = React.useMemo(
    () => sceneIndex.present.find((clip) => clip.offline_asset && presentIds.has(clip.id)) ?? null,
    [sceneIndex, presentIds],
  );
  
  // 改画幅:画框宽高比 + 填充模式(cover 裁剪 / contain 留黑边 / blur 模糊背景)。
  const fillMode = ((sequence.reframe as { fill_mode?: string } | undefined)?.fill_mode ?? "cover") as
    | "cover"
    | "contain"
    | "blur";
  const frameStyle = React.useMemo<React.CSSProperties>(
    () => ({
      aspectRatio: `${sequence.width} / ${sequence.height}`,
      ["--frame-ar" as string]: sequence.width / Math.max(1, sequence.height),
    }),
    [sequence.width, sequence.height],
  );
  const fitStyle: React.CSSProperties = { objectFit: fillMode === "cover" ? "cover" : "contain" };
  // On-canvas direct manipulation: while dragging a handle, `draft` overrides the selected clip's
  // saved transform so the media tracks the box live; committed on release via onSetTransform.
  // (selectedActive + clipTransformStyle are derived below, after the overlay elements.)
  const [draft, setDraft] = React.useState<Transform | null>(null);
  // 双击花字进入就地编辑;编辑态用独立 key 重挂 + ref 初始化内容,避免每帧重渲染覆盖用户输入。
  const [editingTextId, setEditingTextId] = React.useState<string | null>(null);
  const cancelEditRef = React.useRef(false); // Esc 取消编辑时跳过 onBlur 的提交
  // Time of the last transform-drag movement — the click that *ends* a drag would otherwise
  // bubble to the frame's click-to-play; ignore clicks within a short window after a drag.
  const tfInteractRef = React.useRef(0);
  // Keep the draft until the fresh sequence lands (same anti-flicker pattern as timeline drags),
  // otherwise clearing the draft on release snaps the box back to the stale saved transform.
  const tfSettleRef = React.useRef(false);
  //: 此刻那一框字幕:各字幕轨上在场的字**合成一框**,一道一行,时间线上靠上的轨在上(textLayers.stackedSubtitleText)。
  //: 双语分两条轨时两行都在字幕样式指定的位置,和同一条轨里写两行是同一个元素、同一个画面 —— 导出把同一框字
  //: 渲成一张 PNG(或一条 libass Dialogue),按同一份 subtitleCss 定位。
  //: 「此刻在场」用场景键(presentKey),不订阅播放头本身(见上面 sceneKey 那段)。
  const activeSubtitleText = React.useMemo(
    () => stackedSubtitleText(subtitleClips.filter((clip) => presentIds.has(clip.id)), subtitleLanes),
    [subtitleClips, subtitleLanes, presentIds],
  );
  const subtitleStyle = readSubtitleStyle((subtitleStyleOverride ?? sequence.subtitle_style) as Record<string, unknown>);
  //: 字幕的入场 / 出场按「这一框」的时间窗动(和导出同一套切法,textLayers.subtitleFrames)。
  const subtitleAnimated = Boolean(subtitleStyle.animation.in || subtitleStyle.animation.out) && Boolean(activeSubtitleText);
  const subtitleFrameList = React.useMemo(
    () => (subtitleAnimated ? subtitleFrames(subtitleClips, subtitleLanes) : []),
    [subtitleAnimated, subtitleClips, subtitleLanes],
  );
  //: 在画面上拖字幕:松手前的位置(松手后等新的序列到了再清,不闪回旧位置)。
  const [subtitleDrag, setSubtitleDrag] = React.useState<{ x: number; y: number } | null>(null);
  const subtitleDragStart = React.useRef<{
    pointerX: number;
    pointerY: number;
    x: number;
    y: number;
    moved: boolean;
    /** 开始拖时字幕框与画幅的实际矩形(安全区按它们算,不按百分比估)。 */
    box: { left: number; top: number; right: number; bottom: number } | null;
    stage: { left: number; top: number; width: number; height: number } | null;
  } | null>(null);
  React.useEffect(() => setSubtitleDrag(null), [sequence.subtitle_style]);
  //: 画面上面的两层(暗角、胶片颗粒)按当前片段算 —— 调色和曲线本身在合成器里逐片段施加(CanvasCompositor)。
  const lookCatalog = useLookCatalog();
  const { vignette, grain } = React.useMemo(
    () => computeFilters((activeClip?.effects ?? {}) as ClipEffects, lookCatalog),
    [activeClip?.effects, lookCatalog],
  );
  
  // 画面引擎:WebCodecs 解代理 → 一张 canvas 合成全部活跃视频/图片片段。没有第二条路。
  const webCodecsOk = compositorSupported();
  // The selected on-screen element (base or any active overlay) gets the transform handles.
  const selectedActive = React.useMemo(
    () => sceneLayers.find((layer) => selectedClipIds.includes(layer.clip.id))?.clip ?? null,
    [sceneLayers, selectedClipIds],
  );
  React.useEffect(() => setDraft(null), [selectedActive?.id]);
  // 关键帧动画的花字、挂在动画片段上的变换手柄要逐帧跟播放头 —— 只有在场的片段里**真有**动画时才订阅,
  // 否则这个选择器恒为 0,不触发重渲。
  const animated =
    subtitleAnimated ||
    animatedTexts.some(({ transform, plan }) => hasActiveKeyframes(transform) || plan.entry?.reveal) ||
    (selectedActive !== null && hasActiveKeyframes(readTransform(selectedActive.transform)));
  const animationPlayhead = useEditorStore((state) => (animated ? state.playhead : 0));
  // Drop the committed draft only once the fresh sequence has propagated (armed on commit), so the
  // box never flashes back to the pre-drag transform between release and the server round-trip.
  React.useEffect(() => {
    if (tfSettleRef.current) {
      tfSettleRef.current = false;
      setDraft(null);
    }
  }, [sequence]);
  const draftFor = (clipId: string | undefined) => (draft && selectedActive?.id === clipId ? draft : null);
  

  // Active video/image clips in z-order (base first = bottom, overlays bottom→top) as
  // compositor layers, each carrying its live drag transform. Memoised so the compositor's
  // decoder pool doesn't churn on every playhead tick.
  const compositorLayers = React.useMemo<CompositorLayer[]>(
    () =>
      sceneLayers.map((layer) => ({
        clip: layer.clip,
        asset: layer.asset,
        isBase: layer.isBase,
        transformOverride: draft && selectedActive?.id === layer.clip.id ? draft : null,
      })),
    [sceneLayers, draft, selectedActive?.id],
  );
  // Video clips (any video track) the playhead is about to reach — handed to the compositor to warm
  // their decoders before the cut, so playing into a never-seen proxy paints immediately instead of
  // flashing black through its fetch/parse/first-GOP window. The id-set (not the clip objects) is the
  // stable key: it only changes when a clip enters/leaves the look-ahead window, so the array identity
  // holds across playhead ticks and the compositor's source pool doesn't churn every frame.
  const prewarmSet = React.useMemo(() => new Set(prewarmKey ? prewarmKey.split(",") : []), [prewarmKey]);
  const prewarmLayers = React.useMemo<CompositorLayer[]>(() => {
    const out: CompositorLayer[] = [];
    for (const track of videoTracks) {
      for (const clip of track.clips ?? []) {
        if (!prewarmSet.has(clip.id)) continue;
        const asset = clip.asset_id ? assetById.get(clip.asset_id) : null;
        if (asset && asset.kind === "video") out.push({ clip, asset, isBase: false });
      }
    }
    return out;
  }, [prewarmSet, videoTracks, assetById]);
  // Only take the canvas path when every active clip can be drawn there (image, or a
  // video whose proxy is ready); otherwise fall back wholesale to the element preview.
  // Assets whose proxy turned out to be undecodable HERE — a codec this browser lacks, a
  // truncated file. proxy_status says the file exists, not that this machine can play it, so
  // that check alone let a decode failure show as a black frame. Falling back is per-asset and
  // sticky for the session — retrying every frame would flicker between black and the element.
  const [undecodable, setUndecodable] = React.useState<ReadonlySet<string>>(() => new Set());
  const markUndecodable = React.useCallback((assetId: string) => {
    setUndecodable((current) => (current.has(assetId) ? current : new Set(current).add(assetId)));
  }, []);
  // 播放头**当前真正要画**的素材。按整条序列判定过一次(为了让引擎选择稳定,避免每帧在
  // 合成器/元素路之间来回切),但元素路删掉之后引擎只有一个,不会再切,所以这里回到逐帧判定
  // ——时间线末尾一个还在转码的片段,不该把开头已经能放的部分一起挡住。
  const activeVisualAssets = React.useMemo(() => {
    const seen = new Map<string, Asset>();
    for (const layer of sceneLayers) seen.set(layer.asset.id, layer.asset);
    return [...seen.values()];
  }, [sceneLayers]);
  // **代理换了就重新判一次。**「本机解不动」说的是"这一份代理文件这台机器解不了",不是这个素材
  // 永远解不了 —— 重新生成一份通常就好了(界面上那个按钮正是干这个的)。可这个标记原先只进不出:
  // 代理换好了,画面仍旧黑着,只有刷新整页才活过来。而刷新之所以有效,恰恰是因为它把这个 Set 清空了。
  //
  // 判据取代理的**指纹**(素材 id + proxy_key + proxy_status):它一变就说明盘上换了一份文件,
  // 上一次的失败结论随之作废。不用定时重试 —— 那会在真解不动时每隔几秒黑一下。
  const proxyFingerprint = React.useMemo(
    () =>
      activeVisualAssets
        .map((asset) => {
          const info = (asset.media_info ?? {}) as {
            proxy_key?: string;
            proxy_status?: string;
            proxy_spec_version?: number;
          };
          return `${asset.id}:${info.proxy_key ?? ""}:${info.proxy_status ?? ""}:${info.proxy_spec_version ?? ""}`;
        })
        .join("|"),
    [activeVisualAssets],
  );
  React.useEffect(() => {
    setUndecodable((current) => (current.size ? new Set() : current));
  }, [proxyFingerprint]);

  // 画不出来的原因(全部就绪则为 null)。环境不支持 WebCodecs 时压过一切:那是整个预览引擎缺失,
  // 报某个素材"转码中"会把用户引到错误的方向。
  const previewBlock = React.useMemo(
    () => (webCodecsOk ? blockingPreviewState(activeVisualAssets, undecodable) : { state: "unsupported" as const, assets: [] }),
    [webCodecsOk, activeVisualAssets, undecodable],
  );
  // EVERY audio-bearing clip (base video-track video clips + all audio-track clips) fed to the
  // WebAudio mixer, which filters by the live playhead itself. Passing the full set — not just
  // the currently-active clips — means a clip that comes up under the advancing playhead is
  // already in the mixer's list, so it starts on time instead of one render late.
  const audioSources = React.useMemo(
    () => buildAudioSources(sequence.tracks ?? [], assetById),
    [sequence.tracks, assetById],
  );
  // 会自己好起来的状态才轮询素材:否则转好了界面也不会自己活过来,用户只能手动刷新。
  // 反过来,**永远不会好的状态不能轮询** —— 这台后端关掉了代理生成时,原先那句
  // `=== "transcoding"` 会一直成立,于是每 2 秒问一次素材,问到用户关掉页面为止。
  // 音频代理还在转的片段,转好之前预览里没有声音 —— 和画面代理一样,要轮询素材才能自己接上。
  const audioPending = React.useMemo(
    () => audioSources.some((spec) => audioProxyPending(assetById.get(spec.assetId))),
    [audioSources, assetById],
  );
  const pendingProxy = (previewBlock ? resolvesOnItsOwn(previewBlock.state) : false) || audioPending;
  React.useEffect(() => {
    if (!pendingProxy || !onRefreshAssets) return;
    const timer = window.setInterval(onRefreshAssets, 2000);
    return () => window.clearInterval(timer);
  }, [pendingProxy, onRefreshAssets]);


  // 逐帧按帧号走、拖进度条落到帧上 —— 与时间线同一套帧对齐(geometry 的帧函数)。
  const fps = sequence.fps;
  const seekFromScrub = (clientX: number) => {
    const rect = scrubRef.current?.getBoundingClientRect();
    if (!rect || totalDuration <= 0) return;
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    setPlayhead(Math.min(totalDuration, snapToFrame(ratio * totalDuration, fps)));
  };
  const handleScrub = (event: React.PointerEvent<HTMLDivElement>) => {
    seekFromScrub(event.clientX);
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // synthetic/stale pointers cannot be captured; dragging still works while pressed
    }
  };
  const toggleFullscreen = () => {
    // Fullscreen the monitor shell, not just the picture: the scrubber and the
    // bottom controls are siblings of the stage. Requesting the stage made the
    // browser exclude them, so fullscreen had no progress bar and no way to
    // pause/seek/leave except Esc. The shell keeps the frame's size-container
    // available above the controls, so the 16:9 letterbox math is unchanged.
    const shell = monitorShellRef.current;
    if (!shell) return;
    if (document.fullscreenElement) void document.exitFullscreen();
    else void shell.requestFullscreen().catch(() => undefined);
  };
  const playToggle = () => {
    if (!playing && totalDuration > 0 && useEditorStore.getState().playhead >= totalDuration) setPlayhead(0);
    togglePlaying();
  };
  // 帧步进在点下去那一刻读播放头,不订阅;按帧号加减,不把 1/fps 浮点累加。
  const stepFrames = (frames: number) => {
    const at = frameTime(frameAt(useEditorStore.getState().playhead, fps) + frames, fps);
    setPlayhead(Math.max(0, Math.min(totalDuration, at)));
  };
  // Frame click toggles play — but not the click that just ended a transform drag.
  /**
   * 此刻那一框字幕:TextLook(和导出同一个组件)+ 字幕的排版,按锚点摆;入场 / 出场动效此刻的偏移叠在定位后面;
   * 能拖的时候在画面上直接拖(只改 x / y,松手提交)。
   */
  function renderSubtitle() {
    const style = subtitleDrag ? { ...subtitleStyle, ...subtitleDrag } : subtitleStyle;
    let shown: number | null = null;
    let extra: Parameters<typeof subtitlePlacementCss>[1];
    const frame = subtitleAnimated
      ? subtitleFrameList.find((one) => one.start <= animationPlayhead && animationPlayhead < one.end)
      : undefined;
    if (frame) {
      const duration = frame.end - frame.start;
      const plan = readAnimation(style.animation, duration, textAnimations);
      const moving = sampleTransform(
        animateTransform({ scale: 1, x: 0, y: 0, rotation: 0, opacity: 1 }, plan, duration),
        (animationPlayhead - frame.start) / duration,
      );
      //: 半帧单位换成容器宽的 cqw:x 一个单位是半个画宽(50cqw),y 一个单位是半个画高(画高 = 宽 × 高宽比)。
      extra = {
        dx: `${moving.x * 50}cqw`,
        dy: `${moving.y * 50 * (sequence.height / Math.max(sequence.width, 1))}cqw`,
        scale: moving.scale,
        rotation: moving.rotation,
        opacity: moving.opacity,
      };
      if (plan.entry?.reveal) shown = revealedCount(emphasisVisibleText(frame.text), plan, animationPlayhead - frame.start, duration);
    }
    const draggable = Boolean(onSetSubtitleStyle) && !previewBlock;
    return (
      <TextLook
        data-testid="monitor-subtitle"
        // 定位 / 几何全部来自 subtitlePlacementCss 与 textLookCss(和导出同一套),类里不写定位类。
        className={cn("absolute z-[3] touch-none", draggable ? "pointer-events-auto cursor-move select-none" : "pointer-events-none")}
        style={subtitleLook(style)}
        frameWidth={sequence.width}
        text={activeSubtitleText}
        shown={shown}
        layout={subtitleLayout(sequence.width)}
        containerStyle={subtitlePlacementCss(style, extra)}
        onPointerDown={(event) => {
          if (!draggable) return;
          event.stopPropagation();
          event.currentTarget.setPointerCapture(event.pointerId);
          const stage = stageRef.current?.getBoundingClientRect();
          const box = event.currentTarget.getBoundingClientRect();
          subtitleDragStart.current = {
            pointerX: event.clientX,
            pointerY: event.clientY,
            x: style.x,
            y: style.y,
            moved: false,
            stage: stage ? { left: stage.left, top: stage.top, width: stage.width, height: stage.height } : null,
            box: { left: box.left, top: box.top, right: box.right, bottom: box.bottom },
          };
        }}
        onPointerMove={(event) => {
          const start = subtitleDragStart.current;
          if (!start?.stage) return;
          const dx = event.clientX - start.pointerX;
          const dy = event.clientY - start.pointerY;
          if (!start.moved && Math.hypot(dx, dy) < 3) return;
          start.moved = true;
          tfInteractRef.current = performance.now();
          let movedX = dx;
          let movedY = dy;
          //: 开了安全区:按**实际渲出来的框**和画幅矩形钳位移,框整个留在右侧按钮 / 底部说明栏之外。
          if (subtitleStyle.safe_area && start.box) {
            const stage = start.stage;
            const box = start.box;
            const insets = subtitleSafeInsets(stage.width, stage.height);
            const safeLeft = stage.left + insets.left * stage.width;
            const safeRight = stage.left + stage.width - insets.right * stage.width;
            const safeTop = stage.top + insets.top * stage.height;
            const safeBottom = stage.top + stage.height - insets.bottom * stage.height;
            //: 框比安全区还宽 / 高时贴住安全区的左上角,不反向钳。
            movedX = Math.max(safeLeft - box.left, Math.min(safeRight - box.right, dx));
            movedY = Math.max(safeTop - box.top, Math.min(safeBottom - box.bottom, dy));
          }
          //: 再钳在画面内,存四位小数就够(一万分之一个半帧,不到一个像素)
          const clamp = (value: number) => Math.round(Math.max(-1, Math.min(1, value)) * 1e4) / 1e4;
          setSubtitleDrag({
            x: clamp(start.x + (movedX / start.stage.width) * 2),
            y: clamp(start.y + (movedY / start.stage.height) * 2),
          });
        }}
        onPointerUp={() => {
          const start = subtitleDragStart.current;
          subtitleDragStart.current = null;
          if (!start?.moved || !subtitleDrag) return;
          tfInteractRef.current = performance.now();
          onSetSubtitleStyle?.({ ...subtitleStyle, x: subtitleDrag.x, y: subtitleDrag.y });
        }}
      />
    );
  }

  const onFrameClick = () => {
    if (performance.now() - tfInteractRef.current < 300) return;
    playToggle();
  };

  return (
    <div
      ref={monitorShellRef}
      className="grid h-full min-w-0 grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,1fr)_auto_auto] [&:fullscreen]:h-screen [&:fullscreen]:w-screen [&:fullscreen]:bg-black [&:fullscreen::backdrop]:bg-black"
    >
      {/* 音频只有一条路:WebAudio 混音器,它的 AudioContext 同时是时间线的主时钟。
          曾经还有一条「每个活跃音频片段一个 <audio>」的元素路,随画面元素路一并删除——
          两条路并存时混音器与 <video> 会各放一遍,所以引擎选择必须是唯一且稳定的一个。 */}
      <WebAudioMixer sources={audioSources} totalDuration={totalDuration} />
      <div className="grid min-h-0 place-items-center p-3 [container-type:size]">
        <div className="relative aspect-video max-h-full max-w-full overflow-hidden rounded-sm bg-black [container-type:inline-size] w-[min(100cqw,calc(100cqh*var(--frame-ar,1.7778)))] [:fullscreen_&]:rounded-none" ref={stageRef} onClick={onFrameClick} style={frameStyle}>
          {posterSrc && (
            <img
              src={posterSrc}
              alt=""
              aria-hidden="true"
              draggable={false}
              className="pointer-events-none absolute inset-0 z-0 h-full w-full"
              style={fitStyle}
              onError={(event) => {
                event.currentTarget.style.display = "none";
              }}
            />
          )}
          {/* fillMode=blur 的模糊背景由 paintScene 直接画在同一张 canvas 上(见 scenePaint),
              这里不再另铺一层 DOM 视频——那是元素路的做法,两者会叠出双重背景。 */}
          <CanvasCompositor
            onSourceFailed={markUndecodable}
            onFramePainted={setPaintedPicture}
            layers={compositorLayers}
            prewarmLayers={prewarmLayers}
            width={sequence.width}
            height={sequence.height}
            fillMode={fillMode}
            className="absolute inset-0 z-[1] h-full w-full object-contain"
            style={fitStyle}
          />
          {/* 画不出来时它必须在**最上层**:变换手柄是 z-[4]、文字片段的拖动层是 z-[3] 且排在更后面,
              两者都会压住这块提示 —— 线上的表现是「重新生成代理」那个按钮点不到,指针落在拖动层上。
              抬 z 只是止血,真正的修法在下面:画面都出不来时,那些操作层根本不该存在。 */}
          {previewBlock && (
            <PreviewUnavailable state={previewBlock.state} assets={previewBlock.assets} onRetried={onRefreshAssets} />
          )}
          {offlineClip && (
            /* 压在合成画面之上、在变换手柄(z-[4])之下:它是一块状态提示,不该挡住
               用户对这一段做别的操作(选中、改变换、删除)。 */
            <div className="pointer-events-none absolute inset-0 z-[3] grid place-items-center bg-[color-mix(in_srgb,var(--destructive)_55%,#000)] px-6 text-center">
              <div className="grid gap-1.5">
                <span className="text-ui-md font-semibold uppercase tracking-[0.12em] text-white">
                  {t("clipOffline")}
                </span>
                <span className="text-ui-sm text-[rgb(255_255_255/0.75)]">
                  {String((offlineClip.offline_asset as { name?: string } | null)?.name ?? "")}
                </span>
              </div>
            </div>
          )}
          {sceneLayers.length === 0 && !offlineClip && (
            <div className="grid h-full w-full place-items-center bg-black object-contain">
              <span className="px-5 text-center text-ui-sm text-[rgb(255_255_255/0.4)]">{t("monitorBlankHint")}</span>
            </div>
          )}
          {vignette > 0 && (
            <div
              className="pointer-events-none absolute inset-0 z-[2]"
              style={{ boxShadow: `inset 0 0 ${60 + vignette * 120}px ${vignette * 60}px rgba(0,0,0,${0.35 + vignette * 0.4})` }}
            />
          )}
          {grain > 0 && <FilmGrain amount={grain} />}
          {activeSubtitleText && renderSubtitle()}
          {/* 花字:每条按自身 transform 定位、随关键帧动画,DOM 叠加在视频之上(与导出的 ASS 一致)。 */}
          {/* 同上:画不出来时,文字片段的拖动/编辑层也不该在 —— 它是 z-[3] 且排在提示之后,
              正是压住那个按钮的另一层。 */}
          {!previewBlock &&
            animatedTexts.map(({ clip, plan, duration, transform }) => {
            // 拖外框(TransformOverlay)时 draft 实时驱动,花字与手柄同步动;否则按(烘焙过动效的)关键帧采样。
            const tf = draftFor(clip.id) ?? sampleTransform(transform, clipProgress(clip, animationPlayhead));
            const textStyle = readTextStyle((clip.effects as { text_style?: unknown } | undefined)?.text_style);
            const text = clip.text_override ?? "";
            if (editingTextId === clip.id) {
              // 就地编辑:独立 key 重挂 + ref 一次性写入内容(无 React children),避免每帧重渲染覆盖输入。
              // 只编辑填充那一层(底框照画);描边与投影在退出编辑后回来。
              const look = textLookCss(textStyle, sequence.width);
              return (
                <div
                  key={`${clip.id}-edit`}
                  className="pointer-events-auto absolute z-[5] cursor-text outline outline-2 outline-primary"
                  style={{ ...textPlacementCss(tf), ...look.box }}
                  onPointerDown={(event) => event.stopPropagation()}
                >
                <span
                  style={look.fill}
                  contentEditable
                  suppressContentEditableWarning
                  ref={(el) => {
                    if (el && !el.dataset.init) {
                      el.dataset.init = "1";
                      el.textContent = clip.text_override ?? "";
                      el.focus();
                      const range = document.createRange();
                      range.selectNodeContents(el);
                      const sel = window.getSelection();
                      sel?.removeAllRanges();
                      sel?.addRange(range);
                    }
                  }}
                  onKeyDown={(event) => {
                    if (isImeKeystroke(event)) return;
                    if (event.key === "Escape") {
                      cancelEditRef.current = true;
                      event.currentTarget.blur();
                    } else if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      event.currentTarget.blur();
                    }
                  }}
                  onBlur={(event) => {
                    const text = (event.currentTarget.textContent ?? "").trim();
                    setEditingTextId(null);
                    if (!cancelEditRef.current && text && text !== clip.text_override) onSetText?.(clip.id, text);
                    cancelEditRef.current = false;
                  }}
                />
                </div>
              );
            }
            return (
              <TextLook
                key={clip.id}
                className="pointer-events-auto absolute z-[3] cursor-move"
                style={textStyle}
                frameWidth={sequence.width}
                text={text}
                shown={plan.entry?.reveal ? revealedCount(emphasisVisibleText(text), plan, animationPlayhead - clip.timeline_start, duration) : null}
                containerStyle={textPlacementCss(tf)}
                onClick={(event) => {
                  event.stopPropagation();
                  useEditorStore.getState().selectClip(clip.id);
                }}
                onDoubleClick={(event) => {
                  event.stopPropagation();
                  useEditorStore.getState().selectClip(clip.id);
                  setEditingTextId(clip.id);
                }}
              />
            );
          })}
          {/* **画不出来时不给操作层。** 你没法去拖一个看不见的东西,而它们只会挡住那块提示上的
              按钮(线上就是「重新生成代理」点不到)。这比单纯抬 z 更对:不是遮挡顺序的问题,
              是这些控件此刻本就不该在。 */}
          {selectedActive && onSetTransform && !previewBlock && (
            <div className="pointer-events-none absolute inset-0 z-[4]" onClick={(event) => event.stopPropagation()}>
              <TransformOverlay
                frameRef={stageRef}
                transform={draft ?? sampleTransform(readTransform(selectedActive.transform), clipProgress(selectedActive, animationPlayhead))}
                onChange={(tf) => {
                  tfInteractRef.current = performance.now();
                  setDraft(tf);
                }}
                onCommit={(next) => {
                  tfInteractRef.current = performance.now();
                  tfSettleRef.current = true; // hold the draft until the fresh sequence arrives
                  // 关键帧模式:拖拽结果写到当前进度的关键帧(已打点的属性),而不是覆盖基值。
                  const committed = onSetTransform(
                    selectedActive.id,
                    applyTransformCommit(
                      readTransform(selectedActive.transform),
                      clipProgress(selectedActive, useEditorStore.getState().playhead),
                      next,
                    ),
                  );
                  // 失败时序列不会变,等"新序列到了再撤草稿"就会一直等下去 —— 当场撤掉,回到已保存的样子。
                  if (committed instanceof Promise) {
                    committed.catch(() => {
                      tfSettleRef.current = false;
                      setDraft(null);
                    });
                  }
                }}
              />
            </div>
          )}
        </div>
      </div>
      <div
        className="group/scrub relative mx-3 flex h-3.5 cursor-pointer touch-none items-center before:absolute before:inset-x-0 before:h-[3px] before:rounded-sm before:bg-[rgb(255_255_255/0.16)] before:content-['']"
        ref={scrubRef}
        onPointerDown={handleScrub}
        onPointerMove={(event) => event.buttons & 1 && seekFromScrub(event.clientX)}
      >
        <ScrubFill totalDuration={totalDuration} />
      </div>
      {/* 底部行:左右缩进与画面/进度条同一刻度(12px);上下留白让按钮离面板底边有呼吸感,
          不再紧贴底边界线(pt 略小于 pb,视觉重心稍稍上抬)。 */}
      <div className="flex flex-wrap items-center justify-center gap-x-4 gap-y-2 px-4 pb-3 pt-2 [&>div:last-child]:justify-end [&_button]:text-[#c6cbd2] [&_button:hover]:bg-[rgb(255_255_255/0.08)] [&_button:hover]:text-white">
        <div className="flex items-center gap-1">
          <IconButton variant="ghost" size="icon-sm" onClick={() => setPlayhead(0)} label={t("monStart")} shortcut="Home">
            <SkipBack size={14} />
          </IconButton>
          <IconButton variant="ghost" size="icon-sm" onClick={() => stepFrames(-1)} label={t("monFrameBack")} shortcut="←">
            <StepBack size={14} />
          </IconButton>
          <IconButton variant="secondary" size="icon-sm" className="rounded-full! bg-white! text-[#17181a]! transition-transform duration-100 hover:scale-[1.06] hover:bg-white! hover:text-[#17181a]!" onClick={playToggle} label={t("playPause")} shortcut={t("keySpace")}>
            {playing ? <Pause size={14} /> : <Play size={14} className="ml-px" />}
          </IconButton>
          <IconButton variant="ghost" size="icon-sm" onClick={() => stepFrames(1)} label={t("monFrameForward")} shortcut="→">
            <StepForward size={14} />
          </IconButton>
          <IconButton variant="ghost" size="icon-sm" onClick={() => setPlayhead(totalDuration)} label={t("monEnd")} shortcut="End">
            <SkipForward size={14} />
          </IconButton>
          <IconButton
            variant="ghost"
            size="icon-sm"
            className={loop ? "bg-[rgb(255_255_255/0.1)]! text-primary!" : undefined}
            onClick={toggleLoop}
            aria-pressed={loop}
            label={t("monLoop")}
          >
            <Repeat size={13} />
          </IconButton>
          <Hint label={t("monRate")}>
            <button type="button" className="timecode h-8 min-w-8 cursor-pointer rounded-md bg-transparent px-2 text-ui-xs text-[#c6cbd2] hover:bg-[rgb(255_255_255/0.08)] hover:text-white" onClick={cyclePlaybackRate} aria-label={t("monRate")}>
              {playbackRate}x
            </button>
          </Hint>
        </div>
        <MonitorTimecode totalDuration={totalDuration} fps={fps} />
        <div className="flex items-center gap-1">
          <IconButton variant="ghost" size="icon-sm" onClick={toggleMuted} aria-pressed={masterMuted} label={t("monMute")}>
            {masterMuted || volume === 0 ? <VolumeX size={14} /> : <Volume2 size={14} />}
          </IconButton>
          <Slider
            className="w-[68px] flex-none [--slider-range:rgba(255,255,255,0.75)] [--slider-thumb:#ffffff] [--slider-track:rgba(255,255,255,0.22)]"
            min={0}
            max={1}
            step={0.05}
            value={[masterMuted ? 0 : volume]}
            onValueChange={([value]) => setVolume(value)}
            aria-label={t("monVolume")}
          />
          <IconButton
            variant="ghost"
            size="icon-sm"
            onClick={toggleFullscreen}
            label={isFullscreen ? t("monExitFullscreen") : t("monFullscreen")}
          >
            {isFullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
          </IconButton>
        </div>
      </div>
    </div>
  );
}

/** 场景键要扫的片段:在场判定用 present,预热判定用 upcoming(视频素材的片段)。 */
interface SceneIndex {
  present: Clip[];
  upcoming: { clip: Clip; horizon: number }[];
}

/**
 * 播放头下在场的片段 id + 即将到来、要预热解码器的片段 id,拼成一个字符串:`在场|预热`。
 * 片段集合不变时它就不变 —— 监视器据此决定要不要重渲,而不是跟着播放头每帧重渲。
 */
export function monitorSceneKey(index: SceneIndex, playhead: number): string {
  const present: string[] = [];
  for (const clip of index.present) {
    if (playhead >= clip.timeline_start && playhead < clipEnd(clip)) present.push(clip.id);
  }
  const upcoming: string[] = [];
  for (const { clip, horizon } of index.upcoming) {
    if (clip.timeline_start > playhead && clip.timeline_start <= playhead + horizon) upcoming.push(clip.id);
  }
  return `${present.join(",")}|${upcoming.join(",")}`;
}

/** 进度条的填充:逐帧跟播放头,所以单独成一个小订阅者,不拖着整个监视器重渲。 */
function ScrubFill({ totalDuration }: { totalDuration: number }) {
  const playhead = useEditorStore((state) => state.playhead);
  return (
    <div
      className="pointer-events-none relative h-[3px] rounded-sm bg-primary after:absolute after:-right-[5px] after:top-1/2 after:h-2.5 after:w-2.5 after:-translate-y-1/2 after:rounded-full after:bg-white after:opacity-0 after:transition-opacity after:duration-100 after:content-[''] group-hover/scrub:after:opacity-100"
      style={{ width: totalDuration > 0 ? `${(Math.min(playhead, totalDuration) / totalDuration) * 100}%` : "0%" }}
    />
  );
}

/** 时间码读数:同上,独立订阅播放头。 */
function MonitorTimecode({ totalDuration, fps }: { totalDuration: number; fps: number }) {
  const playhead = useEditorStore((state) => state.playhead);
  return (
    <div className="timecode whitespace-nowrap text-ui-xs text-[#e8eaed]" data-testid="monitor-timecode">
      {formatFrameTimecode(playhead, fps)}
      <span className="text-[#82878f]"> / {formatFrameTimecode(totalDuration, fps)}</span>
    </div>
  );
}
