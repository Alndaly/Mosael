import { Editor } from "@tiptap/react";
import { noteExtensions } from "./editorExtensions";

export type WechatTheme = "classic" | "minimal" | "warm" | "ink" | "tech" | "magazine";

export interface WechatFormatOptions {
  theme: WechatTheme;
  accentColor?: string;
  fontSize?: number;
  lineHeight?: number;
  mode?: "light" | "dark";
}

export const WECHAT_THEMES: readonly WechatTheme[] = ["classic", "minimal", "warm", "ink", "tech", "magazine"];

type StyleMap = Record<string, string>;

const WORD_JOINER = "\u2060";
const LEADING_PUNCTUATION = /^[，。！？；：、）》】〕〉」』”’…—]/u;
const TRAILING_LEAD_PUNCTUATION = /[，。！？；：、,:;!?]$/u;
const CONTINUATION_JOIN_LENGTH = 3;

/**
 * 从 publish 仓库的 Obsidian 公众号排版插件移植的内联样式表:
 * 微信编辑器会清掉 `<style>` / class,所有视觉层级只能写在元素 style 上。
 */
const BASE_STYLES: Record<string, StyleMap> = {
  ":root": {
    color: "#262626",
    "font-family":
      "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', Arial, sans-serif",
    "font-size": "var(--wechat-font-size)",
    "line-height": "var(--wechat-line-height)",
    "letter-spacing": "0.03em",
    "line-break": "strict",
    "word-break": "normal",
    "overflow-wrap": "break-word",
  },
  p: { margin: "1em 0", "text-align": "justify", "white-space": "normal" },
  h1: {
    margin: "1.8em 0 1em",
    "font-size": "1.65em",
    "line-height": "1.35",
    "font-weight": "700",
    "text-align": "center",
    color: "#1f1f1f",
  },
  h2: { margin: "1.8em 0 0.9em", "font-size": "1.35em", "line-height": "1.4", "font-weight": "700", color: "#1f1f1f" },
  h3: { margin: "1.5em 0 0.75em", "font-size": "1.15em", "line-height": "1.45", "font-weight": "700", color: "#1f1f1f" },
  "h4, h5, h6": { margin: "1.3em 0 0.65em", "font-size": "1em", "font-weight": "700", color: "#1f1f1f" },
  strong: { display: "inline", color: "var(--wechat-accent)", "font-weight": "700", "white-space": "normal" },
  em: { color: "#595959" },
  a: {
    color: "var(--wechat-accent)",
    "text-decoration": "none",
    "border-bottom": "1px solid var(--wechat-accent)",
  },
  blockquote: {
    margin: "1.2em 0",
    padding: "0.8em 1em",
    color: "#595959",
    "background-color": "#f7f7f7",
    "border-left": "4px solid var(--wechat-accent)",
    "border-radius": "2px",
  },
  "blockquote p": { margin: "0.35em 0" },
  ul: { margin: "1em 0", padding: "0 0 0 1.6em", "list-style-type": "disc" },
  ol: { margin: "1em 0", padding: "0 0 0 1.6em", "list-style-type": "decimal" },
  "ul ul": { "list-style-type": "circle" },
  "ul ul ul": { "list-style-type": "square" },
  "ol ol": { "list-style-type": "lower-alpha" },
  "ol ol ol": { "list-style-type": "lower-roman" },
  li: { margin: "0.35em 0", "white-space": "normal" },
  'ul[data-type="taskList"]': { "list-style-type": "none", padding: "0 0 0 0.4em" },
  'li[data-task-item]': { "list-style-type": "none" },
  'span[data-task-marker]': { color: "var(--wechat-accent)", "font-weight": "700" },
  hr: { margin: "2em auto", border: "0", "border-top": "1px solid #e8e8e8", width: "60%" },
  img: {
    display: "block",
    width: "auto",
    "max-width": "100%",
    height: "auto",
    margin: "1.2em auto",
    "border-radius": "4px",
  },
  code: {
    padding: "0.15em 0.35em",
    color: "#c7254e",
    "background-color": "#f7f7f7",
    "font-family": "Menlo, Monaco, Consolas, monospace",
    "font-size": "0.88em",
    "border-radius": "3px",
  },
  pre: {
    margin: "1.2em 0",
    padding: "1em",
    overflow: "auto",
    color: "#e6edf3",
    "background-color": "#24292f",
    "font-family": "Menlo, Monaco, Consolas, monospace",
    "font-size": "0.82em",
    "line-height": "1.65",
    "border-radius": "6px",
    "white-space": "pre-wrap",
  },
  "pre code": { padding: "0", color: "inherit", "background-color": "transparent", "font-size": "inherit" },
  table: { width: "100%", margin: "1.2em 0", "border-collapse": "collapse", "font-size": "0.92em" },
  th: {
    padding: "0.55em 0.65em",
    color: "#262626",
    "background-color": "#f4f5f5",
    border: "1px solid #d9d9d9",
    "font-weight": "700",
    "text-align": "left",
  },
  td: { padding: "0.55em 0.65em", border: "1px solid #d9d9d9" },
  mark: { padding: "0.05em 0.2em", color: "inherit", "background-color": "#fff3b8" },
  ".callout": {
    margin: "1.2em 0",
    padding: "0.85em 1em",
    "background-color": "#f4fbf7",
    border: "1px solid #ccebd8",
    "border-radius": "6px",
  },
  ".callout-title": { color: "var(--wechat-accent)", "font-weight": "700" },
  ".callout-content p": { margin: "0.4em 0" },
};

