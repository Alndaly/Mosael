/**
 * 打字的节奏(ADR 0123 P3 之后):智能体打字要**像人打的**—— 字一个一个出来，不是一整段凭空出现。
 *
 * 一段字 → 一串「这一下打什么、打完停多久」。所有送字的路都按它走：AX 插字、整格替换、真实按键、
 * Unicode 事件、Mosael 自己的窗口;只有 `paste` 例外(人粘贴也是一下)。
 *
 * - 按**字形**切(`Intl.Segmenter`):中文一个字、emoji 一个，不会把一个字切成半个;
 * - 平均每个字 `KEYSTROKE_MS`,上下抖 `JITTER`;空格、标点、换行之后多停一下 —— 人打字就是这样一顿一顿的;
 * - 一段字最多打 `TYPING_BUDGET_MS`:更长就几个字一组，组数封顶，长文不会让人干等。
 *   这也是急停的上界：急停只在步骤之间生效，一次打字最长就这么久。
 */

/** 一个字的平均间隔:约每分钟 300 个字符，熟练打字的速度。 */
const KEYSTROKE_MS = 38;
/** 一段字最多打多久。 */
const TYPING_BUDGET_MS = 3000;
/** 每一下的间隔在平均值上下抖多少(比例)。 */
const JITTER = 0.35;
/** 空格、标点、换行之后多停的倍数。 */
const PAUSE_AFTER_BREAK = 2.2;

const BREAK = /[\s,.;:!?，。；：！？、]$/u;
const segmenter = new Intl.Segmenter(undefined, { granularity: "grapheme" });

/**
 * @param {string} text
 * @param {{random?: () => number}} [options] 随机数(测试里给定值)
 * @returns {{text: string, delayMs: number}[]} 依次送出 `text`,送完停 `delayMs`;最后一下不停
 */
function typingPlan(text, { random = Math.random } = {}) {
  const graphemes = Array.from(segmenter.segment(String(text)), (part) => part.segment);
  if (!graphemes.length) return [];
  const maxStrokes = Math.floor(TYPING_BUDGET_MS / KEYSTROKE_MS);
  const perStroke = Math.ceil(graphemes.length / maxStrokes);
  const plan = [];
  for (let start = 0; start < graphemes.length; start += perStroke) {
    const piece = graphemes.slice(start, start + perStroke).join("");
    const pause = BREAK.test(piece) ? PAUSE_AFTER_BREAK : 1;
    const wobble = 1 - JITTER + 2 * JITTER * random();
    plan.push({ text: piece, delayMs: Math.round(KEYSTROKE_MS * pause * wobble) });
  }
  plan.at(-1).delayMs = 0;
  return plan;
}

/** 整段一下送完(`paste`):同样的形状，只有一下。 */
function atOnce(text) {
  return String(text) ? [{ text: String(text), delayMs: 0 }] : [];
}

module.exports = { typingPlan, atOnce, KEYSTROKE_MS, TYPING_BUDGET_MS };
