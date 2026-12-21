import { defineConfig } from "vite";
import path from "node:path";
import base from "./vite.config.ts";

/**
 * 只构建画成片的那张页(film-export.html)→ dist-film/。开发时用(`pnpm watch:film-page`):监视器由 Vite 现场编译,
 * 导出页要的却是构建好的文件 —— 让它跟着源码重建,两边画的才是同一份代码。发布版用的是整个前端构建里的那一份。
 */
export default defineConfig({
  ...base,
  build: {
    outDir: "dist-film",
    emptyOutDir: true,
    rollupOptions: { input: { "film-export": path.resolve(import.meta.dirname, "film-export.html") } },
  },
});
