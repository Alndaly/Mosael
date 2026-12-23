/** preview.py 临时打包。用编辑器的暂停预览路径,不调用导出页或它的解码器。 */
import "@fontsource-variable/inter";
import "@/design/tokens.css";
import "@/app/styles.css";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import type { Asset, Track } from "@/api/client";
import { editingKeys } from "@/api/queryKeys";
import { clipEnd } from "@/domain/timeline/geometry";
import { useEditorStore } from "@/features/editor/editorStore";
import { CanvasCompositor } from "@/features/editor/playback/CanvasCompositor";
import { sceneLayersAt } from "@/features/editor/playback/sceneModel";
import { textLayers } from "@/features/editor/playback/textLayers";
import { SceneTitle } from "@/features/editor/SceneText";

const monitor = document.getElementById("monitor")!;
const root = createRoot(monitor);
const queries = new QueryClient();
queries.setQueryData(editingKeys.catalog(), { looks: {} });
const assets = new Map([["a", { id: "a", kind: "video", file_key: "source.mp4" } as Asset]]);

// 只观察真实画布最后一次合成用的原片时间戳。不能凭 currentTime 判定就绪,seek 途中它已经是目标时间。
const painted = new Map<HTMLVideoElement, number>();
const { drawImage, fillRect } = CanvasRenderingContext2D.prototype;
CanvasRenderingContext2D.prototype.fillRect = function (...args) {
  if (monitor.contains(this.canvas)) painted.clear();
  return fillRect.apply(this, args);
};
CanvasRenderingContext2D.prototype.drawImage = function (image, ...args: number[]) {
  Reflect.apply(drawImage, this, [image, ...args]);
  if (monitor.contains(this.canvas) && image instanceof HTMLVideoElement && !image.seeking) {
    let frame: VideoFrame;
    try {
      frame = new VideoFrame(image);
    } catch (error) {
      // 解码器刚切到 HAVE_CURRENT_DATA 时浏览器可能还没交出帧,等下一次实际绘制。
      if (!(error instanceof DOMException && error.name === "InvalidStateError")) throw error;
      return;
    }
    painted.set(image, frame.timestamp);
    frame.close();
  }
};

interface Sample {
  tracks: Track[];
  width: number;
  height: number;
  fps: number;
  index: number;
}

async function preview({ tracks, width, height, fps, index }: Sample) {
  // 这组素材为恒帧率、静态变换。停在帧内四分之三处,避开视频元素在边缘的时间舍入。
  const at = (index + 0.75) / fps;
  const layers = sceneLayersAt(tracks, assets, at);
  const titles = textLayers(tracks).titles.filter((clip) => clip.timeline_start <= at && at < clipEnd(clip));
  if (!layers.length) throw new Error("监视器没有画面");
  painted.clear();
  useEditorStore.setState({ playhead: at, playing: false });
  const draw = () => flushSync(() => root.render(
    <QueryClientProvider client={queries}>
      <CanvasCompositor layers={[...layers]} width={width} height={height} fps={fps} style={{ width, height }} />
      {titles.map((clip) => (
        <SceneTitle key={clip.id} clip={clip} at={at} frameWidth={width} animations={undefined} />
      ))}
    </QueryClientProvider>,
  ));
  draw();
  await document.fonts.ready;
  const sourceFrames = layers.map(({ clip }) => Math.round((clip.src_in - clip.timeline_start) * fps) + index);
  const deadline = performance.now() + 10_000;
  while (true) {
    await new Promise(requestAnimationFrame);
    const actual = Array.from(painted.values(), (pts) => Math.round(pts * fps / 1e6));
    if (actual.length === layers.length && actual.every((frame, i) => frame === sourceFrames[i])) {
      const canvas = monitor.querySelector("canvas");
      if (canvas?.width !== width || canvas.height !== height) throw new Error("预览像素尺寸不符");
      if (titles.length && !monitor.textContent?.trim()) throw new Error("预览缺少花字");
      return actual;
    }
    draw();
    if (performance.now() > deadline) {
      throw new Error(`第 ${index} 帧预览未就绪,预期原片帧 ${sourceFrames},实际 ${actual}`);
    }
  }
}
Object.assign(window, { preview });
