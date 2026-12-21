import React from "react";

import type { Clip, TextAnimation } from "@/api/client";
import { clipProgress, sampleTransform } from "@/features/editor/keyframes";
import type { SubtitleFrame } from "@/features/editor/playback/textLayers";
import { subtitleLayout, subtitleLook, subtitlePlacementCss, type SubtitleStyle } from "@/features/editor/subtitleStyle";
import { animateTransform, glyphPhase, readAnimation, WHOLE_TEXT } from "@/features/editor/textAnimation";
import { TextLook, type TextLookProps } from "@/features/editor/TextLook";
import { emphasisVisibleText, readTextStyle, textPlacementCss } from "@/features/editor/textStyle";
import { readTransform, type Transform } from "@/features/editor/TransformOverlay";

/**
 * 画面上的字:花字和字幕。监视器和成片用的是**同一对**组件 —— 长什么样、摆在哪儿、此刻动到哪一步,都只在这里决定。
 * 点选、拖动这些只有监视器才有的,由它从外面传事件进来。
 */
type LookEvents = Omit<TextLookProps, "style" | "frameWidth" | "text" | "glyphs" | "layout" | "containerStyle">;

type Animations = TextAnimation[] | undefined;

/** 一条花字的动效计划,和动效写进关键帧之后的变换。 */
export function titleMotion(clip: Clip, animations: Animations) {
  const duration = (clip.src_out - clip.src_in) / (clip.speed || 1);
  const plan = readAnimation((clip.effects as { text_animation?: unknown } | undefined)?.text_animation, duration, animations);
  return { plan, duration, transform: animateTransform(readTransform(clip.transform), plan, duration) };
}

export function SceneTitle({ clip, at, frameWidth, animations, heldAt, ...events }: {
  clip: Clip;
  /** 时间线上的哪一刻。 */
  at: number;
  frameWidth: number;
  animations: Animations;
  /** 正被拖着:按这个变换摆,不看关键帧。 */
  heldAt?: Transform | null;
} & LookEvents) {
  const { plan, duration, transform } = React.useMemo(() => titleMotion(clip, animations), [clip, animations]);
  const text = clip.text_override ?? "";
  return (
    <TextLook
      {...events}
      style={readTextStyle((clip.effects as { text_style?: unknown } | undefined)?.text_style)}
      frameWidth={frameWidth}
      text={text}
      glyphs={glyphPhase(emphasisVisibleText(text), plan, at - clip.timeline_start, duration)}
      containerStyle={textPlacementCss(heldAt ?? sampleTransform(transform, clipProgress(clip, at)))}
    />
  );
}

export function SceneSubtitle({ text, style, at, frame, size, animations, ...events }: {
  text: string;
  style: SubtitleStyle;
  at: number;
  /** 这一框字从哪一刻到哪一刻,入场 / 出场按它算;没有动效时不用给。 */
  frame?: SubtitleFrame;
  /** 画幅(序列像素)。 */
  size: { width: number; height: number };
  animations: Animations;
} & LookEvents) {
  let glyphs = WHOLE_TEXT;
  let moving: Transform | undefined;
  if (frame) {
    const duration = frame.end - frame.start;
    const plan = readAnimation(style.animation, duration, animations);
    moving = sampleTransform(animateTransform({ scale: 1, x: 0, y: 0, rotation: 0, opacity: 1 }, plan, duration), (at - frame.start) / duration);
    glyphs = glyphPhase(emphasisVisibleText(frame.text), plan, at - frame.start, duration);
  }
  return (
    <TextLook
      {...events}
      style={subtitleLook(style)}
      frameWidth={size.width}
      text={text}
      glyphs={glyphs}
      layout={subtitleLayout(size.width)}
      containerStyle={subtitlePlacementCss(style, size, moving)}
    />
  );
}
