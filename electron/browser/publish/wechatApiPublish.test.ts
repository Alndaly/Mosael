import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";

import { afterEach, describe, expect, it, vi } from "vitest";

import type { BackendTask } from "./publishBackend";
import { isWechatApiTask, publishWechatArticleViaApi } from "./wechatApiPublish";

const tempDirs: string[] = [];

afterEach(async () => {
  await Promise.all(tempDirs.splice(0).map((dir) => rm(dir, { recursive: true, force: true })));
});

function task(overrides: Partial<BackendTask> = {}): BackendTask {
  return {
    id: "t1",
    account_id: "a1",
    account_name: "公众号",
    platform: "wechat-official",
    proxy: null,
    api_config: { app_id: "wx-app", app_secret: "wx-secret" },
    content_kind: "article",
    body: "## 标题\n\n正文\n\nMOSAEL_WX_IMAGE_img1",
    inline_media: {},
    title: "文章标题",
    tags: [],
    description: "",
    short_title: "",
    media_paths: [],
    options: { theme: "minimal", author: "七月", digest: "摘要" },
    status: "running",
    ...overrides,
  };
}

describe("公众号 API 直连草稿", () => {
  it("识别仅同时配置 AppID/AppSecret 的公众号文章任务", () => {
    expect(isWechatApiTask(task())).toBe(true);
    expect(isWechatApiTask(task({ api_config: {} }))).toBe(false);
    expect(isWechatApiTask(task({ platform: "bilibili" }))).toBe(false);
    expect(isWechatApiTask(task({ content_kind: "video" }))).toBe(false);
  });

  it("上传封面与正文图并创建草稿，返回 media_id", async () => {
    const dir = await mkdtemp(path.join(tmpdir(), "mosael-wx-api-"));
    tempDirs.push(dir);
    const cover = path.join(dir, "cover.png");
    const inline = path.join(dir, "inline.png");
    await writeFile(cover, Buffer.from([1, 2, 3]));
    await writeFile(inline, Buffer.from([4, 5, 6]));
    const fetchMock = vi.fn(async (input: string) => {
      if (input.includes("/cgi-bin/token")) return new Response(JSON.stringify({ access_token: "tok", expires_in: 7200 }));
      if (input.includes("/material/add_material")) return new Response(JSON.stringify({ media_id: "cover-media" }));
      if (input.includes("/media/uploadimg")) return new Response(JSON.stringify({ url: "https://mmbiz.qpic.cn/inline.png" }));
      if (input.includes("/draft/add")) return new Response(JSON.stringify({ media_id: "draft-media" }));
      return new Response(JSON.stringify({ errcode: 404, errmsg: "unknown" }));
    });

    const post = await publishWechatArticleViaApi(
      task({ media_paths: [cover], inline_media: { img1: inline } }),
      fetchMock as unknown as typeof fetch,
    );

    expect(post).toEqual({
      post_id: "draft-media",
      url: "",
      ids: { media_id: "draft-media" },
    });
    const draftCall = fetchMock.mock.calls.find(([url]) => String(url).includes("/draft/add"));
    expect(draftCall).toBeTruthy();
    const init = (draftCall as unknown as [string, RequestInit])[1];
    const payload = JSON.parse(String(init.body)) as { articles: Array<Record<string, string>> };
    const article = payload.articles[0]!;
    expect(article.title).toBe("文章标题");
    expect(article.author).toBe("七月");
    expect(article.digest).toBe("摘要");
    expect(article.thumb_media_id).toBe("cover-media");
    expect(article.content).toContain("https://mmbiz.qpic.cn/inline.png");
    expect(article.content).not.toContain("MOSAEL_WX_IMAGE_img1");
  });

  it("API 草稿缺少封面时明确失败", async () => {
    const fetchMock = vi.fn(async (input: string) => {
      if (input.includes("/cgi-bin/token")) return new Response(JSON.stringify({ access_token: "tok" }));
      return new Response(JSON.stringify({ errcode: 0 }));
    });
    await expect(publishWechatArticleViaApi(task(), fetchMock as unknown as typeof fetch)).rejects.toThrow(/封面/);
  });
});
