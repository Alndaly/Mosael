/** @vitest-environment jsdom */
import { cleanup, render, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { AgentMarkdown } from "./Markdown";

afterEach(cleanup);

it("智能体回复里的长表格按全高排,不套一层内部滚动框", async () => {
  const rows = Array.from({ length: 40 }, (_, i) => `| ${i + 1} | 内容 ${i + 1} |`).join("\n");
  const view = render(<AgentMarkdown>{`| 序号 | 内容 |\n| --- | --- |\n${rows}`}</AgentMarkdown>);
  await waitFor(() => expect(view.container.querySelector("table")).not.toBeNull());
  const box = view.container.querySelector("table")!.parentElement!;
  expect(box.style.maxHeight).toBe("");
});
