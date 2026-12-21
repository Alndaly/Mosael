import React from "react";

import { assetFileUrl, assetPreviewUrl, assetProxyUrl, lutFileUrl, type Asset, type Clip } from "@/api/client";
import { frameAt } from "@/domain/timeline/geometry";
import { readClipAppearance } from "@/features/editor/clipAppearance";
import { pictureBrightness } from "@/features/editor/clipFade";
import { readClipWipes } from "@/features/editor/clipWipe";
import { fetchCubeLut } from "@/features/editor/grade/cubeLut";
import { readPictureGrade, type ClipEffects } from "@/features/editor/grade/pictureGrade";
import { PictureGrader } from "@/features/editor/grade/pictureGrader";
import { useLookCatalog } from "@/features/editor/looks";
import type { ProxyVideoSource } from "@/features/editor/playback/ProxyVideoSource";
import { AnimatedImage } from "@/features/editor/playback/animatedImage";
import { paintScene, type ScenePaintLayer } from "@/features/editor/playback/scenePaint";
import { VideoSourcePool, type WantedSource } from "@/features/editor/playback/videoSourcePool";
import { OriginalVideoSource } from "@/features/editor/playback/OriginalVideoSource";
import { canvasBackingFor } from "@/features/editor/playback/canvasSizing";
import { readTransform, type Transform } from "@/features/editor/TransformOverlay";
import { clipProgress, sampleTransform } from "@/features/editor/keyframes";
import { livePlayhead } from "@/features/editor/playback/playbackClock";
import { useEditorStore } from "@/features/editor/editorStore";

export interface CompositorLayer {
  clip: Clip;
  asset: Asset;
  /** 底图(跟随序列填充方式)还是叠加层 —— 由 sceneLayersAt 判定后带进来,不按数组位置猜:
      底图轨此刻空着时,排第一的是画中画,它不该吃填充方式。 */
  isBase: boolean;
  /** Live transform while dragging the on-canvas handles. */
  transformOverride?: Transform | null;
}

/**
 * S2 of the compositor: every active video/image clip drawn onto ONE canvas in z-order
 * (bottom → top), each with its own transform, opacity and colour grade — replacing the
 * base `<video>` plus N overlay elements with a single decode-and-composite pass. Video
 * clips decode from their proxy via {@link VideoSourcePool} (one shared index + byte cache per
 * asset, one decoder cursor per clip, handed on across cuts); images blit from a cached
 * `<img>`. The rAF loop reads layers + playhead from refs so paint never restarts on a
 * React re-render.
 */
