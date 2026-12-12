/**
 * 棘轮:**feature 之间只走清单里声明过的公开面**。
 *
 * 一条 feature 边界如果只是「一个文件夹」,那它什么也拦不住:任何文件都能 `@/features/agent/places`
 * 直接摸进去,于是 `agent/` 悄悄变成全仓的共享平台,而「这一片对外承诺了什么」从来没有人说得清 ——
 * 改一个内部文件,不知道会牵动谁。
 *
 * 承诺写在 `design/featureSurface.json`:每个 feature 列出**别的 feature 可以引的模块路径**。
 * 加一条 = 一次对外承诺,评审时看得见;删一条说明依赖没了。
 *
 * **为什么不是 `features/<f>/index.ts` 那种聚合入口。** 试过:聚合文件是静态 import 它的每一条
 * re-export,于是 `app/App.tsx` 只要拿 agent 的一个状态行,就会把 `ChatComposer`(tiptap)拖进首屏;
 * `pages.tsx` 对 `home` 的 React.lazy 也随之失效(`pageChunks.test.ts` 当场变红)。模块路径本身就是
 * 边界,不需要再叠一层会把所有东西装进同一个模块的入口。
 *
 * 扫描必须**只认真实的 import/export 说明符**:按裸正则匹配会把注释和字符串里的路径也算进去 ——
 * 这条测试自己的 docstring 就写着 `@/features/…`。这里先把注释和字符串内容抹成空格(长度不变),
 * 再回看每个字符串前面是不是 `from` / `import`。
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";

import { describe, expect, it } from "vitest";

export const RATCHET = true;

const SRC = resolve(import.meta.dirname, "..");
const FEATURES = join(SRC, "features");
const MANIFEST = JSON.parse(readFileSync(join(import.meta.dirname, "featureSurface.json"), "utf8")) as Record<
  string,
  string[]
>;

function sources(dir: string): string[] {
  const out: string[] = [];
  for (const entry of readdirSync(dir)) {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) out.push(...sources(path));
    else if (/\.tsx?$/.test(entry)) out.push(path);
  }
  return out;
}

/** 这个文件属于哪一片 feature;不属于任何一片就是 null(组合根、通用层、入口)。 */
function featureOf(path: string): string | null {
  const rel = relative(FEATURES, path);
  if (rel.startsWith("..")) return null;
  return rel.split("/")[0];
}

/** 一个说明符指向的 feature 与它的面;不是 feature 就是 null。 */
function targetOf(from: string, spec: string): { feature: string; surface: string } | null {
  if (spec.startsWith("@/features/")) {
    const parts = spec.slice("@/features/".length).split("/");
    return { feature: parts[0] ?? "", surface: parts.slice(1).join("/") };
  }
  if (!spec.startsWith(".")) return null;
  const rel = relative(FEATURES, resolve(dirname(from), spec));
  if (rel.startsWith("..")) return null;
  const parts = rel.split("/");
  return { feature: parts[0], surface: parts.slice(1).join("/") };
}

/** 把注释和字符串内容抹成空格,**长度不变** —— 后面按位置回看关键字时下标还对得上。 */
function blanked(text: string): { code: string; strings: { at: number; value: string }[] } {
  const out = text.split("");
  const strings: { at: number; value: string }[] = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i];
    const next = text[i + 1];
    if (ch === "/" && next === "/") {
      while (i < text.length && text[i] !== "\n") out[i++] = " ";
      continue;
    }
    if (ch === "/" && next === "*") {
      out[i++] = " ";
      out[i++] = " ";
      while (i < text.length && !(text[i] === "*" && text[i + 1] === "/")) out[i++] = " ";
      if (i < text.length) {
        out[i++] = " ";
        out[i++] = " ";
      }
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      const quote = ch;
      const at = i;
      i += 1;
      let value = "";
      while (i < text.length && text[i] !== quote) {
        if (text[i] === "\\") {
          value += text[i] + (text[i + 1] ?? "");
          i += 2;
          continue;
        }
        value += text[i];
        out[i] = " ";
        i += 1;
      }
      i += 1;
      if (quote !== "`") strings.push({ at, value });
      continue;
    }
    i += 1;
  }
  return { code: out.join(""), strings };
}

function importsOf(text: string): string[] {
  const { code, strings } = blanked(text);
  return strings
    .filter(({ at }) => /\b(?:from|import)\s*$/.test(code.slice(Math.max(0, at - 300), at)))
    .map(({ value }) => value);
}

/** 一条跨 feature 依赖落在清单里的哪个条目;`.css` 不算代码依赖。 */
function surfaceKey(spec: string): string {
  return spec.replace(/\.tsx?$/, "").replace(/\/index$/, "");
}

describe("feature 边界", () => {
  it("跨 feature 引的模块必须在 featureSurface.json 里声明过", () => {
    const offenders: string[] = [];
    for (const path of sources(SRC)) {
      const own = featureOf(path);
      for (const spec of importsOf(readFileSync(path, "utf8"))) {
        const target = targetOf(path, spec);
        if (!target?.feature || target.feature === own) continue;
        if (spec.endsWith(".css")) continue;
        const key = surfaceKey(target.surface);
        if ((MANIFEST[target.feature] ?? []).includes(key)) continue;
        offenders.push(
          `${relative(SRC, path)} → ${spec}  (要引 ${target.feature} 的这个模块,` +
            `先写进 design/featureSurface.json 的 "${target.feature}";或者问一句:它该不该沉到 components/ lib/ api/)`,
        );
      }
    }
    expect(offenders, "跨 feature 引了没声明过的模块").toEqual([]);
  });

  it("清单里没有多余的条目", () => {
    const used = new Set<string>();
    for (const path of sources(SRC)) {
      const own = featureOf(path);
      for (const spec of importsOf(readFileSync(path, "utf8"))) {
        const target = targetOf(path, spec);
        if (!target?.feature || target.feature === own || spec.endsWith(".css")) continue;
        used.add(`${target.feature}:${surfaceKey(target.surface)}`);
      }
    }
    const stale = Object.entries(MANIFEST)
      .flatMap(([feature, paths]) => paths.map((path) => `${feature}:${path}`))
      .filter((entry) => !used.has(entry));
    expect(stale, "这些声明已经没人用了,从 featureSurface.json 里删掉").toEqual([]);
  });
});
