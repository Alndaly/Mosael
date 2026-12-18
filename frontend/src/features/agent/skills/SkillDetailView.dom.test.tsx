/** @vitest-environment jsdom */
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { AgentSkillDetail } from "@/api/client";

vi.mock("@/app/preferences", async () => {
  const { messages } = await import("@/app/messages");
  return {
    useI18n: () => (key: keyof (typeof messages)["zh-CN"]) => messages["zh-CN"][key] ?? key,
    usePreferences: () => ({ locale: "zh-CN" }),
  };
});

import { SkillDetailView } from "@/features/agent/skills/SkillDetailView";

afterEach(cleanup);

const skill: AgentSkillDetail = {
  ref: "hyperframes",
  name: "hyperframes",
  title: "HyperFrames 视频制作",
  description: "用 HTML 合成并逐帧渲染视频。",
  source: "builtin",
  source_label: "内置",
  origin: "builtin",
  enabled: true,
  editable: false,
  problem: "",
  argument_hint: "",
  invocation: "auto",
  license: "",
  compatibility: "",
  allowed_tools: "",
  body: "正文",
  files: [
    { path: "SKILL.md", size: 20, script: false, text: "# HyperFrames\n正文", binary: false },
    { path: "assets/frame-presets/theme-0/FRAME.md", size: 10, script: false, text: "preset 0", binary: false },
    { path: "scripts/plugin-cli.mjs", size: 12, script: true, text: "console.log(1)", binary: false },
  ],
};

describe("技能详情弹窗的两栏视图", () => {
  it("默认展示 SKILL.md 原文,文件按目录折在左侧", () => {
    render(<SkillDetailView skill={skill} files={skill.files ?? []} />);
    expect(screen.getByText("HyperFrames 视频制作")).toBeInTheDocument();
    expect(screen.getByText("已启用")).toBeInTheDocument();
    expect(document.querySelector("[data-skill-file='SKILL.md']")?.textContent).toContain("正文");
    expect(document.querySelector("[data-skill-folder='assets']")).toBeTruthy();
    expect(screen.queryByTitle("assets/frame-presets/theme-0/FRAME.md")).toBeNull();
  });

  it("代码区默认自动换行,也可以切换为不换行", () => {
    render(<SkillDetailView skill={skill} files={skill.files ?? []} />);
    const wrap = screen.getByRole("button", { name: "自动换行" });
    expect(wrap).toHaveAttribute("aria-pressed", "true");
    expect(document.querySelector("[data-skill-file='SKILL.md'] .whitespace-pre-wrap")).toBeTruthy();
    fireEvent.click(wrap);
    expect(wrap).toHaveAttribute("aria-pressed", "false");
    expect(document.querySelector("[data-skill-file='SKILL.md'] .whitespace-pre")).toBeTruthy();
  });

  it("展开目录并选择文件后右侧切到那份文件", () => {
    render(<SkillDetailView skill={skill} files={skill.files ?? []} />);
    fireEvent.click(document.querySelector("[data-skill-folder='assets'] button")!);
    fireEvent.click(document.querySelector("[data-skill-folder='assets/frame-presets'] button")!);
    fireEvent.click(document.querySelector("[data-skill-folder='assets/frame-presets/theme-0'] button")!);
    fireEvent.click(screen.getByText("FRAME.md"));
    expect(document.querySelector("[data-skill-file='assets/frame-presets/theme-0/FRAME.md']")?.textContent).toContain("preset 0");
    fireEvent.click(document.querySelector("[data-skill-folder='scripts'] button")!);
    fireEvent.click(screen.getByText("plugin-cli.mjs"));
    expect(document.querySelector("[data-skill-file='scripts/plugin-cli.mjs']")?.textContent).toContain("console.log(1)");
    expect(screen.getByText("脚本 · 需确认执行")).toBeInTheDocument();
    expect(document.querySelector("[data-skill-file='scripts/plugin-cli.mjs'] span[style*='color']")).toBeTruthy();
  });
});
