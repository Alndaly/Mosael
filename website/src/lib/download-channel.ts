export const STORAGE_KEY = "mosael-download-channel-v2";

type DownloadSite = { r2: { url: string }; releases: string };

export type Channel = {
  id: "r2" | "github";
  /** 保留已有的浏览器偏好值，渠道选择不再依赖地区。 */
  preference: "china" | "global";
  href: string;
};

/** 首屏、下载卡片和各处下载按钮共用同一份列表，第一项是默认渠道。 */
export function downloadChannels({ r2, releases }: DownloadSite): readonly [Channel, ...Channel[]] {
  const github: Channel = { id: "github", preference: "global", href: releases };
  if (!r2.url.startsWith("https://") || !URL.canParse(r2.url)) return [github];
  return [{ id: "r2", preference: "china", href: r2.url }, github];
}

export function preferredChannel(options: readonly [Channel, ...Channel[]], stored: string | null): Channel {
  return options.find((option) => option.preference === stored) ?? options[0];
}