export function CanvasCompositor({
  layers,
  prewarmLayers,
  width,
  height,
  fps,
  fillMode = "cover",
  background = "#000000",
  className,
  style,
  onSourceFailed,
}: {
  layers: CompositorLayer[];
  /** Clips the playhead is about to reach (video only). Their decoders are kept alive and their
      first frame primed ahead of time, so crossing a cut into a cold proxy doesn't flash black
      while it fetches/parses/decodes. Never drawn — priming only. */
  prewarmLayers?: CompositorLayer[];
  width: number;
  height: number;
  fps: number;
  /** Base-layer fit, matching the sequence reframe (overlay layers always cover). */
  fillMode?: "cover" | "contain" | "blur";
  /** 画布底色(#rrggbb),整条序列一个。 */
  background?: string;
  className?: string;
  style?: React.CSSProperties;
  /** A proxy that cannot be decoded here. The caller should drop back to element playback —
      otherwise the layer simply never paints and the viewer sees an unexplained black frame. */
  onSourceFailed?: (assetId: string) => void;
}) {
  const playing = useEditorStore((state) => state.playing);
  const canvasRef = React.useRef<HTMLCanvasElement | null>(null);
  // CSS 尺寸 × DPR 才是这块 canvas 真正该分配的像素。此前后备像素直接等于序列分辨率:
  // 在 Retina 监视器上等于先画 1920 再被浏览器放大,和第二层降采样叠在一起,看起来就是糊。
  // 只观察 CSS 尺寸;DPR 变化(跨屏拖动、系统缩放)由 window resize 一并处理。
  const viewportRef = React.useRef({ width: 0, height: 0, dpr: 1 });
  // 素材共用样本表与样本数据缓存,片段各占一个解码游标,离场的游标留给同素材的下一段接着用;
  // 不在场的素材按占用字节停放(见 videoSourcePool)。
  const poolRef = React.useRef<VideoSourcePool | null>(null);
  if (!poolRef.current) poolRef.current = new VideoSourcePool(IDLE_SOURCE_BYTE_BUDGET);
  const onSourceFailedRef = React.useRef(onSourceFailed);
  onSourceFailedRef.current = onSourceFailed;
  const reportedFailures = React.useRef<Set<string>>(new Set());
  // Set whenever anything that affects the picture changes; the draw loop clears it once the
  // frame it produced has settled.
  const dirtyRef = React.useRef(true);
  const imagesRef = React.useRef<Map<string, HTMLImageElement>>(new Map());
  /** 会动的图,素材 id → 它的帧。没解好、或者其实不会动,就先画(一直画)上面那张。 */
  const movingRef = React.useRef<Map<string, AnimatedImage>>(new Map());
  // Paused only: one original-file decoder per visible clip. Keyed like the
  // proxy cursor so two cuts of the same asset at different times don't fight
  // over one seek position.
  const originalsRef = React.useRef<Map<string, OriginalVideoSource>>(new Map());
  const layersRef = React.useRef(layers);
  layersRef.current = layers;
  const prewarmRef = React.useRef(prewarmLayers);
  prewarmRef.current = prewarmLayers;
  const fillModeRef = React.useRef(fillMode);
  fillModeRef.current = fillMode;
  const backgroundRef = React.useRef(background);
  backgroundRef.current = background;
  React.useEffect(() => {
    dirtyRef.current = true;
  }, [width, height, fillMode, background]);

  React.useLayoutEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const measure = () => {
      const rect = canvas.getBoundingClientRect();
      const next = { width: rect.width, height: rect.height, dpr: window.devicePixelRatio || 1 };
      const previous = viewportRef.current;
      if (
        previous.width === next.width &&
        previous.height === next.height &&
        previous.dpr === next.dpr
      ) {
        return;
      }
      viewportRef.current = next;
      dirtyRef.current = true;
    };
    const observer = new ResizeObserver(measure);
    observer.observe(canvas);
    // 跨屏拖动会改 devicePixelRatio,但元素 CSS 尺寸不一定变;window.resize 覆盖这一档。
    window.addEventListener("resize", measure);
    measure();
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);

  // 每个片段的调色。滤镜目录还没到时先按没有滤镜画,到了重算一遍。
  const lookCatalog = useLookCatalog();
  const grades = React.useMemo(
    () => layers.map((layer) => readPictureGrade((layer.clip.effects ?? {}) as ClipEffects, lookCatalog)),
    [layers, lookCatalog],
  );
  const gradesRef = React.useRef(grades);
  gradesRef.current = grades;
  const graderRef = React.useRef<PictureGrader | null>(null);
  if (!graderRef.current) graderRef.current = new PictureGrader();
  // LUT 取来之前先按没有 LUT 画,到了再补上。
  React.useEffect(() => {
    dirtyRef.current = true;
    for (const { lut } of grades.filter((grade) => grade !== null)) {
      if (!lut || graderRef.current?.hasLut(lut)) continue;
      void fetchCubeLut(lutFileUrl(lut)).then((cube) => {
        graderRef.current?.setLut(lut, cube);
        dirtyRef.current = true;
      });
    }
  }, [grades]);

  // Keep the decoder/image pools in step with the active asset set.
  React.useEffect(() => {
    // 解码游标按**片段**分,不按素材:游标有自己的播放位置,而位置属于片段 —— 同一素材放在两层的不同
    // 时间上(画中画套自己的源、复制出来当背景的一段),共用一个游标就是每帧被要两个位置,两边来回
    // seek、谁也攒不下一帧,双双黑屏。样本表和样本数据则按素材共享(那是只读的)。
    // Images stay keyed by asset — an <img> has no position, so sharing one is correct.
    const wantVideo: WantedSource[] = [];
    const wantImage = new Map<string, Asset>();
    const playhead = useEditorStore.getState().playhead;
    for (const layer of layers) {
      if (layer.asset.kind === "image") wantImage.set(layer.asset.id, layer.asset);
      else wantVideo.push(wanted(layer, layer.clip.src_in + (playhead - layer.clip.timeline_start) * (layer.clip.speed || 1)));
    }
    // Upcoming clips keep their cursor too — assigned here so the fetch/decode starts ahead of the
    // playhead; the draw loop then primes their first frame. (Video only; images decode instantly.)
    for (const layer of prewarmLayers ?? []) {
      if (layer.asset.kind !== "image") wantVideo.push(wanted(layer, layer.clip.src_in));
    }
    poolRef.current?.sync(wantVideo);
    dirtyRef.current = true;
    for (const [id, asset] of wantImage) {
      if (!imagesRef.current.has(id)) {
        const img = new Image();
        // 调色在 WebGL 里做,浏览器只让它读带了 CORS 的图。onload 标脏:暂停着的画布已经停在黑场上时,
        // 晚到的图也要补画。
        img.crossOrigin = "anonymous";
        img.onload = () => {
          dirtyRef.current = true;
        };
        img.src = assetPreviewUrl(id);
        imagesRef.current.set(id, img);
        if (MAY_MOVE.test(asset.file_key)) {
          void openMoving(id).then((moving) => {
            if (!moving) return;
            //: 打开要一会儿,这期间片段可能已经离场。
            if (imagesRef.current.get(id) !== img) return moving.close();
            movingRef.current.set(id, moving);
            dirtyRef.current = true;
          });
        }
      }
    }
    imagesRef.current.forEach((_img, id) => {
      if (wantImage.has(id)) return;
      imagesRef.current.delete(id);
      movingRef.current.get(id)?.close();
      movingRef.current.delete(id);
    });
  }, [layers, prewarmLayers]);

  // Only while parked. Playback keeps the proxy path (deterministic seek, one
  // clock); pausing upgrades the visible clips to the original file, where the
  // browser's own decoder can deliver detail the 1080p proxy discarded.
  React.useEffect(() => {
    const wanted = new Set<string>();
    if (!playing) {
      for (const layer of layers) {
        if (layer.asset.kind !== "video") continue;
        const key = sourceKey(layer);
        wanted.add(key);
        if (!originalsRef.current.has(key)) {
          originalsRef.current.set(
            key,
            new OriginalVideoSource(assetFileUrl(layer.asset.id), () => {
              dirtyRef.current = true;
            }),
          );
        }
      }
    }
    originalsRef.current.forEach((source, key) => {
      if (wanted.has(key)) return;
      source.dispose();
      originalsRef.current.delete(key);
    });
  }, [layers, playing]);

  React.useEffect(() => {
    return () => {
      poolRef.current?.close();
      poolRef.current = null;
      graderRef.current?.dispose();
      graderRef.current = null;
      imagesRef.current.clear();
      movingRef.current.forEach((moving) => moving.close());
      movingRef.current.clear();
      originalsRef.current.forEach((source) => source.dispose());
      originalsRef.current.clear();
    };
  }, []);

  React.useEffect(() => {
    let raf = 0;
    let lastPlayhead = Number.NaN;
    let lastSignature = "";
    let settled = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const canvas = canvasRef.current;
      if (!canvas) return;
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      const backing = canvasBackingFor(viewportRef.current, viewportRef.current.dpr, { width, height });
      if (canvas.width !== backing.width) canvas.width = backing.width;
      if (canvas.height !== backing.height) canvas.height = backing.height;
      // paintScene keeps its sequence-pixel coordinate system; this maps it onto
      // the monitor's real pixels (CSS size × DPR) instead of upscaling a
      // sequence-sized backing store.
      ctx.setTransform(backing.scaleX, 0, 0, backing.scaleY, 0, 0);

      // 播放中按音频时钟插值(见 playbackClock):store 每 40ms 才写一次,直接读它画面就是 25fps 的阶梯。
      const playhead = livePlayhead();
      const currentLayers = layersRef.current;
      const isPlaying = useEditorStore.getState().playing;

      // A paused monitor was repainting 60 times a second to produce the same pixels. Resolve
      // what WOULD be drawn first; if it matches the last pass often enough to be settled, skip
      // the clear/draw entirely. Note mediaFor is still called — it is what drives decoding, so
      // skipping it would stall the frame we are waiting to settle on.
      const pool = poolRef.current;
      const grader = graderRef.current;
      if (!pool || !grader) return;
      const resolved = currentLayers.map((layer) =>
        mediaFor(layer, playhead, { pool, images: imagesRef.current, moving: movingRef.current, originals: originalsRef.current }, isPlaying, () => {
          dirtyRef.current = true;
        }),
      );
      const signature = resolved
        .map((m, i) => `${currentLayers[i].clip.id}:${m ? mediaKey(m.source) : "-"}`)
        .join("|");

      // Report anything that will never produce a picture, once per asset, so the caller can
      // switch back to element playback rather than showing black. This MUST stay above the
      // settle check below: a proxy fails asynchronously, typically long after a paused canvas
      // has settled, and a settled canvas never re-enters the code past that early return — so
      // putting this after it meant the fallback silently never fired on a paused editor.
      for (const layer of currentLayers) {
        // Looked up per clip, reported per asset: the source is the clip's, but "this machine
        // cannot decode that proxy" is a property of the asset, and that is what the fallback
        // decision keys on.
        const source = pool.sourceFor(sourceKey(layer));
        if (source && !source.ok && !reportedFailures.current.has(layer.asset.id)) {
          reportedFailures.current.add(layer.asset.id);
          onSourceFailedRef.current?.(layer.asset.id);
        }
      }

      // Prime the decoders of clips the playhead is about to reach, at their first frame, so a cut
      // into a never-seen proxy paints immediately instead of flashing black through the fetch/
      // parse/first-GOP window. Not drawn — priming only; frameAt is idempotent once buffered, so
      // this settles to a no-op. Kept above the settle early-return for the same reason mediaFor is:
      // it is what drives decoding, and a paused playhead parked just before a cut still needs it.
      for (const layer of prewarmRef.current ?? []) {
        const source = pool.sourceFor(sourceKey(layer));
        if (source && source.ok) source.frameAt(layer.clip.src_in);
      }

      if (playhead === lastPlayhead && signature === lastSignature && !dirtyRef.current) {
        if (settled >= SETTLE_FRAMES) return;
        settled += 1;
      } else {
        settled = 0;
      }
      lastPlayhead = playhead;
      lastSignature = signature;
      dirtyRef.current = false;

      // The base frame of a new shot may still be seeking/decoding. Hold the last finished frame
      // instead of clearing to black (or painting new overlays over an old base); once the base
      // resolves the signature changes and the next pass paints the whole frame.
      const baseIndex = currentLayers.findIndex((layer) => layer.isBase);
      if (baseIndex >= 0 && !resolved[baseIndex]) return;

      // Resolve each visible layer to a finished paint spec, then hand the whole frame to the ONE
      // shared draw routine (the film is painted by it too, so preview == export pixels).
      // isBase comes from the scene model, never from array position: a base whose frame hasn't
      // decoded yet (or a base track that is empty right now) must not let an overlay inherit base framing.
      const paintLayers: ScenePaintLayer[] = [];
      for (let i = 0; i < currentLayers.length; i++) {
        const media = resolved[i];
        if (!media) continue;
        const layer = currentLayers[i];
        const duration = (layer.clip.src_out - layer.clip.src_in) / (layer.clip.speed || 1);
        // 关键帧:按播放头在片段内的进度插值,画布合成才随预览动起来(拖拽手柄时 override 优先)。
        const tf = layer.transformOverride ?? sampleTransform(readTransform(layer.clip.transform), clipProgress(layer.clip, playhead));
        paintLayers.push({
          img: media.source,
          mw: media.w,
          mh: media.h,
          matted: media.matted,
          tf,
          grade: gradesRef.current[i] ?? null,
          brightness: pictureBrightness(layer.clip.effects, playhead - layer.clip.timeline_start, duration),
          isBase: layer.isBase,
          appearance: readClipAppearance(layer.clip.effects),
          wipe: { wipes: readClipWipes(layer.clip.effects, duration), elapsed: playhead - layer.clip.timeline_start, duration },
        });
      }
      paintScene(ctx, paintLayers, {
        width, height, fillMode: fillModeRef.current, background: backgroundRef.current, grader, frame: frameAt(playhead, fps),
      });
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [width, height, fps]);

  return <canvas ref={canvasRef} className={className} style={style} />;
}

