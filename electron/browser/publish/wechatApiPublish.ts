import { readFile } from "node:fs/promises";
import path from "node:path";

import { t as tr } from "../../i18n.cjs";
import { plog } from "../log";
import type { BackendTask } from "./publishBackend";
import type { PublishedPost } from "./publishedPost";
import { ensureWechatHtml } from "./wechatHtml";

const WECHAT_API = "https://api.weixin.qq.com";

interface WechatPayload {
  errcode?: number;
  errmsg?: string;
  access_token?: string;
  expires_in?: number;
  media_id?: string;
  url?: string;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

function apiError(step: string, reason: string): Error {
  return new Error(tr("publishErr_wechatApi", { platform: tr("platform_wechatOfficial"), step, reason }));
}

async function callWechatApi(
  fetchImpl: FetchLike,
  url: string,
  init: RequestInit | undefined,
  step: string,
): Promise<WechatPayload> {
  let response: Response;
  try {
    response = await fetchImpl(url, init);
  } catch (error) {
    throw apiError(step, error instanceof Error ? error.message : String(error));
  }
  const text = await response.text();
  let payload: WechatPayload = {};
  try {
    payload = text ? (JSON.parse(text) as WechatPayload) : {};
  } catch {
    throw apiError(step, text.slice(0, 200) || `HTTP ${response.status}`);
  }
  if (!response.ok || (typeof payload.errcode === "number" && payload.errcode !== 0)) {
    throw apiError(step, `${payload.errmsg || `HTTP ${response.status}`}${payload.errcode ? ` (${payload.errcode})` : ""}`);
  }
  return payload;
}

async function uploadImage(
  fetchImpl: FetchLike,
  token: string,
  filePath: string,
  mode: "material" | "inline",
  step: string,
): Promise<WechatPayload> {
  const bytes = await readFile(filePath);
  const form = new FormData();
  form.append("media", new Blob([bytes]), path.basename(filePath));
  const endpoint =
    mode === "material"
      ? `${WECHAT_API}/cgi-bin/material/add_material?access_token=${encodeURIComponent(token)}&type=image`
      : `${WECHAT_API}/cgi-bin/media/uploadimg?access_token=${encodeURIComponent(token)}`;
  return callWechatApi(fetchImpl, endpoint, { method: "POST", body: form }, step);
}

/** 配置了公众号 API AppID/AppSecret 的账号走直连通道，否则继续走浏览器池。 */
export function isWechatApiTask(bt: BackendTask): boolean {
  return (
    bt.platform === "wechat-official" &&
    bt.content_kind === "article" &&
    Boolean(bt.api_config?.app_id && bt.api_config?.app_secret)
  );
}

/** 通过公众号草稿 API 保存文章草稿。返回 media_id 作为帖子 ID；API 草稿没有公开作品链接。 */
export async function publishWechatArticleViaApi(
  bt: BackendTask,
  fetchImpl: FetchLike = fetch,
): Promise<PublishedPost> {
  const appId = bt.api_config?.app_id ?? "";
  const appSecret = bt.api_config?.app_secret ?? "";
  if (!appId || !appSecret) throw apiError("credentials", "missing AppID/AppSecret");

  plog("wechat-api: requesting access token");
  const tokenPayload = await callWechatApi(
    fetchImpl,
    `${WECHAT_API}/cgi-bin/token?grant_type=client_credential&appid=${encodeURIComponent(appId)}&secret=${encodeURIComponent(appSecret)}`,
    { method: "GET" },
    "access_token",
  );
  const token = tokenPayload.access_token;
  if (!token) throw apiError("access_token", "missing access_token");

  const coverPath = bt.media_paths[0];
  if (!coverPath) {
    throw new Error(tr("publishErr_wechatApiCover", { platform: tr("platform_wechatOfficial") }));
  }
  plog("wechat-api: uploading cover");
  const coverPayload = await uploadImage(fetchImpl, token, coverPath, "material", "cover");
  const thumbMediaId = coverPayload.media_id;
  if (!thumbMediaId) throw apiError("cover", "missing media_id");

  let content = ensureWechatHtml(bt.body || "", typeof bt.options?.theme === "string" ? bt.options.theme : "");
  for (const [assetId, filePath] of Object.entries(bt.inline_media ?? {})) {
    const marker = `MOSAEL_WX_IMAGE_${assetId}`;
    if (!content.includes(marker)) continue;
    plog("wechat-api: uploading inline image", assetId);
    const uploaded = await uploadImage(fetchImpl, token, filePath, "inline", `inline ${assetId}`);
    if (!uploaded.url) throw apiError(`inline ${assetId}`, "missing url");
    const imageTag = `<img src="${uploaded.url.replace(/"/g, "&quot;")}" style="max-width:100%;height:auto;">`;
    content = content.split(marker).join(imageTag);
  }

  const article: Record<string, unknown> = {
    title: bt.title,
    author: String(bt.options?.author ?? ""),
    digest: String(bt.options?.digest ?? ""),
    content,
    content_source_url: "",
    thumb_media_id: thumbMediaId,
    need_open_comment: 0,
    only_fans_can_comment: 0,
  };
  plog("wechat-api: adding draft");
  const draft = await callWechatApi(
    fetchImpl,
    `${WECHAT_API}/cgi-bin/draft/add?access_token=${encodeURIComponent(token)}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ articles: [article] }),
    },
    "draft",
  );
  const mediaId = draft.media_id;
  if (!mediaId) throw apiError("draft", "missing media_id");
  return {
    post_id: mediaId,
    url: "",
    ids: { media_id: mediaId },
  };
}
