import { TABLE_SIZE } from "@/features/editor/grade/pictureGrade";

/** 一个盖满画布的三角形;uv 的原点在画面左上角。 */
export const VERTEX_SHADER = `#version 300 es
out vec2 uv;
void main() {
  vec2 corner = vec2(gl_VertexID & 1, gl_VertexID >> 1) * 2.0;
  uv = vec2(corner.x, 1.0 - corner.y);
  gl_Position = vec4(corner * 2.0 - 1.0, 0.0, 1.0);
}`;

/**
 * 整套调色,一遍画完。顺序:锐化 → 滤镜那一级(+ 颗粒)→ 片段自己的滑杆 → LUT。一级里面的顺序:对比 / 亮度 / 饱和 / 伽马 →
 * 影调曲线 → 色相 → 色温 → 自然饱和 → 色调 → 暗角 → 曲线。
 */
export const FRAGMENT_SHADER = `#version 300 es
precision highp float;
precision highp sampler3D;

struct Stage {
  float contrast, brightness, saturation, gamma;
  vec2 hue;
  vec3 warmth;
  float vibrance, tint, vignette;
};

uniform sampler2D picture;
uniform sampler2D tables;
uniform sampler3D lut;
uniform float lutSize;
uniform vec3 lutMin, lutMax;
uniform Stage look, manual;
uniform float sharpen, grain;
// 画面在画幅里铺成多大(序列像素),暗角从中心到最暗处多远,第几帧。
uniform vec2 laidOut;
uniform float vignetteReach;
uniform uint frame;
// 画面是上下两半:上半是乘过透明度的颜色,下半是透明度。
uniform bool matted;

in vec2 uv;
out vec4 color;

const vec3 LUMA = vec3(0.2126, 0.7152, 0.0722);
const float BLACK = 16.0 / 255.0;
const float SPAN = 219.0 / 255.0;

vec3 clamped(vec3 rgb) { return clamp(rgb, 0.0, 1.0); }

// 取样不越过中线:颜色和透明度各采各的那一半。压缩会让全透、全不透差上一两级,两头各收一点。
vec4 pictureAt(vec2 at) {
  if (!matted) return texture(picture, at);
  float edge = 0.5 / float(textureSize(picture, 0).y);
  float y = clamp(at.y, 0.0, 1.0) * 0.5;
  float alpha = clamp((texture(picture, vec2(at.x, 0.5 + max(y, edge))).g - 0.016) / 0.968, 0.0, 1.0);
  vec3 rgb = texture(picture, vec2(at.x, min(y, 0.5 - edge))).rgb;
  return vec4(alpha > 0.0 ? clamped(rgb / alpha) : vec3(0.0), alpha);
}

// 亮度、色差各自加减乘,再合回来。亮度按视频的黑白位置(16 到 235)算:对比度绕着那里的中灰转,伽马也按它弯。
vec3 exposed(vec3 rgb, Stage stage) {
  float y = dot(rgb, LUMA);
  float level = stage.contrast * (BLACK + SPAN * y - 0.5) + 0.5 + stage.brightness;
  level = pow(clamp(level, 0.0, 1.0), 1.0 / stage.gamma);
  return clamped((level - BLACK) / SPAN + (rgb - y) * stage.saturation);
}

vec3 curved(vec3 rgb, int row) {
  vec3 at = rgb * ${(TABLE_SIZE - 1).toFixed(1)};
  ivec3 low = ivec3(at);
  ivec3 high = min(low + 1, ${TABLE_SIZE - 1});
  vec3 from = vec3(texelFetch(tables, ivec2(low.r, row), 0).r, texelFetch(tables, ivec2(low.g, row), 0).g, texelFetch(tables, ivec2(low.b, row), 0).b);
  vec3 to = vec3(texelFetch(tables, ivec2(high.r, row), 0).r, texelFetch(tables, ivec2(high.g, row), 0).g, texelFetch(tables, ivec2(high.b, row), 0).b);
  return mix(from, to, fract(at));
}

// 在色差平面上转一个角度,亮度不动。
vec3 turned(vec3 rgb, vec2 angle) {
  float y = dot(rgb, LUMA);
  vec2 chroma = vec2((rgb.b - y) / 1.8556, (rgb.r - y) / 1.5748);
  chroma = vec2(angle.x * chroma.x - angle.y * chroma.y, angle.y * chroma.x + angle.x * chroma.y);
  float r = y + 1.5748 * chroma.y;
  float b = y + 1.8556 * chroma.x;
  return clamped(vec3(r, (y - LUMA.r * r - LUMA.b * b) / LUMA.g, b));
}

// 越灰的地方动得越多,已经很艳的少动。
vec3 vibrant(vec3 rgb, float amount) {
  float spread = max(rgb.r, max(rgb.g, rgb.b)) - min(rgb.r, min(rgb.g, rgb.b));
  return clamped(mix(vec3(dot(rgb, LUMA)), rgb, 1.0 + amount * (1.0 - spread)));
}

// 绿色和品红之间挪,明度不动;主要动暗部到中灰,亮处不碰。
vec3 tinted(vec3 rgb, float amount) {
  float level = max(rgb.r, max(rgb.g, rgb.b)) + min(rgb.r, min(rgb.g, rgb.b));
  float weight = clamp((level - 0.333) * 4.0 + 0.5, 0.0, 1.0) * clamp((0.667 - level) * 4.0 + 0.5, 0.0, 1.0) * 0.7;
  vec3 moved = clamped(rgb + vec3(0.0, amount * weight, 0.0));
  float now = max(moved.r, max(moved.g, moved.b)) + min(moved.r, min(moved.g, moved.b));
  return clamped(moved + (level - now) * 0.5);
}

float vignetted(float angle) {
  float away = length((uv - 0.5) * laidOut) / vignetteReach;
  return pow(cos(angle * min(away, 1.0)), 4.0);
}

vec3 staged(vec3 rgb, Stage stage, int row) {
  rgb = exposed(rgb, stage);
  rgb = curved(rgb, row);
  if (stage.hue.y != 0.0 || stage.hue.x < 0.0) rgb = turned(rgb, stage.hue);
  rgb = clamped(rgb * stage.warmth);
  if (stage.vibrance != 0.0) rgb = vibrant(rgb, stage.vibrance);
  if (stage.tint != 0.0) rgb = tinted(rgb, stage.tint);
  if (stage.vignette > 0.0) rgb *= vignetted(stage.vignette);
  return curved(rgb, row + 1);
}

// 邻近 5×5 的平滑和自己的亮度差,放大了加回去。一步是画幅上的一个像素,和素材有多少像素无关。
float detail() {
  vec2 near = 1.2 / laidOut;
  float smoothed = 0.0;
  for (int x = -1; x <= 1; x++) {
    for (int y = -1; y <= 1; y++) {
      float weight = (x == 0 ? 0.375 : 0.3125) * (y == 0 ? 0.375 : 0.3125);
      smoothed += weight * dot(pictureAt(uv + vec2(x, y) * near).rgb, LUMA);
    }
  }
  return dot(pictureAt(uv).rgb, LUMA) - smoothed;
}

// 同一帧、同一个位置永远是同一个数(PCG)。
float noise() {
  uvec3 v = uvec3(uvec2(uv * laidOut), frame) * 1664525u + 1013904223u;
  v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
  v ^= v >> 16u;
  v.x += v.y * v.z; v.y += v.z * v.x; v.z += v.x * v.y;
  return float(v.x) / 4294967295.0 - 0.5;
}

// 四面体插值:一格立方体按三个小数的大小顺序切成六块。
vec3 looked(vec3 rgb) {
  vec3 at = clamped((rgb - lutMin) / (lutMax - lutMin)) * (lutSize - 1.0);
  vec3 low = floor(at), part = at - low;
  vec3 high = min(low + 1.0, lutSize - 1.0);
  float most = max(part.r, max(part.g, part.b)), least = min(part.r, min(part.g, part.b));
  float middle = part.r + part.g + part.b - most - least;
  vec3 first = part.r >= part.g ? (part.r >= part.b ? vec3(1, 0, 0) : vec3(0, 0, 1)) : (part.g >= part.b ? vec3(0, 1, 0) : vec3(0, 0, 1));
  vec3 last = part.b < part.r ? (part.b <= part.g ? vec3(0, 0, 1) : vec3(0, 1, 0)) : (part.r <= part.g ? vec3(1, 0, 0) : vec3(0, 1, 0));
  return texelFetch(lut, ivec3(low), 0).rgb * (1.0 - most)
    + texelFetch(lut, ivec3(mix(low, high, first)), 0).rgb * (most - middle)
    + texelFetch(lut, ivec3(mix(low, high, 1.0 - last)), 0).rgb * (middle - least)
    + texelFetch(lut, ivec3(high), 0).rgb * least;
}

void main() {
  vec4 source = pictureAt(uv);
  vec3 rgb = source.rgb;
  if (sharpen > 0.0) rgb = clamped(rgb + sharpen * detail());
  rgb = staged(rgb, look, 0);
  if (grain > 0.0) rgb = clamped(rgb + noise() * grain * ${(40 / 255).toFixed(6)});
  rgb = staged(rgb, manual, 2);
  if (lutSize > 0.0) rgb = looked(rgb);
  color = vec4(rgb, source.a);
}`;
