/** 站外地址集中一处 —— 仓库改名、换域名时不用在十个组件里搜 URL。 */
export const SITE = {
  url: "https://mosael.com",
  repo: "https://github.com/Alndaly/Mosael",
  releases: "https://github.com/Alndaly/Mosael/releases/latest",
  /** R2 人工下载页;自动更新与插件索引用同一域名的 latest/。 */
  r2: { url: "https://dl.mosael.com/mosael/latest/index.html" },
  /** 官方账号的公开短名;插件详情的作者署名指向它的公开主页。 */
  officialHandle: "mosael",
  authorX: "https://x.com/KindaHuaX",
  email: "mailto:1142704468@qq.com",
} as const;
