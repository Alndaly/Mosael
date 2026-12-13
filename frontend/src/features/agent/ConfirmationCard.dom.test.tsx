/** @vitest-environment jsdom */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { describe, expect, it, vi } from "vitest";

import type { Confirmation } from "@/api/client";

vi.mock("@/app/preferences", () => ({
  useI18n: () => (key: string) => key,
  usePreferences: () => ({ locale: "zh-CN" }),
}));

import { ConfirmationCard } from "@/features/agent/ConfirmationCard";
import { PREVIEW_LINES } from "@/features/agent/StructuredFields";

/** 截图里那张:运行 Manim 的「自定义动画」,一段二十行的 Python。 */
const MANIM = Array.from({ length: 20 }, (_, index) => (index === 0 ? "import numpy as np" : `line_${index} = ${index}`)).join("\n");

function card(overrides: Partial<Confirmation> = {}): Confirmation {
  return {
    id: "c1",
    workspace_id: "w1",
    session_id: "s1",
    tool: "plugin__manim__custom_animation",
    writes: ["assets"],
    permission: "external",
    summary: "运行插件工具「Manim 自定义动画」(连接「Manim 教学动画」),参数:`code=import numpy as np…`  ⚠️ 会在你的电脑上运行代码",
    headline: "运行插件工具「Manim 自定义动画」(连接「Manim 教学动画」)",
    warning: "会在你的电脑上运行代码",
    always_asks: false,
    choices: {},
    summary_key: "confirm_runPluginTool",
    summary_params: {},
    payload: {
      arguments: { code: MANIM, fps: 30, filename: "scene.mp4" },
      instance_id: "i1",
      tool_name: "custom_animation",
      tool_label: "Manim 自定义动画",
      connection: "Manim 教学动画",
      effects: "local-code",
    },
    status: "pending",
    result: {},
    error: null, error_summary: null, error_detail: null, error_hint: null,
    requested_by: "agent",
    decision_mode: "manual",
    decided_by: null,
    created_at: "2026-10-01T00:00:00Z",
    resolved_at: null,
    ...overrides,
  };
}

function renderCard(item: Confirmation, extra: Partial<React.ComponentProps<typeof ConfirmationCard>> = {}) {
  return render(
    <ConfirmationCard item={item} eyebrow="智能体请求" actions={<button type="button">允许一次</button>} {...extra} />,
  );
}

