import { createHighlighterCoreSync, type HighlighterCore } from "shiki/core";
import { createJavaScriptRegexEngine } from "shiki/engine/javascript";
import bash from "shiki/langs/bash.mjs";
import css from "shiki/langs/css.mjs";
import diff from "shiki/langs/diff.mjs";
import html from "shiki/langs/html.mjs";
import javascript from "shiki/langs/javascript.mjs";
import json from "shiki/langs/json.mjs";
import markdown from "shiki/langs/markdown.mjs";
import python from "shiki/langs/python.mjs";
import sql from "shiki/langs/sql.mjs";
import tsx from "shiki/langs/tsx.mjs";
import typescript from "shiki/langs/typescript.mjs";
import yaml from "shiki/langs/yaml.mjs";
import githubDark from "shiki/themes/github-dark.mjs";
import githubLight from "shiki/themes/github-light.mjs";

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

function styleString(styles: StyleMap, vars: Record<string, string>, mode: "light" | "dark"): string {
  return Object.entries(styles)
    .map(([prop, raw]) => {
      let value = raw;
      for (const [name, replacement] of Object.entries(vars)) value = value.split(`var(${name})`).join(replacement);
      value = adaptColors(value, mode);
      return `${prop}: ${value};`;
    })
    .join(" ");
}

