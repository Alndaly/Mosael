import React from "react";
import { Maximize2, Music, Pause, Play, Volume2, VolumeX } from "lucide-react";

import { assetFileUrl, fetchWaveform } from "@/api/client";
import { useI18n } from "@/app/preferences";
import { IconButton } from "@/components/ui/icon-button";
import { cn } from "@/lib/utils";

/**
 * 媒体播放的共用机件与音频条 —— 画板、智能体工具结果、素材预览共用一份。
 *
 * **不用原生 controls。** 浏览器自带的那条控件是各家各的样子(Chrome 一套、Safari 又一套),
 * 配色和圆角都不吃主题,深色界面里会突然压进来一条亮条;而且它占掉的高度是浏览器说了算的,
 * 调用方算好的布局会被它挤变形。
 *
 * 视频和音频要的是同一件事(播/停、走到哪儿、多长、静音),所以播放状态和进度条只写一遍:
 * 抄成两份的话,改一处进度条的手感只会改好其中一个。
 *
 * 交互上只有一条规矩,而且它比看起来容易犯错(这条在画板播放器上连着犯过三次):
 *
 * **nodrag 只能挂在真的要吞掉拖动的控件上 —— 也就是进度条(Scrubber 自己内部写死)。**
 * 按钮不需要 nodrag(点一下不是拖动,React Flow 要有位移才开始拖);铺满节点的容器更不要,
 * 挂上就等于整块拖不动。
 */
export function mediaClock(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const whole = Math.floor(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}

/**
 * 播放状态。视频和音频都是 HTMLMediaElement —— 这一层不关心它有没有画面。
 *
 * `muted`:一开始就静音(元素上挂着 `muted` 的,如模型库里循环的预览视频)—— 状态和元素一致,静音键的图标才对。
 * `endAt`:只放到第几秒(笔记引用的那一段):走到那儿就停。
 */
export function usePlayback(
  ref: React.RefObject<HTMLMediaElement | null>,
  { muted: startMuted = false, endAt = null }: { muted?: boolean; endAt?: number | null } = {},
) {
  const [playing, setPlaying] = React.useState(false);
  const [muted, setMuted] = React.useState(startMuted);
  const [at, setAt] = React.useState(0);
  const [total, setTotal] = React.useState(0);
  const [error, setError] = React.useState(false);

  const toggle = React.useCallback(() => {
    const media = ref.current;
    if (!media) return;
    if (media.paused) {
      setError(false);
      void Promise.resolve(media.play()).catch(() => setError(true));
    }
    else media.pause();
  }, [ref]);

  const toggleMute = React.useCallback(() => {
    const media = ref.current;
    if (!media) return;
    media.muted = !media.muted;
    setMuted(media.muted);
  }, [ref]);

  //: 绑在元素上的那几个回调 —— 一起交出去,免得两处各绑一半。
  const bind = {
    onPlay: () => setPlaying(true),
    onPause: () => setPlaying(false),
    onEnded: () => setPlaying(false),
    onError: () => setError(true),
    onVolumeChange: () => setMuted(Boolean(ref.current?.muted)),
    onTimeUpdate: (event: React.SyntheticEvent<HTMLMediaElement>) => {
      const media = event.currentTarget;
      setAt(media.currentTime);
      if (endAt !== null && media.currentTime >= endAt && !media.paused) media.pause();
    },
  };

  return { playing, muted, at, total, error, setTotal, toggle, toggleMute, bind };
}

/**
 * 拖进度条时滑块跟手:拖动中显示**指针**的位置,不显示画面的位置。
 *
 * 进度条的值平时来自播放器的 timeupdate。拖动时每一下都在跳转,而画面要等跳转落地才更新,
 * 条如果仍然只跟着画面走,就会被一次次拽回旧位置 —— 看起来就是「拖不动、一顿一顿」。
 *
 * 松手后**等最后一次跳转落地**(seeked,规范保证它之前先发 timeupdate)才把条交还给画面;
 * 松手就交还的话,条会先弹回画面停着的旧位置再跳过去。跳转本身每一下都照常发,不做合并。
 */
export function useScrub(media: React.RefObject<HTMLMediaElement | null>, at: number) {
  const [dragAt, setDragAt] = React.useState<number | null>(null);
  const scrub = React.useCallback((time: number) => {
    setDragAt(time);
    if (media.current) media.current.currentTime = time;
  }, [media]);
  const release = React.useCallback(() => {
    const element = media.current;
    const settle = () => {
      if (element?.seeking) {
        element.addEventListener("seeked", settle, { once: true });
        return;
      }
      setDragAt(null);
    };
    settle();
  }, [media]);
  return { shown: dragAt ?? at, scrub, release };
}

/**
 * 进度条。按下就跟手,松开才停。
 *
 * **用指针捕获而不是只听 pointerdown** —— 不捕获的话,拖着拖着划出条外就断了,而进度条
 * 只有几个像素高,划出去是常态。
 */
export function Scrubber({
  //: 叫 media 不叫 ref:React 19 里 ref 是函数组件的**保留 prop**(指向这个组件),
  //: 而这里传的是「被控制的那个媒体元素」—— 同名会把两件事混成一件。
  media,
  at,
  total,
  className,
  trackClassName,
}: {
  media: React.RefObject<HTMLMediaElement | null>;
  at: number;
  total: number;
  className?: string;
  trackClassName?: string;
}) {
  const t = useI18n();
  const { shown, scrub, release } = useScrub(media, at);
  const seek = (event: React.PointerEvent<HTMLDivElement>) => {
    const element = media.current;
    const box = event.currentTarget.getBoundingClientRect();
    if (!element || box.width <= 0 || !Number.isFinite(element.duration)) return;
    const ratio = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    scrub(ratio * element.duration);
  };

  return (
    <div
      role="slider"
      aria-label={t("mediaSeek")}
      aria-valuemin={0}
      aria-valuemax={Number.isFinite(total) ? total : 0}
      aria-valuenow={shown}
      tabIndex={0}
      onKeyDown={(event) => {
        const element = media.current;
        if (!element || !Number.isFinite(element.duration)) return;
        const value = event.key === "Home" ? 0 : event.key === "End" ? element.duration
          : event.key === "ArrowRight" ? element.currentTime + 5 : event.key === "ArrowLeft" ? element.currentTime - 5 : null;
        if (value === null) return;
        event.preventDefault();
        event.stopPropagation();
        element.currentTime = Math.max(0, Math.min(element.duration, value));
      }}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        seek(event);
      }}
      onPointerMove={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) seek(event);
      }}
      onPointerUp={(event) => {
        event.currentTarget.releasePointerCapture(event.pointerId);
        release();
      }}
      onPointerCancel={release}
      className={cn("nodrag nopan group/bar cursor-pointer rounded-sm py-1.5 focus-visible:outline-2 focus-visible:outline-ring", className)}
    >
      <div className={cn("h-0.5 w-full rounded-full transition-all group-hover/bar:h-1", trackClassName)}>
        <div
          className="h-full rounded-full bg-current"
          style={{ width: `${total > 0 ? Math.min(100, (shown / total) * 100) : 0}%` }}
        />
      </div>
    </div>
  );
}

