import React from "react";

/**
 * 胶片颗粒的预览(滤镜库的 `grain`,ADR 0117 §1):一层叠加混合的噪点,每帧换一个偏移,看起来像导出时 ffmpeg `noise` 那样在动。
 * 噪点纹理是一张 SVG feTurbulence,只生成一次;强度 0..1 → 不透明度,和导出的 0..40 噪声强度同一个量级。
 */
const NOISE = `url("data:image/svg+xml;utf8,${encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="160" height="160"><filter id="n"><feTurbulence type="fractalNoise" baseFrequency="0.9" numOctaves="2" stitchTiles="stitch"/><feColorMatrix type="saturate" values="0"/></filter><rect width="100%" height="100%" filter="url(#n)"/></svg>',
)}")`;

export function FilmGrain({ amount }: { amount: number }) {
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute inset-0 z-[2] animate-film-grain mix-blend-overlay"
      style={{ backgroundImage: NOISE, opacity: Math.min(0.6, amount * 0.6) }}
    />
  );
}
