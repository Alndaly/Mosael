/** 可能会动的图片格式。 */
const MAY_MOVE = /^image\/(gif|webp|avif)$/;
/** 解出来的帧最多留几张:同一张动图叠了几层、各在不同的时刻时,大家都拿得到自己那一帧。 */
const KEPT_FRAMES = 8;
/** 文件没写一帧停多久时按这么久算(微秒),和浏览器放 GIF 一样。 */
const DEFAULT_DURATION = 100_000;

/** 会动的图(GIF、动态 WebP / AVIF):按时刻取帧,放完从头再来。监视器和成片用的是同一个。 */
export class AnimatedImage {
  private readonly kept = new Map<number, VideoFrame>();
  private coming: number | null = null;

  private constructor(private readonly decoder: ImageDecoder, /** 每一帧到第几微秒为止。 */ private readonly ends: number[]) {}

  /** 不会动的图是 null。 */
  static async open(file: Blob): Promise<AnimatedImage | null> {
    if (!MAY_MOVE.test(file.type)) return null;
    const decoder = new ImageDecoder({ type: file.type, data: await file.arrayBuffer() });
    //: 有几帧要整份收完、轨道也认出来才说得准。
    await Promise.all([decoder.completed, decoder.tracks.ready]);
    const frames = decoder.tracks.selectedTrack?.frameCount ?? 0;
    if (frames < 2) {
      decoder.close();
      return null;
    }
    const ends: number[] = [];
    for (let frameIndex = 0; frameIndex < frames; frameIndex += 1) {
      const { image } = await decoder.decode({ frameIndex });
      ends.push((ends.at(-1) ?? 0) + (image.duration || DEFAULT_DURATION));
      image.close();
    }
    return new AnimatedImage(decoder, ends);
  }

  /** 第 `sec` 秒那一帧。 */
  async frameAt(sec: number): Promise<VideoFrame> {
    const index = this.indexAt(sec);
    const kept = this.kept.get(index);
    if (kept) return kept;
    const { image } = await this.decoder.decode({ frameIndex: index });
    this.keep(index, image);
    return image;
  }

  /** 手里有这一帧就给;没有先去解,解好了叫 `onReady`,这一次给最近的一帧。 */
  frameNow(sec: number, onReady: () => void): VideoFrame | null {
    const index = this.indexAt(sec);
    const kept = this.kept.get(index);
    if (kept) return kept;
    if (this.coming !== index) {
      this.coming = index;
      void this.frameAt(sec).then(onReady, () => undefined);
    }
    return [...this.kept.values()].at(-1) ?? null;
  }

  close(): void {
    for (const frame of this.kept.values()) frame.close();
    this.kept.clear();
    this.decoder.close();
  }

  private indexAt(sec: number): number {
    const at = (Math.max(0, sec) * 1e6) % this.ends[this.ends.length - 1];
    //: 时刻是浮点数,正好落在两帧交界时归后一帧。
    return Math.max(0, this.ends.findIndex((end) => at < end - 1));
  }

  private keep(index: number, frame: VideoFrame): void {
    this.kept.get(index)?.close();
    this.kept.set(index, frame);
    for (const [oldest, old] of this.kept) {
      if (this.kept.size <= KEPT_FRAMES) return;
      this.kept.delete(oldest);
      old.close();
    }
  }
}
