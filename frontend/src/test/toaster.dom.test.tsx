/** @vitest-environment jsdom */

/**
 * `installToasterTimers` 收住的正是 sonner 卸载后还挂着的那个计时器:点了提示条上的按钮(sonner 自己开始收)、
 * 再 `toast.dismiss()`(收尾时的常规动作),卸载之后它还在 —— 而且在假时钟手里,收尾能整批丢掉。
 * 这条红了,说明 sonner 的计时器不再走 `setTimeout`(或不再漏),回头看 frontend/src/test/toaster.ts 还要不要。
 */
import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Toaster, toast } from "sonner";
import { describe, expect, it, vi } from "vitest";

import { installToasterTimers } from "@/test/toaster";

installToasterTimers();

describe("sonner 卸载后还挂着的计时器", () => {
  it("点了按钮再 dismiss:卸载后计时器还在,但在假时钟手里", async () => {
    render(<Toaster />);
    act(() => void toast("发现新版本", { action: { label: "查看", onClick: () => undefined } }));
    await userEvent.setup().click(await screen.findByRole("button", { name: "查看" }));
    act(() => void toast.dismiss());
    //: 等 dismiss 那一帧落到 Toaster 上、给同一条再排一次卸载
    await act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));
    cleanup();
    expect(vi.getTimerCount()).toBeGreaterThan(0);
  });
});
