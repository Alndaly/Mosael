import { act, cleanup } from "@testing-library/react";
import { toast } from "sonner";
import { afterEach, beforeEach, vi } from "vitest";

/**
 * 渲染了 sonner `<Toaster>`(含 `AppToaster`)的测试文件,在文件顶层调一次。
 *
 * sonner 有一个卸载时**不清**的计时器:提示条开始走(点了上面的按钮、到点自动关、`toast.dismiss`)时排一个 200ms 的
 * `setTimeout`,到点把它从列表里摘掉(`deleteToast` → `removeToast` → `setToasts`)。同一条提示走两次就排两个 —— 例如
 * 用例里点了「查看」(sonner 自己开始收),收尾再 `toast.dismiss()`(它在 sonner 的全局表里还算亮着)。第一个到点、DOM
 * 清空了,第二个还在路上;测试文件跑完、jsdom 拆掉之后它才响,React 的 `setState` 去读 `window.event`,Vitest 记成
 * 「ReferenceError: window is not defined」的 unhandled error,整轮红 —— 而本机 worker 往往在它响之前就退出了,复现不出来。
 *
 * 所以这里不去「等 DOM 清空」(那只等到第一个),而是让 sonner 的计时器从头就走假时钟:
 * - `shouldAdvanceTime` 让假时钟随真实时间往前走,`waitFor` / `findBy*` / user-event 照常用,用例不必手推时间;
 * - 收尾先卸载(之后 sonner 再排不出新的计时器),再把 sonner 的全局表清掉、把它留下的计时器整批丢掉,最后换回真计时器。
 *
 * 文件里自己的 `afterEach` 先跑(钩子按注册顺序倒着跑),它里面要等的东西照样有时钟推着。
 * `frontend/src/design/toasterTimers.test.ts` 守着:渲染 Toaster 的测试文件都得调它。
 */
export function installToasterTimers(): void {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
  });
  afterEach(() => {
    cleanup();
    act(() => void toast.dismiss());
    vi.clearAllTimers();
    vi.useRealTimers();
  });
}