const THEME_STYLES: Record<WechatTheme, Record<string, StyleMap>> = {
  classic: {
    h2: { padding: "0.15em 0 0.15em 0.65em", "border-left": "4px solid var(--wechat-accent)" },
    h3: { display: "inline-block", padding: "0 0 0.2em", "border-bottom": "2px solid var(--wechat-accent)" },
  },
  minimal: {
    h1: { "text-align": "left", "letter-spacing": "0.02em" },
    h2: { padding: "0 0 0.35em", "border-bottom": "1px solid #d9d9d9" },
    strong: { color: "#262626", "border-bottom": "2px solid var(--wechat-accent)" },
  },
  warm: {
    ":root": { color: "#3c332d" },
    h1: { color: "#4c382b" },
    h2: { padding: "0.45em 0.7em", color: "#fff", "background-color": "var(--wechat-accent)", "border-radius": "4px" },
    blockquote: { "background-color": "#fff8ed", "border-left": "4px solid var(--wechat-accent)" },
  },
  ink: {
    ":root": {
      color: "#282521",
      "font-family": "'Songti SC', SimSun, 'Noto Serif CJK SC', Georgia, serif",
      "letter-spacing": "0.055em",
    },
    h1: {
      color: "#171512",
      "font-family": "'Songti SC', SimSun, Georgia, serif",
      "font-weight": "600",
      "letter-spacing": "0.12em",
    },
    h2: {
      padding: "0.55em 0",
      color: "#201d19",
      "text-align": "center",
      "border-top": "1px solid #5a554d",
      "border-bottom": "1px solid #5a554d",
      "letter-spacing": "0.16em",
    },
    h3: {
      padding: "0 0 0.35em",
      color: "#2f2b26",
      "border-bottom": "1px dotted #8d877d",
      "letter-spacing": "0.1em",
    },
    strong: { color: "#171512", "text-decoration": "underline", "text-decoration-color": "var(--wechat-accent)", "text-underline-offset": "0.22em" },
    blockquote: {
      padding: "1em 0.25em",
      color: "#656057",
      "background-color": "transparent",
      "border-left": "0",
      "border-top": "1px solid #d8d2c8",
      "border-bottom": "1px solid #d8d2c8",
      "border-radius": "0",
      "font-style": "italic",
      "text-align": "center",
    },
    img: { "border-radius": "0" },
    pre: { color: "#efece6", "background-color": "#282521", "border-radius": "0" },
  },
  tech: {
    ":root": { color: "#26344a", "letter-spacing": "0.02em" },
    h1: { color: "#102a56", "text-align": "left", "font-weight": "800", "letter-spacing": "-0.01em" },
    h2: {
      padding: "0.55em 0.75em",
      color: "#164a8a",
      "background-color": "#eaf3ff",
      "border-left": "4px solid var(--wechat-accent)",
      "border-radius": "0 5px 5px 0",
    },
    h3: { padding: "0 0 0.35em", color: "#164a8a", "border-bottom": "2px solid #c9def8" },
    blockquote: { color: "#3f5875", "background-color": "#eef6ff", "border-left": "3px solid var(--wechat-accent)", "border-radius": "5px" },
    code: { color: "#075985", "background-color": "#e7f3ff" },
    pre: { color: "#d9ecff", "background-color": "#10233f", "border-radius": "5px" },
    th: { color: "#17446f", "background-color": "#eaf3ff", border: "1px solid #bfd7ef" },
    td: { border: "1px solid #bfd7ef" },
  },
  magazine: {
    ":root": { color: "#222", "letter-spacing": "0.025em" },
    h1: { color: "#111", "text-align": "left", "font-size": "1.9em", "font-weight": "800", "letter-spacing": "-0.035em" },
    h2: {
      padding: "0.5em 0",
      color: "#111",
      "font-size": "1.45em",
      "border-top": "5px solid var(--wechat-accent)",
      "border-bottom": "1px solid #222",
      "letter-spacing": "0.08em",
    },
    h3: {
      display: "inline-block",
      padding: "0.15em 0.45em",
      color: "#fff",
      "background-color": "var(--wechat-accent)",
      "font-size": "1.05em",
      "letter-spacing": "0.08em",
    },
    strong: { color: "var(--wechat-accent)", "font-weight": "800" },
    blockquote: {
      padding: "0.9em 1.1em",
      color: "#333",
      "background-color": "transparent",
      "border-left": "0",
      "border-top": "2px solid #222",
      "border-bottom": "2px solid #222",
      "border-radius": "0",
      "font-size": "1.08em",
      "font-weight": "600",
    },
    img: { "border-radius": "0" },
    hr: { "border-top": "4px solid var(--wechat-accent)", width: "100%" },
  },
};