/**
 * 一段音频的波形:后端在登记素材时算好的峰值(`/assets/{id}/waveform`,见 media/waveform),抽成 `bars` 根、按最高那根归一。
 * 取不到(没有音轨、还没算、404)就是空数组 —— 波形只是看的,取不到不该挡住播放。素材预览、AI 工作台的音频结果共用。
 */
export function useWaveformPeaks(assetId: string | undefined, bars: number): number[] {
  const [peaks, setPeaks] = React.useState<number[]>([]);
  React.useEffect(() => {
    setPeaks([]);
    if (!assetId) return;
    let active = true;
    void fetchWaveform(assetId).then((wave) => {
      if (!active || !wave.peaks.length) return;
      const step = Math.max(1, Math.ceil(wave.peaks.length / bars));
      const sampled: number[] = [];
      for (let i = 0; i < wave.peaks.length; i += step) {
        sampled.push(Math.max(...wave.peaks.slice(i, i + step).map((value) => Math.abs(value))));
      }
      const max = Math.max(...sampled, .001);
      setPeaks(sampled.map((value) => value / max));
    }).catch(() => { /* A missing waveform must not prevent playback. */ });
    return () => { active = false; };
  }, [assetId, bars]);
  return peaks;
}

/**
 * 波形当进度条:一排竖条,放过的那一截着主色、没放到的淡着;按下就跳、拖着跟手(和 Scrubber 同一套跟手与键盘)。
 * 还没有波形(`peaks` 空)时退回那条细进度条 —— 高度由调用方定,两种样子占同一块地方,波形到了版面不跳。
 */
