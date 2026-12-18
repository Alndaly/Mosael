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

const SHIKI_LANGUAGES: Record<string, string> = {
  js: "javascript",
  javascript: "javascript",
  jsx: "javascript",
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

export interface CodeToken {
  content: string;
  color?: string;
  fontStyle?: number;
}

let highlighter: HighlighterCore | null = null;

function codeHighlighter(): HighlighterCore {
  highlighter ??= createHighlighterCoreSync({
    themes: [githubLight, githubDark],
    langs: [bash, css, diff, html, javascript, json, markdown, python, sql, tsx, typescript, yaml],
    engine: createJavaScriptRegexEngine(),
  });
  return highlighter;
}

/** 文件扩展名 → Shiki 语言名;Markdown 下的 fenced language 也走同一张表。 */
export function languageFromPath(path: string): string {
  const file = path.split("/").pop() ?? "";
  const dot = file.lastIndexOf(".");
  if (dot <= 0) return "";
  const ext = file.slice(dot + 1).toLowerCase();
  if (ext === "mjs" || ext === "cjs") return "javascript";
  return ext;
}

export function highlightCodeLines(source: string, language: string, mode: "light" | "dark"): CodeToken[][] | null {
  const lang = SHIKI_LANGUAGES[language.toLowerCase()];
  if (!lang) return null;
  const result = codeHighlighter().codeToTokens(source, {
    lang,
    theme: mode === "dark" ? "github-dark" : "github-light",
  });
  return result.tokens.map((line) =>
    line.map((token) => ({ content: token.content, color: token.color, fontStyle: token.fontStyle })),
  );
}

function escapeHtml(text: string): string {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}

/** 公众号文章代码块:微信会清掉 class/style 表,只能把每个 token 的颜色内联到 span 上。 */
export function highlightCodeHtml(source: string, language: string, mode: "light" | "dark"): string {
  const lines = highlightCodeLines(source, language, mode);
  if (!lines) return escapeHtml(source);
  return lines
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
