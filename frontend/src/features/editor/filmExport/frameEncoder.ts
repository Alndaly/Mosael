/** 画布到成片。协商一次,开编时使用同一配置。只有后端指定了量化参数才直接交付成片码流。 */
export type FrameEncoding =
  | { format: "final-h264"; config: VideoEncoderConfig; quantizer: number }
  | { format: "h264"; config: VideoEncoderConfig; quantizer: null }
  | { format: "rgba" };

/** 每个像素每帧给多少比特:1080p30 约 125 Mbps,比任何一档成片都高出一截,再编一次看不出来。 */
const BITS_PER_PIXEL = 2;
/** 每隔多少帧一个关键帧。 */
const KEYFRAME_EVERY = 30;
/** 编码器里最多压几帧。 */
const MAX_QUEUED = 8;
/** 攒够这么多字节发一次。 */
const SEND_BYTES = 1024 * 1024;
/** H.264 的档位,小的在前:画幅和帧率装得下的第一个。 */
const LEVELS = ["avc1.640033", "avc1.640034"];

type Picture = { width: number; height: number; fps: number };

export async function chooseEncoding({ width, height, fps }: Picture, quantizer: number | null): Promise<FrameEncoding> {
  const modes: HardwareAcceleration[] = quantizer === null ? ["prefer-hardware", "prefer-software"] : ["prefer-hardware"];
  for (const codec of LEVELS) {
    for (const hardwareAcceleration of modes) {
      const config: VideoEncoderConfig = {
        codec, width, height, framerate: fps, latencyMode: "quality", hardwareAcceleration, avc: { format: "annexb" },
        ...(quantizer === null ? { bitrate: Math.round(width * height * fps * BITS_PER_PIXEL) } : { bitrateMode: "quantizer" }),
      };
      const answer = await VideoEncoder.isConfigSupported(config);
      if (!answer.supported) continue;
      if (quantizer === null) return { format: "h264", config, quantizer };
      if (answer.config?.bitrateMode === "quantizer") return { format: "final-h264", config, quantizer };
    }
  }
  // 不能让不同分段悄悄使用不同的质量策略。后端会统一改用常规编码。
  if (quantizer !== null) throw new Error("Hardware AVC quantizer unavailable");
  return { format: "rgba" };
}

export interface FrameSink {
  /** 画布此刻的样子是第 `index` 帧。 */
  add(index: number): Promise<void>;
  finish(): Promise<void>;
}

export function openSink(canvas: HTMLCanvasElement, fps: number, address: string, encoding: FrameEncoding): FrameSink {
  const outlet = new Outlet(address);
  return encoding.format === "rgba" ? new RawFrames(canvas, outlet) : new EncodedFrames(canvas, fps, encoding, outlet);
}

/** 按顺序发:上一批收下了才发下一批。每一批都带上发到第几帧,后端据此报进度。 */
class Outlet {
  private pending = 0;
  private sent: Promise<void> = Promise.resolve();
  private failure: unknown = null;

  constructor(private readonly address: string) {}

  send(body: BodyInit, frames: number): void {
    this.pending += 1;
    this.sent = this.sent.then(async () => {
      const answer = await fetch(this.address, { method: "POST", body, headers: { "X-Frames": String(frames) } });
      if (!answer.ok) throw new Error(`sink refused the pictures: ${answer.status}`);
    }).catch((error: unknown) => {
      this.failure ??= error;
    }).finally(() => { this.pending -= 1; });
  }

  /** 允许绘制和传输重叠。后端跟不上时先等它,不能把长片的所有 Blob 都排在内存里。 */
  async ready(): Promise<void> {
    if (this.pending >= 2) await this.sent;
    this.check();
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
  private submitted = 0;
  private failure: Error | null = null;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly fps: number,
    private readonly encoding: Exclude<FrameEncoding, { format: "rgba" }>,
    private readonly outlet: Outlet,
  ) {
    this.encoder = new VideoEncoder({
      output: (chunk, metadata) => {
        if (encoding.format === "final-h264") {
          // 后端用帧号恢复容器时钟,只接受按显示顺序输出且颜色与画布一致的码流。
          if (chunk.timestamp !== this.timestamp(this.encoded)) this.failure = new Error("Out-of-order AVC frame");
          if (this.encoded === 0 || metadata?.decoderConfig) {
            const color = metadata?.decoderConfig?.colorSpace;
            if (color?.matrix !== "bt709" || color.fullRange !== false || color.primaries !== "bt709" || color.transfer !== "iec61966-2-1") {
              this.failure = new Error("Unexpected AVC color space");
            }
          }
          if (this.failure) return;
        }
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
    this.encoder.configure(encoding.config);
  }

  private timestamp(index: number): number {
    return Math.round((index * 1_000_000) / this.fps);
  }

  async add(index: number): Promise<void> {
    await this.outlet.ready();
    if (this.failure) throw this.failure;
    const frame = new VideoFrame(this.canvas, { timestamp: this.timestamp(index), alpha: "discard" });
    const { quantizer } = this.encoding;
    try {
      this.encoder.encode(frame, {
        keyFrame: index % KEYFRAME_EVERY === 0,
        ...(quantizer === null ? {} : { avc: { quantizer } }),
      });
      this.submitted += 1;
    } finally {
      frame.close();
    }
    while (this.encoder.encodeQueueSize > MAX_QUEUED) {
      await new Promise((resolve) => this.encoder.addEventListener("dequeue", resolve, { once: true }));
    }
    if (this.failure) throw this.failure;
    this.outlet.check();
  }

  async finish(): Promise<void> {
    try {
      await this.encoder.flush();
      if (this.failure) throw this.failure;
      if (this.encoded !== this.submitted) throw new Error("Missing AVC frames");
      this.send();
      await this.outlet.drained();
    } finally {
      if (this.encoder.state !== "closed") this.encoder.close();
    }
  }

  private send(): void {
    if (!this.waiting.length) return;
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