export function WaveformScrubber({
  media,
  peaks,
  at,
  total,
  className,
}: {
  media: React.RefObject<HTMLMediaElement | null>;
  peaks: number[];
  at: number;
  total: number;
  className?: string;
}) {
  const t = useI18n();
  const { shown, scrub, release } = useScrub(media, at);
  if (peaks.length === 0) {
    return (
      <div className={cn("flex items-center", className)}>
        <Scrubber media={media} at={at} total={total} className="w-full text-primary" trackClassName="bg-border-strong" />
      </div>
    );
  }
  const played = total > 0 ? Math.min(1, shown / total) : 0;
  const seek = (event: React.PointerEvent<HTMLDivElement>) => {
    const element = media.current;
    const box = event.currentTarget.getBoundingClientRect();
    if (!element || box.width <= 0 || !Number.isFinite(element.duration)) return;
    scrub(Math.min(1, Math.max(0, (event.clientX - box.left) / box.width)) * element.duration);
  };
  return (
    <div
      role="slider"
      aria-label={t("mediaSeek")}
      aria-valuemin={0}
      aria-valuemax={Number.isFinite(total) ? total : 0}
      aria-valuenow={shown}
      tabIndex={0}
      data-waveform=""
      onKeyDown={(event) => {
        const element = media.current;
        if (!element || !Number.isFinite(element.duration)) return;
        const value = event.key === "Home" ? 0 : event.key === "End" ? element.duration
          : event.key === "ArrowRight" ? element.currentTime + 5 : event.key === "ArrowLeft" ? element.currentTime - 5 : null;
        if (value === null) return;
        event.preventDefault();
        event.stopPropagation();
        element.currentTime = Math.max(0, Math.min(element.duration, value));
      }}
      onPointerDown={(event) => {
        event.currentTarget.setPointerCapture(event.pointerId);
        seek(event);
      }}
      onPointerMove={(event) => {
        if (event.currentTarget.hasPointerCapture(event.pointerId)) seek(event);
      }}
      onPointerUp={(event) => {
        event.currentTarget.releasePointerCapture(event.pointerId);
        release();
      }}
      onPointerCancel={release}
      className={cn("nodrag nopan cursor-pointer rounded-sm focus-visible:outline-2 focus-visible:outline-ring", className)}
    >
      <svg viewBox={`0 0 ${peaks.length * 4} 32`} preserveAspectRatio="none" className="block h-full w-full" aria-hidden>
        {peaks.map((peak, index) => {
          const height = Math.max(2, peak * 30);
          return (
            <rect
              key={index}
              x={index * 4}
              y={16 - height / 2}
              width={2.4}
              height={height}
              rx={1.2}
              className={index / peaks.length < played ? "fill-primary" : "fill-muted-foreground opacity-35"}
            />
          );
        })}
      </svg>
    </div>
  );
}

/**
 * 视频播放器:画面 + 悬停才出现的控件条 + 没在播时压一枚大播放键。
 *
 * 画板节点、大图灯箱、智能体工具结果共用这一副面孔 —— 原生 controls 各家各样、
 * 不吃主题,深色界面里会压进来一条亮条(音频条那里同理)。
 *
 * 两条交互规矩(都在画板上真实踩过):
 * - **不挂 nodrag/nowheel/nopan 在画面或整条控件带上** —— 挂上去节点就拖不动、滚轮就卡住;
 *   进度条的 nodrag 写在 Scrubber 自己内部,按钮点一下不是拖动。
 * - 藏起来的控件条**连 pointer-events 一起收掉**,别只靠 opacity —— 透明不等于不吃事件。
 */