const DARK_COLOR_MAP: Record<string, string> = {
  "#1f1f1f": "#f2f2f2",
  "#262626": "#e6e6e6",
  "#595959": "#b3b3b3",
  "#e8e8e8": "#3a3a3a",
  "#d9d9d9": "#3f3f3f",
  "#f7f7f7": "#242424",
  "#f4f5f5": "#262626",
  "#fff3b8": "#5a4a12",
  "#f4fbf7": "#1d2b24",
  "#ccebd8": "#2f5a45",
  "#c7254e": "#ff8ab3",
  "#3c332d": "#e7dfd6",
  "#4c382b": "#f0dfd0",
  "#fff8ed": "#2e251d",
  "#282521": "#ece7df",
  "#171512": "#f7f3ec",
  "#201d19": "#f0ebe3",
  "#2f2b26": "#e5dfd5",
  "#656057": "#b8b1a3",
  "#5a554d": "#7b7468",
  "#8d877d": "#9a9388",
  "#d8d2c8": "#4a443c",
  "#26344a": "#d5e1f5",
  "#102a56": "#eaf2ff",
  "#164a8a": "#8bc0ff",
  "#eaf3ff": "#16273d",
  "#c9def8": "#2d4a6b",
  "#3f5875": "#b6cae3",
  "#eef6ff": "#17293e",
  "#075985": "#7dd3fc",
  "#e7f3ff": "#1b2d44",
  "#17446f": "#9fc8f0",
  "#bfd7ef": "#2c4a68",
  "#222": "#ececec",
  "#111": "#f7f7f7",
  "#333": "#d9d9d9",
};

