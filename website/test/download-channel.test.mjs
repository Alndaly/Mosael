import assert from "node:assert/strict";
import test from "node:test";

import { getMessages } from "../src/i18n/messages.ts";
import * as downloads from "../src/lib/download-channel.ts";
import { SITE } from "../src/lib/site.ts";

test("官网配置仅提供 R2 和 GitHub，首屏优先直连", () => {
  assert.ok(!("baiduPan" in SITE));
  const options = downloads.downloadChannels(SITE);
  assert.deepEqual(options.map((option) => option.href), [
    "https://dl.mosael.com/mosael/latest/index.html",
    "https://github.com/Alndaly/Mosael/releases/latest",
  ]);
  assert.equal(downloads.preferredChannel(options, null), options[0]);
});

test("保留访客已经选过的 R2 或 GitHub 下载渠道", () => {
  assert.equal(downloads.STORAGE_KEY, "mosael-download-channel-v2");
  const options = downloads.downloadChannels(SITE);
  assert.equal(downloads.preferredChannel(options, "china").href, SITE.r2.url);
  assert.equal(downloads.preferredChannel(options, "global").href, SITE.releases);
});

test("网盘偏好和未知值退回当前主源", () => {
  const options = downloads.downloadChannels(SITE);
  for (const stored of ["baidu", "unknown", ""]) {
    assert.equal(downloads.preferredChannel(options, stored).href, SITE.r2.url);
  }
});

test("未配置有效的 R2 地址时只显示 GitHub，不让旧偏好指向失效下载", () => {
  for (const url of ["", "http://dl.example.org", "https://"]) {
    const options = downloads.downloadChannels({ ...SITE, r2: { url } });
    assert.deepEqual(options.map((option) => option.href), [SITE.releases]);
    for (const stored of ["baidu", "china", "global", null]) {
      assert.equal(downloads.preferredChannel(options, stored).href, SITE.releases);
    }
  }
});

test("中英文下载卡片和首页常见问题不再推荐网盘安装包", () => {
  for (const locale of ["zh", "en"]) {
    const { downloadChannel, home } = getMessages(locale);
    assert.doesNotMatch(JSON.stringify([downloadChannel, home.faq]), /网盘|baidu|netdisk/i);
  }
});