export function VideoPlayer({
  assetId,
  assetSrc,
  autoPlay,
  className,
  onNaturalSize,
  onExpand,
  compact = false,
  startAt,
  endAt,
  poster,
  loop,
  muted: startMuted,
  label,
  onError,
  onPlaybackChange,
}: {
  /** 按素材 id 取带令牌的地址。 */
  assetId?: string;
  /** 手上已经是一个地址时直接给。**两者给一个就行。** */
  assetSrc?: string;
  autoPlay?: boolean;
  className?: string;
  onExpand?: () => void;
  compact?: boolean;
  /** 画面的自然尺寸 —— 调用方(如画板节点)拿它校正自己的宽高比。 */
  onNaturalSize?: (width: number, height: number) => void;
  /** 挂上来就从第几秒开始。给「卸掉又挂回来」的调用方(画板离屏卸载)接上进度,不是跳回开头。 */
  startAt?: number;
  /** 只放到第几秒(笔记引用的那一段)。 */
  endAt?: number | null;
  /** 还没放时的那一帧(模型库的预览视频用缩略图)。 */
  poster?: string;
  loop?: boolean;
  /** 一开始就静音。 */
  muted?: boolean;
  /** 读屏念的名字(画面本身没有字)。 */
  label?: string;
  /** 放不出来(地址失效、格式不认):调用方换成别的样子。 */
  onError?: () => void;
  /** 播放状态与进度变化时报一声。调用方据此决定卸不卸、以及下次从哪儿接着放。 */
  onPlaybackChange?: (state: { playing: boolean; at: number }) => void;
}) {
  const t = useI18n();
  const ref = React.useRef<HTMLVideoElement | null>(null);
  const { playing, muted, at, total, setTotal, toggle, toggleMute, bind } = usePlayback(ref, { muted: startMuted, endAt });
  const src = assetSrc ?? assetFileUrl(assetId ?? "");

  //: **卸掉就该闭嘴。** 把 <video> 从 DOM 里摘掉,浏览器不保证立刻停 —— 元素还可能被留着继续解码。
  //: 灯箱翻页 / 关掉时旧播放器就是这么被换下去的;不在这里 pause + 摘源,后台会留一路声音。
  //: 元素由挂载后的 effect 闭包抓着(那时 ref 一定已经接上),不依赖卸载时的 ref.current(可能已是 null)。
  React.useEffect(() => {
    const media = ref.current;
    if (!media) return;
    //: StrictMode 的「挂 → 卸 → 挂」会把 effect 重跑一遍:卸的那一次摘了 src,挂回来要补上。
    if (media.getAttribute("src") !== src) media.setAttribute("src", src);
    return () => {
      media.pause();
      media.removeAttribute("src");
    };
  }, [ref, src]);

  //: 报给调用方,不自己存 —— 谁关心谁留着。effect 而不是在回调里直接叫,是因为 at/playing
  //: 是 usePlayback 的状态:在它更新之前叫,报出去的是上一拍的数。
  React.useEffect(() => {
    onPlaybackChange?.({ playing, at });
  }, [playing, at, onPlaybackChange]);

  return (
    <div className={cn("group/player relative h-full w-full overflow-hidden bg-black", className)}>
      <video
        ref={ref}
        src={src}
        preload="metadata"
        autoPlay={autoPlay}
        poster={poster}
        loop={loop}
        muted={startMuted}
        aria-label={label}
        playsInline
        //: **这里不挂 nodrag** —— 视频铺满整个容器,挂上去就等于整块都拖不动。
        className="h-full w-full object-contain"
        onClick={toggle}
        onLoadedMetadata={(event) => {
          const video = event.currentTarget;
          setTotal(video.duration);
          // 接上上次播到的位置。必须等到这里 —— 元数据回来之前 duration 是 NaN,
          // 而给 currentTime 赋一个超出时长的值,浏览器直接忽略。
          if (startAt && Number.isFinite(video.duration) && startAt < video.duration) {
            video.currentTime = startAt;
          }
          if (video.videoWidth && video.videoHeight) onNaturalSize?.(video.videoWidth, video.videoHeight);
        }}
        {...bind}
        onError={() => {
          bind.onError();
          onError?.();
        }}
      />

      {/* 没在播时压一个大的播放键 —— 一块静止的画面本身看不出它是段视频。 */}
      {!playing && (
        <IconButton
          unstyled
          label={t("boardPlay")}
          onClick={toggle}
          className="absolute inset-0 grid cursor-pointer place-items-center bg-black/10 transition-colors hover:bg-black/20"
        >
          <span className="grid h-9 w-9 place-items-center rounded-full bg-black/55 text-white backdrop-blur">
            <Play size={15} className="translate-x-px" fill="currentColor" />
          </span>
        </IconButton>
      )}

      {/* 控件条悬停才出现;藏起来时连指针事件一起收掉(透明不等于不吃事件)。 */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 translate-y-full bg-gradient-to-t from-black/80 via-black/65 via-65% to-transparent px-2 pb-1.5 pt-4 text-white opacity-0 transition-[opacity,transform] duration-160 group-hover/player:pointer-events-auto group-hover/player:translate-y-0 group-hover/player:opacity-100 group-focus-within/player:pointer-events-auto group-focus-within/player:translate-y-0 group-focus-within/player:opacity-100">
        <Scrubber media={ref} at={at} total={total} className="mb-0.5" trackClassName="bg-white/30" />
        <div className="flex items-center gap-1.5">
          <IconButton unstyled label={t(playing ? "boardPause" : "boardPlay")} onClick={toggle} className="grid size-6 shrink-0 cursor-pointer place-items-center rounded-md opacity-90 hover:bg-white/10 hover:opacity-100">
            {playing ? <Pause size={13} fill="currentColor" /> : <Play size={13} fill="currentColor" />}
          </IconButton>
          <span className="text-ui-2xs tabular-nums">
            {compact ? mediaClock(total) : `${mediaClock(at)} / ${mediaClock(total)}`}
          </span>
          <IconButton unstyled label={t(muted ? "boardUnmute" : "boardMute")} onClick={toggleMute} className="ml-auto grid size-6 shrink-0 cursor-pointer place-items-center rounded-md opacity-90 hover:bg-white/10 hover:opacity-100">
            {muted ? <VolumeX size={13} /> : <Volume2 size={13} />}
          </IconButton>
          <IconButton unstyled label={t("boardFullscreen")} onClick={() => onExpand ? onExpand() : void ref.current?.requestFullscreen?.()} className="grid size-6 shrink-0 cursor-pointer place-items-center rounded-md opacity-90 hover:bg-white/10 hover:opacity-100">
            <Maximize2 size={13} />
          </IconButton>
        </div>
      </div>
    </div>
  );
}

/**
 * 音频条:摊平成一条 —— 播放键、进度、时长、静音。
 *
 * 和视频不同,音频的**控件一直在**:一段音频除了这条控件之外没有别的可看,藏起来等于
 * 那里什么都没有。画板节点、智能体工具结果、素材预览三处共用这一副面孔。
 */
export function AudioPlayerBar({
  src,
  className,
  showIcon = true,
  autoPlay = false,
  preload = "metadata",
  startAt,
  endAt,
}: {
  src: string;
  className?: string;
  showIcon?: boolean;
  autoPlay?: boolean;
  /** 一列里摆了十几条的(最近生成的朗读、任务结果)用 `none`:点了才去取,不为了显示时长一次拉十几个文件。 */
  preload?: "metadata" | "none";
  /** 只放一段(笔记引用的那一段):从第几秒开始、到第几秒停。 */
  startAt?: number;
  endAt?: number | null;
}) {
  const t = useI18n();
  const ref = React.useRef<HTMLAudioElement | null>(null);
  const { playing, muted, at, total, setTotal, toggle, toggleMute, bind } = usePlayback(ref, { endAt });

  return (
    <div className={cn("flex h-full w-full items-center gap-2 px-3 text-muted-foreground", className)}>
      <audio
        ref={ref}
        src={src}
        autoPlay={autoPlay}
        preload={preload}
        className="hidden"
        onLoadedMetadata={(event) => {
          const audio = event.currentTarget;
          setTotal(audio.duration);
          if (startAt && Number.isFinite(audio.duration) && startAt < audio.duration) audio.currentTime = startAt;
        }}
        {...bind}
      />
      <IconButton
        unstyled
        label={t(playing ? "boardPause" : "boardPlay")}
        onClick={toggle}
        className="grid h-7 w-7 shrink-0 cursor-pointer place-items-center rounded-full bg-action text-action-foreground transition-opacity hover:opacity-90"
      >
        {playing ? <Pause size={12} fill="currentColor" /> : <Play size={12} className="translate-x-px" fill="currentColor" />}
      </IconButton>
      {/* 卡片式布局(调用方在上面已经摆了一枚大音符)可以把它关掉,免得一枚条里两枚图标。 */}
      {showIcon && <Music size={13} className="shrink-0 opacity-60" />}
      <Scrubber media={ref} at={at} total={total} className="min-w-0 flex-1 text-primary" trackClassName="bg-border-strong" />
      <span className="shrink-0 text-ui-2xs tabular-nums">
        {mediaClock(at)} / {mediaClock(total)}
      </span>
      <IconButton unstyled label={t(muted ? "boardUnmute" : "boardMute")} onClick={toggleMute} className="shrink-0 cursor-pointer hover:text-foreground">
        {muted ? <VolumeX size={13} /> : <Volume2 size={13} />}
      </IconButton>
    </div>
  );
}
