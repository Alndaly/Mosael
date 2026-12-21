#!/usr/bin/env node
/**
 * 抓取随 App 分发的无头浏览器 → build/film-browser/。
 *
 * 成片由它打开前端的 film-export.html 一帧帧画出来(ADR 0132),没有它一条片子也导不出。版本由后端锁着的 Playwright
 * 定(backend/uv.lock):这里只说装到哪儿,装哪一版、从哪儿下都是 Playwright 自己的安装器的事。已经在就跳过,
 * 换了版本会把旧的清掉。
 *
 * 只要无头壳(chromium-headless-shell),不要完整的 Chromium:不开窗口,体积小一大半。
 */
import { execFileSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..");
const OUT = path.join(ROOT, "build", "film-browser");

execFileSync("uv", ["run", "--frozen", "playwright", "install", "--only-shell", "chromium"], {
  cwd: path.join(ROOT, "backend"),
  env: { ...process.env, PLAYWRIGHT_BROWSERS_PATH: OUT },
  stdio: "inherit",
});

const shells = existsSync(OUT) ? readdirSync(OUT).filter((name) => name.startsWith("chromium_headless_shell-")) : [];
if (shells.length !== 1) {
  console.error(`[film-browser] ${OUT} 里应当正好有一个无头壳,现在是:${shells.join(", ") || "没有"}`);
  process.exit(1);
}
console.log(`[film-browser] 就绪:${path.relative(ROOT, path.join(OUT, shells[0]))}`);
