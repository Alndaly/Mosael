/**
 * 渲染了 sonner `<Toaster>` 的测试文件都调 `installToasterTimers()`,不然 sonner 卸载时不清的计时器会在 jsdom 拆掉后才响。
 *
 * 那个计时器响在测试文件跑完之后:用例全绿,Vitest 却报一条「ReferenceError: window is not defined」的 unhandled error,
 * 整轮 `test / frontend` 红;本机 worker 往往先退出,复现不出来(main 上连红过两次,见 frontend/src/test/toaster.ts 的说明)。
 * 在用例里「等提示条从 DOM 里消失」不够 —— 同一条提示走两次会排两个计时器,DOM 清空时第二个还在路上。
 */
// 这条测试是一道**棘轮**:它进 docs/CONVENTIONS.md 的清单,由 scripts/sync-ratchet-docs.py 生成。
export const RATCHET = true;
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

import { describe, expect, it } from "vitest";

import { blankComments } from "@/design/jsxSource";

const SRC = join(import.meta.dirname, "..");

//: 渲染 sonner 的 Toaster:直接用它,或用包着它的 AppToaster
const RENDERS_TOASTER = /<(?:App)?Toaster\b/;
const INSTALLS_TIMERS = /^installToasterTimers\(\);$/m;

//: 只看 DOM 测试:能渲染组件的只有它们(design/ 下的源码扫描测试会在字符串里提到 <AppToaster>)
function domTestFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((entry) => {
    const path = join(dir, entry);
    if (statSync(path).isDirectory()) return domTestFiles(path);
    return /\.dom\.test\.tsx?$/.test(entry) ? [path] : [];
  });
}

function rendersToaster(path: string): boolean {
  return RENDERS_TOASTER.test(blankComments(readFileSync(path, "utf8")));
}

describe("渲染 Toaster 的测试收得干净", () => {
  it("每个渲染 Toaster 的测试文件都在顶层调 installToasterTimers()", () => {
    const offenders = domTestFiles(SRC)
      .filter(rendersToaster)
      .filter((path) => !INSTALLS_TIMERS.test(readFileSync(path, "utf8")))
      .map((path) => relative(SRC, path));
    expect(offenders, "在文件顶层加一行 installToasterTimers()(@/test/toaster)").toEqual([]);
  });

  it("扫得到东西 —— 别变成空转", () => {
    expect(rendersToaster(join(SRC, "components", "app", "toastMirror.dom.test.tsx"))).toBe(true);
  });
});
