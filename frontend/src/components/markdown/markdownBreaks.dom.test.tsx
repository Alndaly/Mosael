/** @vitest-environment jsdom */
import { cleanup, render } from "@testing-library/react";
import React from "react";
import { afterEach, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { AgentMarkdown } from "./Markdown";

afterEach(cleanup);

it("单换行在对话里保留成换行，不把所有句子折成一段", () => {
  const view = render(<AgentMarkdown>{"第一行\n第二行\n\n第三段"}</AgentMarkdown>);
  expect(view.container.querySelectorAll("br").length).toBeGreaterThanOrEqual(1);
  expect(view.container.textContent).toContain("第三段");
});