function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function escapeAttr(value: string): string {
  return escapeHtml(value).replace(/'/g, "&#39;");
}

const SHIKI_LANGUAGES: Record<string, string> = {
  js: "javascript",
  jsx: "javascript",
  javascript: "javascript",
  ts: "typescript",
  typescript: "typescript",
  tsx: "tsx",
  json: "json",
  py: "python",
  python: "python",
  sh: "bash",
  shell: "bash",
  bash: "bash",
  sql: "sql",
  yml: "yaml",
  yaml: "yaml",
  css: "css",
  html: "html",
  md: "markdown",
  markdown: "markdown",
  patch: "diff",
  diff: "diff",
};

let highlighter: HighlighterCore | null = null;

function codeHighlighter() {
  highlighter ??= createHighlighterCoreSync({
    themes: [githubLight, githubDark],
    langs: [bash, css, diff, html, javascript, json, markdown, python, sql, tsx, typescript, yaml],
    engine: createJavaScriptRegexEngine(),
  });
  return highlighter;
}

/** 用 Shiki 的 TextMate 语法树输出内联 token 颜色；公众号会清掉 class/style 表，只能逐 token 内联。 */
function highlightCode(source: string, language: string, mode: "light" | "dark"): string {
  const lang = SHIKI_LANGUAGES[language.toLowerCase()];
  if (!lang) return escapeHtml(source);
  const result = codeHighlighter().codeToTokens(source, {
    lang,
    theme: mode === "dark" ? "github-dark" : "github-light",
  });
  return result.tokens
    .map((line) =>
      line
        .map((token) => {
          const styles: string[] = [];
          if (token.color) styles.push(`color: ${token.color}`);
          if (token.fontStyle && token.fontStyle & 1) styles.push("font-style: italic");
          if (token.fontStyle && token.fontStyle & 2) styles.push("font-weight: 700");
          const text = escapeHtml(token.content);
          return styles.length ? `<span style="${styles.join("; ")};">${text}</span>` : text;
        })
        .join(""),
    )
    .join("\n");
}

export interface WechatRenderResult {
  html: string;
  text: string;
  localImages: string[];
}

/** 共享的 Markdown→公众号 HTML 渲染器:文档编辑器、工作流、智能体都用这一份。 */
export function renderWechatMarkdown(markdown: string, options: WechatFormatOptions): WechatRenderResult {
  const mode = options.mode ?? "light";
  const theme = options.theme;
  const vars: Record<string, string> = {
    "--wechat-accent": options.accentColor ?? "#07c160",
    "--wechat-font-size": `${options.fontSize ?? 16}px`,
    "--wechat-line-height": String(options.lineHeight ?? 1.75),
  };
  const merged = (keys: string[]) => {
    const out: StyleMap = {};
    for (const key of keys) Object.assign(out, BASE_STYLES[key] ?? {}, THEME_STYLES[theme][key] ?? {});
    return styleString(out, vars, mode);
  };
  const styleFor = (tag: string, extra: string[] = []) => merged([tag, ...extra]);
  const pStyle = styleFor("p");
  const pInQuote = styleFor("p", ["blockquote p"]);
  const inlineCodeStyle = styleFor("code");
  const strongStyle = styleFor("strong");
  const emStyle = styleFor("em");
  const delStyle = styleFor("del");
  const markStyle = styleFor("mark");
  const linkStyle = styleFor("a");
  const imgStyle = styleFor("img");
  const hStyle = (level: number) => styleFor(`h${level}`);
  const ulStyle = styleFor("ul");
  const olStyle = styleFor("ol");
  const quoteStyle = styleFor("blockquote");
  const preStyle = styleFor("pre");
  const codeBlockStyle = styleFor("pre code", ["code"]);
  const hrStyle = styleFor("hr");
  const tableStyle = styleFor("table");
  const thStyle = styleFor("th");
  const tdStyle = styleFor("td");
  const localImages: string[] = [];

  const renderInline = (raw: string): string => {
    const codes: string[] = [];
    let text = raw.replace(/`([^`]+)`/g, (_m, code) => {
      codes.push(`<code style="${inlineCodeStyle}">${escapeHtml(code)}</code>`);
      return `\uE000CODE${codes.length - 1}\uE000`;
    });
    text = escapeHtml(text).replace(/([^\s>])([，。！？；：、）》】〕〉」』”’…—])/g, "$1\u2060$2");
    text = text.replace(/!\[([^\]]*)\]\((https?:\/\/[^\s)]+|[^)\s]+)\)/g, (_m, alt, src) => {
      if (src.startsWith("mosael-asset:")) {
        const id = src.slice("mosael-asset:".length).trim();
        if (!id) return "";
        localImages.push(id);
        return `MOSAEL_WX_IMAGE_${id}`;
      }
      return `<img src="${escapeAttr(src)}" alt="${escapeAttr(alt)}" style="${imgStyle}">`;
    });
    text = text.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, label, href) => {
      if (/^(https?:\/\/|mailto:)/i.test(href)) {
        return `<a href="${escapeAttr(href)}" style="${linkStyle}">${label}</a>`;
      }
      return label;
    });
    text = text.replace(/\*\*([^*]+)\*\*/g, `<strong style="${strongStyle}">$1</strong>`);
    text = text.replace(/__([^_]+)__/g, `<strong style="${strongStyle}">$1</strong>`);
    text = text.replace(/(^|[^*])\*([^*\n]+)\*/g, `$1<em style="${emStyle}">$2</em>`);
    text = text.replace(/~~([^~]+)~~/g, `<del style="${delStyle}">$1</del>`);
    text = text.replace(/==([^=]+)==/g, `<mark style="${markStyle}">$1</mark>`);
    text = text.replace(/(<\/(?:strong|em|code|mark|del)>)([，。！？；：、）》】〕〉」』”’…—])/g, "$1\u2060$2");
    text = text.replace(/\n/g, "<br>");
    text = text.replace(/\uE000CODE(\d+)\uE000/g, (_m, idx) => codes[Number(idx)] ?? "");
    return text;
  };

  const lines = markdown.replace(/\r\n?/g, "\n").split("\n");
  const blocks: string[] = [];
  const paragraph: string[] = [];
  const flushParagraph = () => {
    if (!paragraph.length) return;
    blocks.push(`<p style="${pStyle}">${paragraph.map(renderInline).join("<br>")}</p>`);
    paragraph.length = 0;
  };
  let i = 0;
  while (i < lines.length) {
    const line = lines[i] ?? "";
    const fence = line.match(/^```([\w+-]*)\s*$/);
    if (fence) {
      flushParagraph();
      const code: string[] = [];
      i += 1;
      while (i < lines.length && !/^```\s*$/.test(lines[i] ?? "")) {
        code.push(lines[i] ?? "");
        i += 1;
      }
      i += 1;
      const language = (fence[1] ?? "").trim();
      blocks.push(`<pre data-language="${escapeAttr(language)}" style="${preStyle}"><code style="${codeBlockStyle}">${highlightCode(code.join("\n"), language, mode)}</code></pre>`);
      continue;
    }
    if (!line.trim()) { flushParagraph(); i += 1; continue; }
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      flushParagraph();
      const level = heading[1]?.length ?? 1;
      blocks.push(`<h${level} style="${hStyle(level)}">${renderInline(heading[2] ?? "")}</h${level}>`);
      i += 1;
      continue;
    }
    if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)) {
      flushParagraph();
      blocks.push(`<hr style="${hrStyle}">`);
      i += 1;
      continue;
    }
    if (/^>\s?/.test(line)) {
      flushParagraph();
      const quoteLines: string[] = [];
      while (i < lines.length && /^>\s?/.test(lines[i] ?? "")) {
        quoteLines.push((lines[i] ?? "").replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push(`<blockquote style="${quoteStyle}"><p style="${pInQuote}">${quoteLines.map(renderInline).join("<br>")}</p></blockquote>`);
      continue;
    }
    const imageLine = line.match(/^!\[([^\]]*)\]\(([^)\s]+)\)$/);
    if (imageLine) {
      flushParagraph();
      const alt = imageLine[1] ?? "";
      const src = imageLine[2] ?? "";
      if (src.startsWith("mosael-asset:")) {
        const id = src.slice("mosael-asset:".length).trim();
        if (id) {
          localImages.push(id);
          blocks.push(`<p style="${pStyle}">MOSAEL_WX_IMAGE_${id}</p>`);
        }
      } else {
        blocks.push(`<p style="${pStyle}"><img src="${escapeAttr(src)}" alt="${escapeAttr(alt)}" style="${imgStyle}"></p>`);
      }
      i += 1;
      continue;
    }
    const isTable = line.includes("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1] ?? "");
    if (isTable) {
      flushParagraph();
      const cells = (row: string) => {
        const parts: string[] = [];
        let current = "";
        let escaped = false;
        for (const ch of row.trim().replace(/^\|/, "").replace(/\|$/, "")) {
          if (escaped) { current += ch; escaped = false; }
          else if (ch === "\\") escaped = true;
          else if (ch === "|") { parts.push(current.trim()); current = ""; }
          else current += ch;
        }
        parts.push(current.trim());
        return parts;
      };
      const head = cells(line);
      const aligns = cells(lines[i + 1] ?? "").map((cell) =>
        /^:?-+:?$/.test(cell) ? (cell.startsWith(":") && cell.endsWith(":") ? "center" : cell.endsWith(":") ? "right" : cell.startsWith(":") ? "left" : "") : "",
      );
      const withAlign = (style: string, align?: string) => (align ? `${style}text-align: ${align};` : style);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && (lines[i] ?? "").includes("|")) {
        rows.push(cells(lines[i] ?? ""));
        i += 1;
      }
      blocks.push(`<table style="${tableStyle}"><thead><tr>${head.map((c, idx) => `<th style="${withAlign(thStyle, aligns[idx])}">${renderInline(c)}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c, idx) => `<td style="${withAlign(tdStyle, aligns[idx])}">${renderInline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    if (/^\s*(?:[-*+]|\d+\.)\s+/.test(line)) {
      flushParagraph();
      const items: { indent: number; ordered: boolean; text: string; task?: boolean; checked?: boolean }[] = [];
      while (i < lines.length) {
        const m = (lines[i] ?? "").match(/^(\s*)([-*+]|\d+\.)\s+(.*)$/);
        if (!m) {
          if (items.length && /^\s{2,}\S/.test(lines[i] ?? "")) {
            items[items.length - 1]!.text += `\n${(lines[i] ?? "").trim()}`;
            i += 1;
            continue;
          }
          break;
        }
        const text = m[3] ?? "";
        const task = text.match(/^\[([ xX])\]\s+(.*)$/);
        if (task) items.push({ indent: (m[1] ?? "").length, ordered: /^\d+\./.test(m[2] ?? ""), text: task[2] ?? "", task: true, checked: (task[1] ?? "").toLowerCase() === "x" });
        else items.push({ indent: (m[1] ?? "").length, ordered: /^\d+\./.test(m[2] ?? ""), text });
        i += 1;
      }
      const markerStyle = styleFor("span", ["span[data-task-marker]"]);
      const renderListAt = (start: number, indent: number): [string, number] => {
        const ordered = items[start]?.ordered ?? false;
        const tag = ordered ? "ol" : "ul";
        let html = "";
        let idx = start;
        while (idx < items.length && (items[idx]?.indent ?? -1) === indent) {
          const one = items[idx]!;
          let content = renderInline(one.text);
          idx += 1;
          while (idx < items.length && (items[idx]?.indent ?? -1) > indent) {
            const [child, next] = renderListAt(idx, items[idx]!.indent);
            content += child;
            idx = next;
          }
          if (one.task) {
            const marker = one.checked ? "☑ " : "☐ ";
            content = `<span data-task-marker="${one.checked ? "checked" : "unchecked"}" style="${markerStyle}">${marker}</span>${content}`;
          }
          const li = styleFor("li", one.task ? ["li[data-task-item]"] : []);
          html += `<li${one.task ? ` data-task-item="${one.checked ? "checked" : "unchecked"}"` : ""} style="${li}">${content}</li>`;
        }
        const style = items[start]?.task ? styleFor("ul", ['ul[data-type="taskList"]']) : ordered ? olStyle : ulStyle;
        return [`<${tag} style="${style}">${html}</${tag}>`, idx];
      };
      const [html] = renderListAt(0, items[0]?.indent ?? 0);
      blocks.push(html);
      continue;
    }
    paragraph.push(line);
    i += 1;
  }
  flushParagraph();
  const rootStyle = styleFor(":root");
  const html = `<div data-wechat-publisher="true" style="${rootStyle}">${blocks.join("")}</div>`;
  const text = blocks.join("").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  return { html, text, localImages: [...new Set(localImages)] };
}
