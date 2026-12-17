import type { CanvasFrame } from "./canvasSizing";

/**
 * The original file as a **paused** high-quality still source.
 *
 * Playback must stay on the proxy: its short GOP and known-good avc/mp4 are
 * what make WebCodecs seeking deterministic. Once the playhead is parked, the
 * browser's own `<video>` decoder can seek the untouched original, which keeps
 * text and fine detail that a 1080p proxy throws away. It is deliberately not
 * used during playback — multi-track sync belongs to the audio clock, not to
 * independently buffering media elements.
 *
 * Unsupported codecs simply never become ready; callers keep painting the
 * proxy frame until then, so this is an upgrade path, never a black frame.
 */
export class OriginalVideoSource {
  private readonly element: HTMLVideoElement;
  private failed = false;
  private metadataReady = false;
  private pendingTarget: number | null = null;
  private lastSeekTarget: number | null = null;

  constructor(url: string, onFrame: () => void) {
    const video = document.createElement("video");
    // Metadata only: a paused seek fetches the needed byte range. "auto" would
    // start downloading a multi-gigabyte original just because the playhead parked.
    video.preload = "metadata";
    video.muted = true;
    video.playsInline = true;
    // No crossOrigin: Electron's file:// origin is rejected by strict CORS on
    // some shells, and preview readback is not required. A tainted canvas is
    // still valid for display; exports render on the backend.
    video.addEventListener("loadedmetadata", () => {
      this.metadataReady = true;
      if (this.pendingTarget !== null) this.seek(this.pendingTarget);
    });
    video.addEventListener("loadeddata", onFrame);
    video.addEventListener("seeked", onFrame);
    video.addEventListener("error", () => {
      this.failed = true;
    });
    video.src = url;
    video.load();
    this.element = video;
  }

  /**
   * 只在目标真的变了时改 `currentTime`。以前每次 `frameAt` 在素材还没 ready 时都写一遍
   * `currentTime = 0`:对 `preload="metadata"` 的视频,这会让浏览器每帧重新起一次同位置 seek,
   * 首帧反而迟迟出不来,监视器先黑一大段(打开剪辑页每次都能看到)。
   */
  private seek(target: number): void {
    const video = this.element;
    if (this.failed || video.seeking) return;
    if (this.lastSeekTarget !== null && Math.abs(this.lastSeekTarget - target) < 1 / 120) return;
    this.lastSeekTarget = target;
    video.currentTime = target;
  }

  /** A decoded frame at `at`, or null while the seek is still in flight. */
  frameAt(at: number): { source: CanvasImageSource; w: number; h: number } | null {
    if (this.failed) return null;
    const video = this.element;
    const target = Math.max(0, at);
    const frame = originalFrame(video, target);
    if (frame) return { source: video, w: frame.width, h: frame.height };
    // Metadata 之后才允许改 currentTime:在此之前写进去只会被浏览器忽略或触发无意义的 seek。
    // 同一个目标只 seek 一次;一帧以内的落点容差留给 originalFrame,避免 29.97fps 下来回抖。
    this.pendingTarget = target;
    if (this.metadataReady) this.seek(target);
    return null;
  }

  dispose(): void {
    this.element.pause();
    this.element.removeAttribute("src");
    this.element.load();
  }
}

/** The paused source's intrinsic frame, for tests and non-DOM callers. */
export function originalFrame(
  video: Pick<HTMLVideoElement, "readyState" | "videoWidth" | "videoHeight" | "currentTime" | "seeking">,
  at: number,
): CanvasFrame | null {
  // HAVE_CURRENT_DATA = 2. Spelled numerically so this helper also runs under
  // Node-based unit tests, where HTMLMediaElement does not exist.
  if (video.readyState < 2) return null;
  if (!(video.videoWidth > 0) || !(video.videoHeight > 0)) return null;
  if (Math.abs(video.currentTime - Math.max(0, at)) > 1 / 60) return null;
  return { width: video.videoWidth, height: video.videoHeight };
}
