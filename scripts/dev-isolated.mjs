import { spawn } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve } from "node:path";

// 和 frontend/package.json 的 Vite --strictPort 保持一致。
const vitePort = "5173";

// 只给本次 dev 进程树设置环境。单换数据目录会让前端、发布执行器或 Electron 单实例锁仍指向正式版。
export function isolatedDevEnv(parent, home = homedir()) {
  const rawDir = parent.MOSAEL_DATA_DIR || join(home, ".mosael-dev");
  const dataDir = resolve(rawDir.replace(/^~(?=$|[\\/])/, () => home));
  const canonical = (dir) => existsSync(dir) ? realpathSync.native(dir) : dir;
  if (canonical(dataDir) === canonical(join(home, ".mosael"))) {
    throw new Error("dev:isolated 的 MOSAEL_DATA_DIR 不能使用正式版数据目录");
  }
  const port = parent.MOSAEL_BACKEND_PORT || "8801";
  if (!/^[1-9]\d{0,4}$/.test(port) || Number(port) > 65535 || port === "8800" || port === vitePort) {
    throw new Error("MOSAEL_BACKEND_PORT 须为 1–65535，请避开正式版端口 8800 和 Vite 端口 5173");
  }
  const backendUrl = `http://127.0.0.1:${port}`;
  return {
    ...parent,
    MOSAEL_DATA_DIR: dataDir,
    MOSAEL_DEV_USER_DATA: join(dataDir, "electron-user-data"),
    MOSAEL_FRONTEND_URL: `http://127.0.0.1:${vitePort}`,
    MOSAEL_BACKEND_PORT: port,
    MOSAEL_BACKEND_URL: backendUrl,
    VITE_MOSAEL_API_URL: backendUrl,
  };
}

if (import.meta.main) {
  const child = spawn("pnpm", ["dev"], {
    env: isolatedDevEnv(process.env),
    stdio: "inherit",
    shell: process.platform === "win32",
  });
  for (const signal of ["SIGINT", "SIGTERM"]) {
    process.on(signal, () => child.kill(signal));
  }
  child.on("exit", (code, signal) => {
    process.exitCode = code ?? (signal ? 1 : 0);
  });
}