/** 不在场的素材最多停放这么多字节(样本表 + 缓存的样本数据)。按 Range 取之后每份素材只留几十秒
    的数据(按它自己的码率换算,见 ProxyMedia),这点预算能停住十几份素材,而不是从前的两三份整代理。 */
const IDLE_SOURCE_BYTE_BUDGET = 96 * 1024 * 1024;
/** Consecutive identical frames after which a paused canvas stops repainting. Frames keep
    arriving for a moment after a seek, so one identical pass is not enough to call it settled. */
const SETTLE_FRAMES = 3;

type Media = { source: CanvasImageSource; w: number; h: number; matted?: boolean };

/** Identifies WHICH picture a layer resolved to, so two passes can be compared without
    re-drawing. A VideoFrame's timestamp is exact; an <img> only changes when it finishes
    loading, which naturalWidth captures. */
function mediaKey(source: CanvasImageSource): string {
  if (typeof VideoFrame !== "undefined" && source instanceof VideoFrame) return `v${source.timestamp}`;
  if (source instanceof HTMLVideoElement) return `o${source.currentTime}`;
  if (source instanceof HTMLImageElement) return `i${source.naturalWidth}x${source.naturalHeight}`;
  return "?";
}

/** 一个解码源的身份 = 这个片段 **+ 它此刻指向的那份代理**。
 *
 * 只按 clip.id 缓存的话,代理重转过之后旧 source 里那份失败的解析结果会一直留着 ——
 * 「重新生成代理」成功了,画面照样黑着,只有刷新整页才活过来(而刷新之所以有效,正是因为
 * 它把这些 source 全丢了)。代理的指纹一变,键就变,旧的自然被淘汰、新的重新建。 */
