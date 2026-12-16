/** @vitest-environment jsdom */
import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Job } from "@/api/client";

vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("@/lib/assetQueries", () => ({ useAssetDetails: () => ({ byId: new Map() }) }));
vi.mock("@/components/app/image-preview", () => ({ useImagePreview: () => ({ openImagePreview: vi.fn() }) }));

import { JobResult } from "./JobResult";

describe("任务详情里的导出语义质检", () => {
  it("展示 verdict、摘要和具体问题，而不是只藏在 job.result 里", () => {
    const job = {
      id: "job-1",
      status: "succeeded",
      result: {
        asset_id: "export-1",
        semantic_qa: {
          status: "ok",
          verdict: "warn",
          summary: "字幕挡住了主体",
          issues: [{ severity: "high", code: "subtitle_occluded", at_seconds: 1.25, note: "底部字幕遮住人脸" }],
        },
      },
    } as unknown as Job;
    const { container } = render(<JobResult job={job} />);

    const notice = container.querySelector("[data-job-semantic-qa]");
    expect(notice?.getAttribute("data-job-semantic-qa")).toBe("warn");
    expect(screen.getByText("jobDetailSemanticQa")).toBeTruthy();
    expect(screen.getByText("jobDetailSemanticQaWarn")).toBeTruthy();
    expect(screen.getByText("字幕挡住了主体")).toBeTruthy();
    expect(notice?.textContent).toContain("1.25s");
    expect(notice?.textContent).toContain("底部字幕遮住人脸");
  });

  it("没有视觉连接时 skipped 不占结果区", () => {
    const job = {
      id: "job-2",
      status: "succeeded",
      result: { asset_id: "export-2", semantic_qa: { status: "skipped", reason: "no_vision_provider" } },
    } as unknown as Job;
    const { container } = render(<JobResult job={job} />);
    expect(container.querySelector("[data-job-semantic-qa]")).toBeNull();
  });
});
