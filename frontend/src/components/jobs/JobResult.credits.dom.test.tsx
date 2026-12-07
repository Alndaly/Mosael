/** @vitest-environment jsdom */
import React from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Job } from "@/api/client";

const saved = vi.hoisted(() => [] as { blob: Blob; filename: string }[]);
vi.mock("@/app/preferences", () => ({ useI18n: () => (key: string) => key }));
vi.mock("@/lib/assetQueries", () => ({ useAssetDetails: () => ({ byId: new Map() }) }));
vi.mock("@/components/app/image-preview", () => ({ useImagePreview: () => ({ openImagePreview: vi.fn() }) }));
vi.mock("@/lib/download", () => ({ saveBlobToDisk: (blob: Blob, filename: string) => saved.push({ blob, filename }) }));

import { JobResult } from "./JobResult";

/** 导出用到了网络素材:结果里的署名除了摊在详情里,还能单独存成一份文件,发布时贴进简介(ADR 0117 §6)。 */
describe("导出结果里的素材署名", () => {
  it("下载的是一份纯文本署名清单", async () => {
    const job = {
      id: "job-1",
      status: "succeeded",
      result: {
        asset_id: "export-1",
        credits: [{ provider: "pexels", title: "Sea", creator: "Ann", license: "Pexels License", page_url: "https://p/1" }],
      },
    } as unknown as Job;
    render(<JobResult job={job} />);

    expect(screen.getByRole("link", { name: "Sea" }).getAttribute("href")).toBe("https://p/1");
    fireEvent.click(screen.getByRole("button", { name: /jobDetailCreditsDownload/ }));

    expect(saved).toHaveLength(1);
    expect(saved[0].filename).toBe("jobDetailCreditsFile");
    expect(await saved[0].blob.text()).toBe("jobDetailCredits\n\nSea · Ann · Pexels License\nhttps://p/1\n");
  });
});