function adaptColors(value: string, mode: "light" | "dark"): string {
  if (mode !== "dark") return value;
  return value.replace(/#[0-9a-fA-F]{3,8}\b/g, (color) => DARK_COLOR_MAP[color.toLowerCase()] ?? color);
}

function setStyles(
  element: HTMLElement,
  styles: StyleMap,
  variables: Record<string, string>,
  mode: "light" | "dark",
): void {
  for (const [property, rawValue] of Object.entries(styles)) {
    let value = rawValue;
    for (const [variable, replacement] of Object.entries(variables)) {
      value = value.split(`var(${variable})`).join(replacement);
    }
    element.style.setProperty(property, adaptColors(value, mode));
  }
}

function applyRule(
  root: HTMLElement,
  selector: string,
  styles: StyleMap,
  variables: Record<string, string>,
  mode: "light" | "dark",
): void {
  if (selector === ":root") {
    setStyles(root, styles, variables, mode);
    return;
  }
  root.querySelectorAll<HTMLElement>(selector).forEach((element) => setStyles(element, styles, variables, mode));
}

function protectInlinePunctuation(root: HTMLElement): void {
  const walker = root.ownerDocument.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const textNodes: Text[] = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) textNodes.push(node as Text);
  for (const textNode of textNodes) {
    const parent = textNode.parentElement;
    if (!parent || parent.closest("pre, code") || !LEADING_PUNCTUATION.test(textNode.data)) continue;
    let previous = textNode.previousSibling;
    while (previous && !(previous.textContent ?? "").trim()) previous = previous.previousSibling;
    if (previous) textNode.data = `${WORD_JOINER}${textNode.data}`;
  }
}

function protectListLeadContinuations(root: HTMLElement): void {
  root.querySelectorAll<HTMLElement>("li strong").forEach((strong) => {
    const item = strong.closest("li");
    if (!item || !TRAILING_LEAD_PUNCTUATION.test((strong.textContent ?? "").trim())) return;
    const walker = root.ownerDocument.createTreeWalker(item, NodeFilter.SHOW_TEXT);
    const textNodes: Text[] = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) textNodes.push(node as Text);
    const meaningful = textNodes.filter((node) => node.data.trim());
    const first = meaningful[0];
    if (!first || first.parentElement?.closest("strong") !== strong) return;
    const continuation = meaningful.find((node) => node.parentElement?.closest("strong") !== strong);
    if (!continuation || /^\s/u.test(continuation.data)) return;
    const characters = Array.from(continuation.data);
    let protectedCount = 0;
    let index = 0;
    for (; index < characters.length && protectedCount < CONTINUATION_JOIN_LENGTH; index += 1) {
      if (/\s/u.test(characters[index])) break;
      protectedCount += 1;
    }
    if (!protectedCount) return;
    const joined = characters.slice(0, index).join(WORD_JOINER);
    const strongTail = strong.lastChild;
    const strongCharacters = strongTail?.nodeType === Node.TEXT_NODE ? Array.from(strongTail.textContent ?? "") : [];
    const punctuation = strongCharacters.at(-1);
    if (
      strongTail &&
      punctuation &&
      TRAILING_LEAD_PUNCTUATION.test(punctuation) &&
      continuation.parentNode === strong.parentNode
    ) {
      strongTail.textContent = strongCharacters.slice(0, -1).join("");
      const noBreak = root.ownerDocument.createElement("span");
      noBreak.style.setProperty("display", "inline");
      noBreak.style.setProperty("white-space", "nowrap");
      const punctuationStrong = strong.cloneNode(false) as HTMLElement;
      punctuationStrong.textContent = punctuation;
      noBreak.append(punctuationStrong, root.ownerDocument.createTextNode(`${WORD_JOINER}${joined}`));
      strong.after(noBreak);
      continuation.data = characters.slice(index).join("");
      return;
    }
    continuation.data = `${WORD_JOINER}${joined}${characters.slice(index).join("")}`;
  });
}

