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

/** 一份备料共用一张样本表。合成一帧时,同一源样本只解一次,取不同样本的图层各用自己的解码器。 */
export class FilmMedia {
  private readonly reader: RangeReader;
  private readonly loaded: Promise<{ track: TrackIndex; shown: Uint32Array }>;
  private readonly drawing = new Map<number, { video: FilmVideo; frame: Promise<VideoFrame> }>();
  private available: FilmVideo[] = [];

  constructor(url: string) {
    this.reader = new RangeReader(url);
    this.loaded = readTrackIndex(this.reader, "video").then((track) => ({
      track,
      //: 按展示时间排列解码序号,免去每帧翻遍样本表找回解码位置。
      shown: Uint32Array.from(track.samples.keys()).sort((a, b) => track.samples[a].time - track.samples[b].time),
    }));
  }

  /** 同一帧里可以同时取好几个时刻。只在 finishFrame 之后才允许解码器往前走、关掉旧帧。 */
  async frameAt(sec: number): Promise<VideoFrame> {
    const { track, shown } = await this.loaded;
    const sample = lastAtOrBefore(track.samples, shown, sec);
    const shared = this.drawing.get(sample);
    if (shared) return shared.frame;

    const stamp = Math.round(track.samples[sample].time * MICRO);
    const key = keyframeBefore(track, sample);
    const at = this.available.findIndex((video) => video.reachable(stamp, key));
    const video = at >= 0 ? this.available.splice(at, 1)[0] : new FilmVideo(this.reader, track, key);
    const frame = video.frameAt(stamp);
    this.drawing.set(sample, { video, frame });
    return frame;
  }

  /** 合成完再归还解码器,顺播跨剪口也能接着用。返回是否还有解码器留给下一帧。 */
  finishFrame(): boolean {
    for (const video of this.available) video.close();
    this.available = Array.from(this.drawing.values(), ({ video }) => video);
    this.drawing.clear();
    return this.available.length > 0;
  }
}

/** 从关键帧开始的一路顺播。 */
class FilmVideo {
  private readonly decoder: VideoDecoder;
  /** 解出来的帧,按展示时间升序。 */
  private frames: VideoFrame[] = [];
  /** 上一次要的那一帧。比它早的已经还给解码器了。 */
  private position = Number.NEGATIVE_INFINITY;
  private inFlight = 0;
  private chunk: { start: number; bytes: Uint8Array } = { start: 0, bytes: new Uint8Array(0) };
  private wake: (() => void) | null = null;
  private failure: Error | null = null;

  constructor(private readonly reader: RangeReader, private readonly track: TrackIndex, private cursor: number) {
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

  /** 从现在的位置往后解就能到:不用回头,中间也没有隔着能直接跳过去的关键帧。 */
  reachable(stamp: number, key: number): boolean {
    return stamp >= this.position && key <= this.cursor;
  }

  async frameAt(stamp: number): Promise<VideoFrame> {
    this.position = stamp;
    for (;;) {
      if (this.failure) throw this.failure;
      const found = this.frames.findIndex((frame) => frame.timestamp === stamp);
      if (found >= 0) {
        for (const frame of this.frames.splice(0, found)) frame.close();
        return this.frames[0];
      }
      await this.advance(stamp);
    }
  }

  close(): void {
    for (const frame of this.frames.splice(0)) frame.close();
    if (this.decoder.state !== "closed") this.decoder.close();
  }

  /** 再喂一个样本;喂不下或喂完了就等解码器吐一帧。 */
  private async advance(stamp: number): Promise<void> {
    const { track } = this;
    //: 早于要的那一刻的帧用不上了,先还给解码器。
    while (this.frames.length > 0 && this.frames[0].timestamp < stamp) this.frames.shift()!.close();
    if (this.cursor < track.samples.length && this.frames.length < MAX_AHEAD && this.inFlight < MAX_IN_FLIGHT) {
      const sample = track.samples[this.cursor];
      const data = await this.bytesOf(sample);
      this.decoder.decode(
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
      await this.decoder.flush();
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
      this.chunk = { start: sample.offset, bytes: await this.reader.read(sample.offset, Math.max(end, sample.offset + READ_CHUNK)) };
    }
    return this.chunk.bytes.subarray(sample.offset - this.chunk.start, end - this.chunk.start);
  }
}

/** 展示时间不晚于 `sec` 的最后一帧;比第一帧还早就是第一帧。 */
function lastAtOrBefore(samples: readonly SampleRef[], shown: Uint32Array, sec: number): number {
  let low = 0;
  let high = shown.length - 1;
  while (low < high) {
    const middle = (low + high + 1) >> 1;
    if (samples[shown[middle]].time <= sec + SAME_MOMENT) low = middle;
    else high = middle - 1;
  }
  return shown[low];
}

function keyframeBefore(track: TrackIndex, sampleAt: number): number {
  let at = sampleAt;
  while (at > 0 && !track.samples[at].sync) at -= 1;
  return at;
}