describe("确认卡的层级", () => {
  it("标题用去掉后果与参数摘要的 headline,后果单独成一条提示", () => {
    const { container } = renderCard(card());
    const title = container.querySelector("article > p")!;
    expect(title.textContent).toBe("运行插件工具「Manim 自定义动画」(连接「Manim 教学动画」)");
    const notice = screen.getByRole("note");
    expect(notice.textContent).toBe("会在你的电脑上运行代码");
    //: 头部那一行只有请求方和徽标 —— 标题、警告不再和它们挤在一行。
    expect(container.querySelector("header")!.textContent).toBe("智能体请求permExternal");
  });

  it("老卡没有 headline 就用 summary", () => {
    const { container } = renderCard(card({ headline: "", warning: "", summary: "老卡的原话" }));
    expect(container.querySelector("article > p")!.textContent).toBe("老卡的原话");
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("未识别的外部卡没有摘要时也显示工具名和原始数据，不留空白", () => {
    const { container } = renderCard(card({
      tool: "new_external_action",
      headline: "",
      summary: "",
      warning: "",
      payload: { path: "/tmp/report.txt" },
    }));
    expect(container.querySelector("article > p")!.textContent).toBe("new_external_action");
    expect(container.querySelector("dl")!.textContent).toContain("/tmp/report.txt");
    expect(container.querySelector("details pre")).not.toBeNull();
  });

  it("窄对话栏里不横向溢出:网格列可压缩、标题可断行、请求方一行截断", () => {
    const { container } = renderCard(card());
    const article = container.querySelector("article")!;
    expect(article.className).toContain("min-w-0");
    expect(article.className).toContain("grid-cols-[minmax(0,1fr)]");
    const title = container.querySelector("article > p")!;
    expect(title.className).toContain("[overflow-wrap:anywhere]");
    expect(title.className).not.toContain("whitespace-nowrap");
    expect(container.querySelector("header > span")!.className).toContain("truncate");
    //: 参数表的值一列可以断行,键那一列最多占四成。
    expect(container.querySelector("dl")!.className).toContain("grid-cols-[fit-content(40%)_minmax(0,1fr)]");
    expect(container.querySelector("dd")!.className).toContain("[overflow-wrap:anywhere]");
  });
});

describe("参数", () => {
  it("短参数是键值两列;工具名、连接、后果、实例 id 已在卡上别处,不重复列", () => {
    const { container } = renderCard(card());
    const keys = [...container.querySelectorAll("dt")].map((node) => node.textContent);
    expect(keys).toEqual(["fps", "filename"]);
    expect([...container.querySelectorAll("dd")].map((node) => node.textContent)).toEqual(["30", "scene.mp4"]);
  });

  it("代码参数还原真实换行,标着语言和总行数,默认只露前几行", () => {
    const { container } = renderCard(card());
    const block = container.querySelector("[data-field='code']")!;
    expect(block.textContent).toContain("python · confirmLineCount");
    const code = block.querySelector("pre")!;
    //: 真的换行,不是 JSON 转义出来的两个字符 `\` `n`。
    expect(code.textContent).toContain("import numpy as np\nline_1 = 1");
    expect(code.textContent).not.toContain("\\n");
    expect(code.textContent!.split("\n")).toHaveLength(PREVIEW_LINES);
    expect(code.textContent).not.toContain("line_19");
  });

  it("点开看全部,再点收起", () => {
    const { container } = renderCard(card());
    const toggle = screen.getByRole("button", { name: "confirmShowAll" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    const code = container.querySelector("[data-field='code'] pre")!;
    expect(code.textContent!.split("\n")).toHaveLength(20);
    expect(code.textContent).toContain("line_19 = 19");
    expect(screen.getByRole("button", { name: "confirmCollapse" }).getAttribute("aria-expanded")).toBe("true");
  });

  it("短的多行文本不折叠,也没有展开按钮", () => {
    renderCard(card({ payload: { prompt: "第一行\n第二行" } }));
    expect(screen.queryByRole("button", { name: "confirmShowAll" })).toBeNull();
  });

  it("原始数据还在,一字不少", () => {
    const { container } = renderCard(card());
    const raw = container.querySelector("details pre")!;
    expect(JSON.parse(raw.textContent!)).toEqual(card().payload);
  });
});

describe("终态", () => {
  it.each([
    ["executed", "confirmStatusExecuted"],
    ["rejected", "confirmStatusRejected"],
    ["approved", "confirmStatusApproved"],
  ])("%s:不再有按钮、后果提示和参数,只剩一行状态", (status, label) => {
    const { container } = renderCard(card({ status }));
    expect(screen.queryByText("允许一次")).toBeNull();
    expect(screen.queryByRole("note")).toBeNull();
    expect(container.querySelector("dl")).toBeNull();
    expect(screen.getByRole("status").textContent).toContain(label);
  });

  it("执行失败:全应用那一份失败展示(一行档),那一句是后端摘好的,可以移走", () => {
    const dismiss = vi.fn();
    renderCard(card({ status: "failed", error: "manim 没装", error_summary: "manim 没装" }), { onDismiss: dismiss });
    const failure = screen.getByRole("group", { name: "confirmStatusFailed" });
    expect(failure.getAttribute("data-failure-size")).toBe("inline");
    expect(failure.querySelector("[data-failure-summary]")!.textContent).toBe("manim 没装");
    expect(failure.querySelector("[data-failure-more]"), "本来就是一句话:没有详情可点").toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "confirmDismiss" }));
    expect(dismiss).toHaveBeenCalledOnce();
  });

  it("长原因:卡上是后端摘好的那一句,整句原文在点开的「详情」里 —— 不再在卡上折一大段", async () => {
    const reason = Array.from({ length: 30 }, (_, index) => `节点 n${index} 缺少必填项「提示词」`).join(";") + "。最后一句才说怎么修。";
    renderCard(card({ status: "failed", error: reason, error_summary: "节点 n0 缺少必填项「提示词」…", error_detail: reason }));
    const failure = screen.getByRole("group", { name: "confirmStatusFailed" });
    expect(failure.textContent).not.toContain("最后一句才说怎么修");
    fireEvent.click(failure.querySelector<HTMLButtonElement>("[data-failure-more]")!);
    const detail = (await screen.findByText(reason)).closest("[data-failure-detail]");
    expect(detail, "点开的详情里是整句原文").not.toBeNull();
  });
});

describe("风险徽标按档位取色", () => {
  it.each([
    ["external", "danger"],
    ["destroy", "danger"],
    ["ai-cost", "caution"],
    ["render-cost", "caution"],
    ["edit", "neutral"],
    //: 不认识的档按最重的算 —— 授权界面上认不出来不等于没事。
    ["something-new", "danger"],
  ])("%s → %s", (permission, tone) => {
    const { container } = renderCard(card({ permission }));
    const badge = container.querySelector("[data-tone]")!;
    expect(badge.getAttribute("data-tone")).toBe(tone);
    expect(badge.className).toContain("shrink-0");
    expect(badge.className).toContain("whitespace-nowrap");
  });

  it("后果提示和徽标同一个色调:花钱的是提醒色,不是报错色", () => {
    renderCard(card({ permission: "ai-cost", warning: "会产生费用或占用付费算力" }));
    expect(screen.getByRole("note").className).toContain("var(--warning)");
  });
});

describe("Computer Use 的卡(ADR 0123)", () => {
  const act = (choices: Record<string, boolean>) =>
    card({
      tool: "computer_act",
      headline: "在「Notes」里按顺序做 2 步:点 「Save (Button)」、按 Return",
      warning: "",
      choices,
      payload: {
        target: { app: "Notes" },
        frame_id: "f1",
        steps: [{ do: "click", ref: "e1" }, { do: "press", key: "Return" }],
        _app: "Notes",
        keep_app: true,
      },
    });

  it("只放「做完之前允许继续操作」这个开关，不画坐标和 ref 的参数表", () => {
    const { container } = renderCard(act({ keep_app: true }));
    const keep = container.querySelector('[data-slot="computer-card-keep-app"]')!;
    expect(keep.textContent).toBe("computerCardKeepApp");
    expect(keep.querySelector('[role="checkbox"]')!.getAttribute("aria-checked")).toBe("true");
    expect(container.querySelector("dl")).toBeNull();
  });

  it("拨掉开关，卡持有的值跟着变(批准时一起带走)", () => {
    const { container } = renderCard(act({ keep_app: true }));
    const box = container.querySelector('[data-slot="computer-card-keep-app"] [role="checkbox"]')!;
    fireEvent.click(box);
    expect(box.getAttribute("aria-checked")).toBe("false");
  });

  it("后端没给这个开关就不画", () => {
    const { container } = renderCard(act({}));
    expect(container.querySelector('[data-slot="computer-card-keep-app"]')).toBeNull();
  });
});

describe("本机命令的卡(ADR 0125 决定 6)", () => {
  const command = (payload: Record<string, unknown>, choices: Record<string, boolean> = { allow_prefix: false }) =>
    card({
      tool: "host_run_command",
      headline: "在本机运行命令「pnpm test --filter web」(工作目录:/Users/me/Documents/Mosael/app)",
      warning: "",
      choices,
      payload: {
        command: "pnpm",
        args: ["test", "--filter", "web"],
        cwd: "/Users/me/Documents/Mosael/app",
        _cwd: "/Users/me/Documents/Mosael/app",
        _root: "/Users/me/Documents/Mosael",
        allow_prefix: false,
        ...payload,
      },
    });

  it("写出要放开的前缀和信任目录,开关缺省关", () => {
    const { container } = renderCard(command({ _prefix: ["pnpm", "test"] }));
    const allow = container.querySelector('[data-slot="host-command-allow-prefix"]')!;
    expect(allow.textContent).toBe("hostCommandAllowPrefix");
    expect(allow.querySelector('[role="checkbox"]')!.getAttribute("aria-checked")).toBe("false");
  });

  it("勾上之后卡持有的值跟着变(批准时一起带走)", () => {
    const { container } = renderCard(command({ _prefix: ["pnpm", "test"] }));
    const box = container.querySelector('[data-slot="host-command-allow-prefix"] [role="checkbox"]')!;
    fireEvent.click(box);
    expect(box.getAttribute("aria-checked")).toBe("true");
  });

  it("后端给不出前缀的命令,卡上没有这个开关", () => {
    const { container } = renderCard(command({}));
    expect(container.querySelector('[data-slot="host-command-allow-prefix"]')).toBeNull();
  });
});

describe("计划卡(「先计划」档,ADR 0125 决定 6)", () => {
  const plan = "# 修掉登录 bug\n\n1. 读 `auth.py`\n2. 改判空\n3. 跑测试";
  const planCard = (payload: Record<string, unknown>) =>
    card({ tool: "propose_plan", headline: "批准这份计划并开始执行:修掉登录 bug", warning: "", always_asks: true, writes: ["agent_sessions"], payload });

  it("整份计划按 Markdown 摊开,不收进原始数据(Markdown 引擎懒加载,不进首屏)", async () => {
    const { container } = renderCard(planCard({ plan }));
    await waitFor(() => expect(container.querySelector('[data-slot="plan-preview"] h1')).not.toBeNull());
    const preview = container.querySelector('[data-slot="plan-preview"]')!;
    expect(preview.querySelector("h1")?.textContent).toBe("修掉登录 bug");
    expect(preview.querySelectorAll("li")).toHaveLength(3);
  });

  it("没有计划正文就不画这一块", async () => {
    const { container } = renderCard(planCard({}));
    await import("@/features/agent/PlanPreview");
    await act(async () => {});
    expect(container.querySelector('[data-slot="plan-preview"]')).toBeNull();
  });
});
