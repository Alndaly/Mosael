/**
 * 一帧最大多大(ADR 0123 P3)。
 *
 * 模型看到的像素必须就是点击用的像素:图一旦超过看图接口的上限,服务端会再缩一次,模型给的坐标就落在别处。
 * 各家「不再缩」的条件不一样 —— Anthropic 长边 1568 以内、总像素约 115 万以内;OpenAI 短边 768 以内 ——
 * 帧取它们的**交集**:长边 ≤ 1280、短边 ≤ 768。不按这一轮的模型分:同一段对话里换了模型,旧帧的坐标照样作数。
 *
 * 回放小图不给模型看,只限长边。
 */

const FRAME_BUDGET = Object.freeze({ longEdge: 1280, shortEdge: 768 });
const REPLAY_BUDGET = Object.freeze({ longEdge: 1280, shortEdge: 1280 });

/** 要缩几倍(≥ 1)才放得进预算。 */
function shrinkFactor(width, height, budget = FRAME_BUDGET) {
  if (!(width > 0) || !(height > 0)) return 1;
  return Math.max(1, Math.max(width, height) / budget.longEdge, Math.min(width, height) / budget.shortEdge);
}

/** 放进预算之后的尺寸(整数像素)。 */
function fitted(width, height, budget = FRAME_BUDGET) {
  const factor = shrinkFactor(width, height, budget);
  return { width: Math.max(1, Math.round(width / factor)), height: Math.max(1, Math.round(height / factor)), factor };
}

module.exports = { FRAME_BUDGET, REPLAY_BUDGET, shrinkFactor, fitted };
