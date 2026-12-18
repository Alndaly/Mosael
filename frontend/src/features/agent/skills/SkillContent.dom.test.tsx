/** @vitest-environment jsdom */
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("@/app/preferences", async () => {
  const { messages } = await import("@/app/messages");
  return {
    useI18n: () => (key: keyof (typeof messages)["zh-CN"]) => messages["zh-CN"][key] ?? key,
    usePreferences: () => ({ locale: "zh-CN" }),
  };
});

import { SkillContent } from "@/features/agent/skills/SkillContent";

afterEach(cleanup);

describe("技能详情里的文件树", () => {
  const many = [
    { path: "SKILL.md", size: 20, text: "正文", binary: false },
    ...Array.from({ length: 9 }, (_, index) => ({
      path: `assets/frame-presets/theme-${index}/FRAME.md`,
      size: 10,
      text: `preset ${index}`,
      binary: false,
    })),
  ];

  it("文件多时按目录折叠,根目录 SKILL.md 仍然直接显示", () => {
    render(<SkillContent head={{ description: "说明" }} files={many} />);
    expect(screen.getByText("SKILL.md")).toBeInTheDocument();
    expect(document.querySelector("[data-slot='skill-content']")?.textContent).toContain("10 个文件 · 110 B");
    expect(document.querySelector("[data-skill-folder='assets']")).toBeTruthy();
    expect(document.querySelector("[data-skill-file='assets/frame-presets/theme-0/FRAME.md']")).toBeNull();
    expect(screen.getByRole("button", { name: "全部展开" })).toBeInTheDocument();
  });

  it("展开目录与全部展开都能看到深层文件", () => {
    render(<SkillContent head={{ description: "说明" }} files={many} />);
    fireEvent.click(document.querySelector("[data-skill-folder='assets'] button")!);
    fireEvent.click(document.querySelector("[data-skill-folder='assets/frame-presets'] button")!);
    fireEvent.click(document.querySelector("[data-skill-folder='assets/frame-presets/theme-0'] button")!);
    expect(screen.getByText("assets/frame-presets/theme-0/FRAME.md")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "全部展开" }));
    expect(screen.getByText("assets/frame-presets/theme-8/FRAME.md")).toBeInTheDocument();
  });
});
