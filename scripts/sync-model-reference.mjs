#!/usr/bin/env node
/**
 * 把 pi 自带的模型目录里「这个型号能不能看图」压成一份参考表:backend/app/ai/model_reference.json。
 *
 * ## 为什么要它
 *
 * OpenAI 兼容端点(CommandCode、各家中转)的 `GET /models` 只报 id 和窗口，不报收不收图片。
 * 用户没在模型设置里打开「看图」时，我们只能按保守值当成纯文本 —— 于是 CommandCode 上明明收图的
 * `deepseek/deepseek-v4.1-flash-fast` 被当成看不见图，桌面截图全被换成一句占位(ADR 0123)。
 *
 * 同一个型号名在别的供应商目录里通常查得到。pi 的目录(sidecar 已经依赖它)按供应商列了每个型号的 `input`;
 * 这里把它按**完全相同的型号 id** 归并:所有出现处说法一致的才收，有一家说不收图就不收(宁可不说也不说错)。
 *
 * ## 什么时候跑
 *
 * 升级 `@earendil-works/pi-ai` 之后跑一次。sidecar 的测试 `model-reference.test.mjs` 用 `--check` 盯着:
 * 依赖升了而表没刷，测试会红。
 *
 *     node scripts/sync-model-reference.mjs           # 写回
 *     node scripts/sync-model-reference.mjs --check   # 只校验，过期则非零退出
 */

import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const output = join(root, "backend", "app", "ai", "model_reference.json");
const sidecar = join(root, "agent-sidecar");

// 用 sidecar 实际装着的那一份(它的 package.json 不导出 `./package.json`,所以按目录找)。
const piPackage = join(sidecar, "node_modules", "@earendil-works", "pi-ai");
const piVersion = JSON.parse(readFileSync(join(piPackage, "package.json"), "utf8")).version;
// `providers/all`:列出目录里的每个供应商、读出各自的型号。
const catalog = await import(pathToFileURL(join(piPackage, "dist", "providers", "all.js")).href);

/** 型号 id → 各处说的「收不收图」。 */
const sightings = new Map();
for (const provider of catalog.getBuiltinProviders()) {
  for (const model of catalog.getBuiltinModels(provider)) {
    const seesImages = Array.isArray(model.input) && model.input.includes("image");
    const seen = sightings.get(model.id) ?? new Set();
    seen.add(seesImages);
    sightings.set(model.id, seen);
  }
}

const models = {};
for (const id of [...sightings.keys()].sort()) {
  const seen = sightings.get(id);
  if (seen.size === 1) models[id] = { vision: [...seen][0] };
}

const text = `${JSON.stringify({ source: `@earendil-works/pi-ai@${piVersion}`, models }, null, 1)}\n`;

if (process.argv.includes("--check")) {
  let current = "";
  try {
    // 比的是内容，不是换行符:Windows 上 git 检出会把 LF 换成 CRLF(发布构建的 Windows 任务就是这样),
    // 逐字节比会把一份最新的表误报成过期。生成时总写 LF。
    current = readFileSync(output, "utf8").replace(/\r\n/g, "\n");
  } catch {
    // 没有文件就是过期。
  }
  if (current !== text) {
    console.error(`${output} 与 @earendil-works/pi-ai@${piVersion} 的目录不一致:跑 node scripts/sync-model-reference.mjs`);
    process.exit(1);
  }
  console.log("model_reference.json 是最新的");
} else {
  writeFileSync(output, text);
  console.log(`写入 ${Object.keys(models).length} 个型号(来自 @earendil-works/pi-ai@${piVersion})`);
}
