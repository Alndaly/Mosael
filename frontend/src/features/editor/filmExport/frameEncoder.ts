/**
 * 画好的画布 → 后端的 ffmpeg。发的是**中间产物**:后端收下之后按用户选的格式和画质再编一次。
 *
 * 一般发高码率的 H.264:直接传像素的话,一帧 1080p 是 8 MB,过一次浏览器的进程边界要两百多毫秒,而画这一帧只要几毫秒。
 * 这台机器的浏览器编不了 H.264、或者画幅大过它的上限(长边 4096)时才逐帧发像素:慢,但画面一样。
 */
export type FrameFormat = "h264" | "rgba";

/** 每个像素每帧给多少比特:1080p30 约 125 Mbps,比任何一档成片都高出一截,再编一次看不出来。 */
const BITS_PER_PIXEL = 2;
/** 每隔多少帧一个关键帧。 */
const KEYFRAME_EVERY = 30;
/** 编码器里最多压几帧。 */
const MAX_QUEUED = 8;
/** 攒够这么多字节发一次。 */
const SEND_BYTES = 8 * 1024 * 1024;
/** H.264 的档位,小的在前:画幅和帧率装得下的第一个。 */
const LEVELS = ["avc1.640033", "avc1.640034"];

export type Picture = { width: number; height: number; fps: number };

/** 浏览器能编的那一种配置;有硬件编码就用硬件,没有显卡的机器(服务器、虚拟机)退到软件。都不行是 null。 */
export async function h264Config({ width, height, fps }: Picture): Promise<VideoEncoderConfig | null> {
  for (const codec of LEVELS) {
    for (const hardwareAcceleration of ["prefer-hardware", "prefer-software"] as const) {
      const wanted: VideoEncoderConfig = {
        codec, width, height, framerate: fps, bitrate: Math.round(width * height * fps * BITS_PER_PIXEL),
        latencyMode: "quality", hardwareAcceleration, avc: { format: "annexb" },
      };
      if ((await VideoEncoder.isConfigSupported(wanted)).supported) return wanted;
    }
  }
  return null;
}

export interface FrameSink {
  /** 画布此刻的样子是第 `index` 帧。 */
  add(index: number): Promise<void>;
  finish(): Promise<void>;
}

export async function openSink(canvas: HTMLCanvasElement, fps: number, address: string): Promise<FrameSink> {
  const config = await h264Config({ width: canvas.width, height: canvas.height, fps });
  const outlet = new Outlet(address);
  return config ? new EncodedFrames(canvas, fps, config, outlet) : new RawFrames(canvas, outlet);
}

/** 按顺序发:上一批收下了才发下一批。每一批都带上发到第几帧,后端据此报进度。 */
class Outlet {
  private sent: Promise<void> = Promise.resolve();
  private failure: unknown = null;

  constructor(private readonly address: string) {}

  send(body: BodyInit, frames: number): void {
    this.sent = this.sent.then(async () => {
      const answer = await fetch(this.address, { method: "POST", body, headers: { "X-Frames": String(frames) } });
      if (!answer.ok) throw new Error(`sink refused the pictures: ${answer.status}`);
    }).catch((error: unknown) => {
      this.failure ??= error;
    });
  }

  /** 后端不收了(取消、编码器退出)就别再画下去。 */
  check(): void {
    if (this.failure) throw this.failure;
  }

  async drained(): Promise<void> {
    await this.sent;
    this.check();
  }
}

class EncodedFrames implements FrameSink {
  private readonly encoder: VideoEncoder;
  private waiting: Uint8Array[] = [];
  private waitingBytes = 0;
  private encoded = 0;
  private failure: Error | null = null;

  constructor(private readonly canvas: HTMLCanvasElement, private readonly fps: number, config: VideoEncoderConfig, private readonly outlet: Outlet) {
    this.encoder = new VideoEncoder({
      output: (chunk) => {
        const bytes = new Uint8Array(chunk.byteLength);
        chunk.copyTo(bytes);
        this.waiting.push(bytes);
        this.waitingBytes += bytes.byteLength;
        this.encoded += 1;
        if (this.waitingBytes >= SEND_BYTES) this.send();
      },
      error: (error) => {
        this.failure = error;
      },
    });
    this.encoder.configure(config);
  }

  async add(index: number): Promise<void> {
    const frame = new VideoFrame(this.canvas, { timestamp: Math.round((index * 1_000_000) / this.fps), alpha: "discard" });
    this.encoder.encode(frame, { keyFrame: index % KEYFRAME_EVERY === 0 });
    frame.close();
    while (this.encoder.encodeQueueSize > MAX_QUEUED) {
      await new Promise((resolve) => this.encoder.addEventListener("dequeue", resolve, { once: true }));
    }
    if (this.failure) throw this.failure;
    this.outlet.check();
  }

  async finish(): Promise<void> {
    await this.encoder.flush();
    this.send();
    await this.outlet.drained();
    this.encoder.close();
    if (this.failure) throw this.failure;
  }

  private send(): void {
    const body = new Blob(this.waiting as BlobPart[]);
    this.waiting = [];
    this.waitingBytes = 0;
    this.outlet.send(body, this.encoded);
  }
}

class RawFrames implements FrameSink {
  constructor(private readonly canvas: HTMLCanvasElement, private readonly outlet: Outlet) {}

  async add(index: number): Promise<void> {
    const { width, height } = this.canvas;
    const pixels = this.canvas.getContext("2d")!.getImageData(0, 0, width, height);
    this.outlet.send(pixels.data, index + 1);
    await this.outlet.drained();
  }

  finish(): Promise<void> {
    return this.outlet.drained();
  }
}
