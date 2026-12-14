/** @vitest-environment jsdom */
/**
 * 编码沙箱落回真目录那张卡(`sandbox_apply`,ADR 0126 决定 5):要批的是**整份 diff**,逐个文件摊开 ——
 * 路径、新增 / 修改 / 删除、diff 本身;真目录里拷出来之后又被改过的写明「批了也不覆盖」;二进制只写大小;不画通用参数表。
 */
import { render } from "@testing-library/react";
import React from "react";
import { describe, expect, it, vi } from "vitest";

import type { Confirmation } from "@/api/client";

vi.mock("@/app/preferences", async () => {
  const { messages } = await import("@/app/messages");
  const zh = messages["zh-CN"] as Record<string, string>;
  return { useI18n: () => (key: string) => zh[key] ?? key, usePreferences: () => ({ locale: "zh-CN" }) };
});

import { ConfirmationCard } from "@/features/agent/ConfirmationCard";

const FILES = [
  { path: "README.md", status: "modified", diff: "--- a/README.md\n+++ b/README.md\n@@ -1 +1 @@\n-# old\n+# new\n", binary: false, conflict: true, after: "h1", size: 6 },
  { path: "src/app.py", status: "modified", diff: "--- a/src/app.py\n+++ b/src/app.py\n@@ -1,2 +1,2 @@\n def add(a, b):\n-    return a - b\n+    return a + b\n", binary: false, conflict: false, after: "h2", size: 30 },
  { path: "logo.png", status: "added", diff: "", binary: true, conflict: false, after: "h3", size: 2048 },
  { path: "old.txt", status: "deleted", diff: "--- a/old.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-gone\n", binary: false, conflict: false, after: null, size: 0 },
];

function card(): Confirmation {
  return {
    id: "c1", workspace_id: "w1", session_id: "s1", tool: "sandbox_apply", permission: "edit", writes: [],
    summary: "把沙箱副本里改的 4 个文件写回 /Users/me/proj", headline: "把沙箱副本里改的 4 个文件写回 /Users/me/proj",
    warning: null, always_asks: false, choices: {},
    summary_key: "confirm_sandboxApply", summary_params: {},
    payload: { sandbox_id: "abc", paths: [], _source: "/Users/me/proj", _files: FILES },
    status: "pending", result: {}, error: null, error_summary: null, error_detail: null, error_hint: null,
    requested_by: "pi-agent", decision_mode: "manual", decided_by: null, created_at: "2026-12-14T00:00:00Z", resolved_at: null,
  } as Confirmation;
}

describe("落回真目录那张卡", () => {
  it("逐个文件:路径、改法、整份 diff;冲突写明不覆盖,二进制只写大小", () => {
    const { container } = render(<ConfirmationCard item={card()} eyebrow="智能体请求" />);
    const rows = [...container.querySelectorAll<HTMLElement>("[data-sandbox-file]")];
    expect(rows.map((row) => row.dataset.sandboxFile)).toEqual(["README.md", "src/app.py", "logo.png", "old.txt"]);
    expect(rows.map((row) => row.querySelector("span")?.textContent)).toEqual(["README.md修改", "src/app.py修改", "logo.png新增", "old.txt删除"]);
    expect(rows[0].textContent).toContain("批了也不会覆盖它");
    expect(rows[1].textContent).not.toContain("批了也不会覆盖它");
    expect(rows[1].textContent).toContain("+    return a + b");
    expect(rows[2].textContent).toContain("二进制文件,2 KB");
    expect(container.querySelector("dl"), "通用的参数表不画了").toBeNull();
  });
});