/** Mosael 的渲染结果 → 微信可粘贴的内联样式 HTML(与 Obsidian 插件同一套规则)。 */
export function formatWechatHtml(rawHtml: string, options: WechatFormatOptions): { html: string; text: string; localImages: string[] } {
  const parsed = new DOMParser().parseFromString(`<div id="wechat-root">${rawHtml}</div>`, "text/html");
  const root = parsed.getElementById("wechat-root");
  if (!root) return { html: "", text: "", localImages: [] };

  // 文档里 @ 的笔记引用是应用内链,公众号里只保留可见文字。
  root.querySelectorAll("a[data-note-reference], a.note-reference").forEach((link) => {
    link.replaceWith(parsed.createTextNode(link.textContent ?? ""));
  });
  const localImages: string[] = [];
  root.querySelectorAll("img").forEach((img) => {
    const src = img.getAttribute("src") ?? "";
    if (!src.startsWith("mosael-asset:")) return;
    const assetId = src.slice("mosael-asset:".length).trim();
    if (!assetId) return;
    localImages.push(assetId);
    const marker = parsed.createElement("p");
    marker.textContent = `MOSAEL_WX_IMAGE_${assetId}`;
    img.replaceWith(marker);
  });

  // 任务列表的复选框在微信编辑器里会被清掉,提前转成可粘贴的 ☑ / ☐ 标记。
  root.querySelectorAll<HTMLLIElement>('li[data-type="taskItem"]').forEach((item) => {
    const input = item.querySelector<HTMLInputElement>('input[type="checkbox"]');
    const checked =
      input?.checked === true || input?.hasAttribute("checked") === true || item.getAttribute("data-checked") === "true";
    item.querySelector("label")?.remove();
    const marker = parsed.createElement("span");
    marker.setAttribute("data-task-marker", checked ? "checked" : "unchecked");
    marker.textContent = checked ? "☑ " : "☐ ";
    item.setAttribute("data-task-item", checked ? "checked" : "unchecked");
    item.insertBefore(marker, item.firstChild);
  });

  root.querySelectorAll("button, style, script, input, textarea, select, iframe, object").forEach((element) => element.remove());
  root.querySelectorAll<HTMLElement>("*").forEach((element) => {
    for (const attribute of [...element.attributes]) {
      if (/^on/i.test(attribute.name) || attribute.name === "class" || attribute.name === "id" || attribute.name === "contenteditable") {
        element.removeAttribute(attribute.name);
      }
    }
  });
  root.querySelectorAll<HTMLElement>("a").forEach((link) => {
    const href = link.getAttribute("href") ?? "";
    if (!/^https?:\/\//i.test(href) && !href.startsWith("mailto:")) link.removeAttribute("href");
  });

  const variables = {
    "--wechat-accent": options.accentColor ?? "#07c160",
    "--wechat-font-size": `${options.fontSize ?? 16}px`,
    "--wechat-line-height": String(options.lineHeight ?? 1.75),
  };
  const mode = options.mode ?? "light";
  for (const [selector, styles] of Object.entries(BASE_STYLES)) applyRule(root, selector, styles, variables, mode);
  for (const [selector, styles] of Object.entries(THEME_STYLES[options.theme])) {
    applyRule(root, selector, styles, variables, mode);
  }
  protectInlinePunctuation(root);
  protectListLeadContinuations(root);

  root.removeAttribute("id");
  root.removeAttribute("class");
  root.setAttribute("data-wechat-publisher", "true");
  return { html: root.outerHTML, text: (root.textContent ?? "").trim(), localImages };
}

/** 用文档编辑器同款 Tiptap 解析 Markdown,再套公众号内联样式。 */
export function renderNoteForWechat(
  markdown: string,
  workspaceId: string,
  locale: string,
  options: WechatFormatOptions,
): { html: string; text: string; localImages: string[] } {
  const element = document.createElement("div");
  const editor = new Editor({
    element,
    extensions: noteExtensions(true, locale, { workspaceId }),
    content: markdown,
    contentType: "markdown",
    editable: false,
  });
  try {
    return formatWechatHtml(editor.getHTML(), options);
  } finally {
    editor.destroy();
  }
}
