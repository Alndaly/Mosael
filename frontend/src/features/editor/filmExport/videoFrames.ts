import { RangeReader, readTrackIndex, type SampleRef, type TrackIndex } from "@/features/editor/playback/mp4Index";

/**
 * 导出用的视频解码:**要哪一刻就等到哪一刻**,从不拿「最接近的一帧」凑数。
 *
 * 预览的 ProxyVideoSource 反过来:跟着播放头跑,没解出来就先画手里那张。两者共用样本表(mp4Index);这里多认 B 帧
 * (导出解的是原片,解码顺序和展示顺序不同)。
 */
const MICRO = 1_000_000;
/** 一次读这么多字节的样本数据。 */
const READ_CHUNK = 4 * 1024 * 1024;
/** 解出来还没用上的帧最多攒几张:硬件解码器的画面池只有十几张,攒满了它就停着等。 */
const MAX_AHEAD = 6;
/** 喂进去还没出来的最多几个:比 B 帧重排要的多,不然解码器在等下一帧、我们在等它。 */
const MAX_IN_FLIGHT = 20;
/** 时刻和帧的展示时间差这么点以内算同一刻。 */
const SAME_MOMENT = 1e-3;

/** 一份素材:样本表只读一次,几个片段共用。 */
export class FilmMedia {
  private readonly reader: RangeReader;
  private readonly loaded: Promise<{ track: TrackIndex; shown: SampleRef[] }>;

  constructor(url: string) {
    this.reader = new RangeReader(url);
    this.loaded = readTrackIndex(this.reader, "video").then((track) => ({
      track,
      shown: [...track.samples].sort((a, b) => a.time - b.time),
    }));
  }

  index(): Promise<{ track: TrackIndex; shown: SampleRef[] }> {
    return this.loaded;
  }

  read(start: number, end: number): Promise<Uint8Array> {
    return this.reader.read(start, end);
  }
}

/** 一个片段一个解码器。 */
export class FilmVideo {
  private decoder: VideoDecoder | null = null;
  /** 解出来的帧,按展示时间升序。 */
  private frames: VideoFrame[] = [];
  private cursor = 0;
  /** 上一次要的那一帧。比它早的已经还给解码器了。 */
  private position = Number.NEGATIVE_INFINITY;
  private inFlight = 0;
  private chunk: { start: number; bytes: Uint8Array } = { start: 0, bytes: new Uint8Array(0) };
  private wake: (() => void) | null = null;
  private failure: Error | null = null;

  constructor(private readonly media: FilmMedia) {}

  /** 素材第 `sec` 秒显示着的那一帧。 */
  async frameAt(sec: number): Promise<VideoFrame> {
    const { track, shown } = await this.media.index();
    const wanted = shown[lastAtOrBefore(shown, sec)];
    const stamp = Math.round(wanted.time * MICRO);
    const sampleAt = track.samples.indexOf(wanted);
    if (!this.decoder || !this.reachable(track, sampleAt, stamp)) this.seek(track, sampleAt);
    this.position = stamp;
    for (;;) {
      if (this.failure) throw this.failure;
      const found = this.frames.findIndex((frame) => frame.timestamp === stamp);
      if (found >= 0) {
        for (const frame of this.frames.splice(0, found)) frame.close();
        return this.frames[0];
      }
      await this.advance(track, stamp);
    }
  }

  close(): void {
    for (const frame of this.frames.splice(0)) frame.close();
    if (this.decoder && this.decoder.state !== "closed") this.decoder.close();
    this.decoder = null;
  }

  /** 从现在的位置往后解就能到:不用回头,中间也没有隔着能直接跳过去的关键帧。 */
  private reachable(track: TrackIndex, sampleAt: number, stamp: number): boolean {
    return stamp >= this.position && keyframeBefore(track, sampleAt) <= this.cursor;
  }

  private seek(track: TrackIndex, sampleAt: number): void {
    this.close();
    this.inFlight = 0;
    this.cursor = keyframeBefore(track, sampleAt);
    this.decoder = new VideoDecoder({
      output: (frame) => {
        this.inFlight -= 1;
        this.frames.push(frame);
        this.wake?.();
      },
      error: (error) => {
        this.failure = error;
        this.wake?.();
      },
    });
    this.decoder.configure({
      codec: track.codec, codedWidth: track.width, codedHeight: track.height, description: track.description,
    });
  }

  /** 再喂一个样本;喂不下或喂完了就等解码器吐一帧。 */
  private async advance(track: TrackIndex, stamp: number): Promise<void> {
    //: 早于要的那一刻的帧用不上了,先还给解码器。
    while (this.frames.length > 0 && this.frames[0].timestamp < stamp) this.frames.shift()!.close();
    if (this.cursor < track.samples.length && this.frames.length < MAX_AHEAD && this.inFlight < MAX_IN_FLIGHT) {
      const sample = track.samples[this.cursor];
      const data = await this.bytesOf(sample);
      this.decoder!.decode(
        new EncodedVideoChunk({
          type: sample.sync ? "key" : "delta",
          timestamp: Math.round(sample.time * MICRO),
          duration: Math.round(sample.duration * MICRO),
          data,
        }),
      );
      this.cursor += 1;
      this.inFlight += 1;
      return;
    }
    if (this.cursor >= track.samples.length) {
      await this.decoder!.flush();
      return;
    }
    await new Promise<void>((resolve) => {
      this.wake = resolve;
    });
    this.wake = null;
  }

  private async bytesOf(sample: SampleRef): Promise<Uint8Array> {
    const end = sample.offset + sample.size;
    const { start, bytes } = this.chunk;
    if (sample.offset < start || end > start + bytes.byteLength) {
      this.chunk = { start: sample.offset, bytes: await this.media.read(sample.offset, Math.max(end, sample.offset + READ_CHUNK)) };
    }
    return this.chunk.bytes.subarray(sample.offset - this.chunk.start, end - this.chunk.start);
  }
}

/** 展示时间不晚于 `sec` 的最后一帧;比第一帧还早就是第一帧。 */
function lastAtOrBefore(shown: readonly SampleRef[], sec: number): number {
  let low = 0;
  let high = shown.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (shown[middle].time <= sec + SAME_MOMENT) low = middle;
    else high = middle - 1;
  }
  return low;
}

function keyframeBefore(track: TrackIndex, sampleAt: number): number {
  let at = sampleAt;
  while (at > 0 && !track.samples[at].sync) at -= 1;
  return at;
}
