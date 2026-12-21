/**
 * 几条字幕轨同时有字时的那一框字:排第几道、什么时候换。
 *
 * 画面逐时刻取在场的字幕合成一框;字幕动效按 `subtitleFrames` 切出来的几段走。两条路要说同一件事,所以按段取样 ——
 * 每段的起点、中点、终点前一刻、终点,以及最前和最后之外 —— 看此刻合成出来的字是不是那一段(段外就是空)。
 */
import { describe, expect, it } from "vitest";

import type { Clip, Track } from "@/api/client";
import { clipEnd } from "@/domain/timeline/geometry";
import corpus from "@/features/editor/cases/subtitleStack.json";
import { stackedSubtitleText, subtitleFrames, textLayers } from "@/features/editor/playback/textLayers";

type Frame = { start: number; end: number; text: string };

/** 此刻画的那一框字。 */
function textAt(subtitles: Clip[], lanes: Record<string, number>, t: number): string {
  return stackedSubtitleText(
    subtitles.filter((clip) => clip.timeline_start <= t && t < clipEnd(clip)),
    lanes,
  );
}

function samples(frames: Frame[]): number[] {
  const times = frames.flatMap((frame) => [frame.start, (frame.start + frame.end) / 2, frame.end - 1e-3, frame.end]);
  return [-1, ...times, Math.max(0, ...frames.map((frame) => frame.end)) + 1];
}

describe("字幕叠放", () => {
  for (const testCase of corpus.cases) {
    it(testCase.name, () => {
      const { subtitles, subtitleLanes } = textLayers(testCase.tracks as unknown as Track[]);
      const frames: Frame[] = testCase.subtitle_frames;
      expect(subtitleLanes, testCase.why).toEqual(testCase.subtitle_lanes);
      expect(subtitleFrames(subtitles, subtitleLanes), testCase.why).toEqual(frames);
      for (const t of samples(frames)) {
        const frame = frames.find((one) => one.start <= t && t < one.end);
        expect(textAt(subtitles, subtitleLanes, t), `${testCase.why}(t = ${t})`).toBe(frame?.text ?? "");
      }
    });
  }
});