function sourceKey(layer: CompositorLayer): string {
  return `${layer.clip.id}::${proxyMediaKey(layer)}`;
}

/** 素材 + 它此刻那份代理的指纹:同一个键共用一份样本表与缓存;代理重转过就是新的一份。 */
function proxyMediaKey(layer: CompositorLayer): string {
  const info = (layer.asset.media_info ?? {}) as {
    proxy_key?: string;
    proxy_status?: string;
    proxy_spec_version?: number;
  };
  return `${layer.asset.id}:${info.proxy_key ?? ""}:${info.proxy_status ?? ""}:${info.proxy_spec_version ?? ""}`;
}

function wanted(layer: CompositorLayer, target: number): WantedSource {
  return { clipKey: sourceKey(layer), mediaKey: proxyMediaKey(layer), url: assetProxyUrl(layer.asset.id), target };
}

/** 扩展名是这几种的图才值得再下一遍、看它会不会动。 */
const MAY_MOVE = /\.(gif|webp|avif)$/i;

/** 取不到、解不了就当它不会动。 */
async function openMoving(assetId: string): Promise<AnimatedImage | null> {
  try {
    const answer = await fetch(assetPreviewUrl(assetId));
    return answer.ok ? await AnimatedImage.open(await answer.blob()) : null;
  } catch {
    return null;
  }
}

interface Sources {
  pool: VideoSourcePool;
  images: Map<string, HTMLImageElement>;
  moving: Map<string, AnimatedImage>;
  originals: Map<string, OriginalVideoSource>;
}

function mediaFor(
  layer: CompositorLayer,
  playhead: number,
  { pool, images, moving, originals }: Sources,
  playing: boolean,
  onReady: () => void,
): Media | null {
  const speed = layer.clip.speed || 1;
  const mediaSec = layer.clip.src_in + (playhead - layer.clip.timeline_start) * speed;
  if (layer.asset.kind === "image") {
    const frame = moving.get(layer.asset.id)?.frameNow(mediaSec, onReady);
    if (frame) return { source: frame, w: frame.displayWidth, h: frame.displayHeight };
    const img = images.get(layer.asset.id);
    if (!img || !img.complete || img.naturalWidth === 0) return null;
    return { source: img, w: img.naturalWidth, h: img.naturalHeight };
  }
  // Parked: original file first, proxy as the immediate fallback while the
  // native seek is in flight. Playing: proxy only (see OriginalVideoSource).
  if (!playing) {
    const original = originals.get(sourceKey(layer))?.frameAt(mediaSec);
    if (original) return original;
  }
  const source: ProxyVideoSource | undefined = pool.sourceFor(sourceKey(layer));
  if (!source) return null;
  const frame = source.frameAt(mediaSec);
  if (!frame) return null;
  const matted = (layer.asset.media_info as { proxy_matted?: boolean } | null)?.proxy_matted === true;
  return { source: frame, w: frame.displayWidth, h: matted ? frame.displayHeight / 2 : frame.displayHeight, matted };
}
