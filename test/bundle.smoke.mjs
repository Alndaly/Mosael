/** Launch the unpacked Electron artifact against a deliberately old database.
 *
 * A successful installer build proves only that files were copied. This smoke crosses the real
 * packaged seams: Electron locates the frozen backend, the backend upgrades an existing SQLite
 * database, health becomes ready, and the packaged renderer loads. */
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { basename, join, resolve } from "node:path";

const root = resolve(import.meta.dirname, "..");

function walk(directory) {
  if (!existsSync(directory)) return [];
  const out = [];
  for (const name of readdirSync(directory)) {
    const path = join(directory, name);
    if (statSync(path).isDirectory()) out.push(...walk(path));
    else out.push(path);
  }
  return out;
}

function packagedExecutable() {
  const explicit = process.argv[2];
  if (explicit) return resolve(explicit);
  const files = walk(join(root, "release"));
  if (process.platform === "darwin") {
    return files.find((path) => path.endsWith("Mosael.app/Contents/MacOS/Mosael"));
  }
  if (process.platform === "win32") {
    return files.find((path) => /win-unpacked[\\/]Mosael\.exe$/.test(path));
  }
  return files.find((path) => basename(path) === "mosael");
}

async function freePort() {
  return new Promise((resolvePort, reject) => {
    const server = createServer();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      server.close(() => resolvePort(address.port));
    });
  });
}

const executable = packagedExecutable();
if (!executable) throw new Error("packaged Electron executable not found under release/");
const updaterConfig = process.platform === "darwin"
  ? resolve(executable, "../../Resources/app-update.yml")
  : resolve(executable, "../resources/app-update.yml");
if (!existsSync(updaterConfig)) {
  throw new Error(`packaged updater configuration not found: ${updaterConfig}`);
}
const updaterConfigText = readFileSync(updaterConfig, "utf8");
for (const required of ["provider: github", "owner: Alndaly", "repo: Mosael", "updaterCacheDirName:"]) {
  if (!updaterConfigText.includes(required)) throw new Error(`incomplete updater configuration: missing ${required}`);
}


const scratch = mkdtempSync(join(tmpdir(), "mosael-bundle-smoke-"));
const dataDir = join(scratch, "data");
const resultPath = join(scratch, "result.json");
const python = process.platform === "win32" ? "python" : "python3";
const fixture = join(root, "test", "upgrade_db_fixture.py");

try {
  const seeded = spawnSync(python, [fixture, "seed", dataDir], { stdio: "inherit" });
  if (seeded.status !== 0) throw new Error("failed to seed upgrade database");

  const child = spawn(executable, [], {
    env: {
      ...process.env,
      MOSAEL_DATA_DIR: dataDir,
      MOSAEL_BACKEND_PORT: String(await freePort()),
      MOSAEL_SMOKE_TEST_RESULT: resultPath,
    },
    stdio: "inherit",
  });
  // 超时本身说明不了任何事:这一步平时 6-7 秒,一旦跑不完 90 秒,「卡在哪」才是要的答案。
  // 主进程沿途把阶段写进 result.json,这里在清理临时目录**之前**把它和两份日志一起读出来。
  const tail = (file, lines) => {
    try {
      if (!existsSync(file)) return `${basename(file)}=<absent>`;
      return `${basename(file)} tail:\n${readFileSync(file, "utf8").trimEnd().split("\n").slice(-lines).join("\n")}`;
    } catch (error) {
      return `${basename(file)}=<unreadable: ${error.message}>`;
    }
  };
  const evidence = () => {
    const logs = join(scratch, "electron-user-data", "logs");
    return [
      existsSync(resultPath)
        ? `result.json=${readFileSync(resultPath, "utf8").replace(/\s+/g, " ")}`
        : "result.json=<never written — 主进程没走到任何一站>",
      tail(join(logs, "main.log"), 40),
      // 后端启动崩溃时这份日志很小,而**异常那一行在整个 traceback 的最后** —— 15 行的窗口
      // 只够装几个 fastapi/contextlib 的中间帧,正好把结论切掉了(第一次就是这样)。
      tail(join(logs, "backend.log"), 150),
    ].join("\n");
  };

  const exitCode = await new Promise((resolveExit, reject) => {
    const timeout = setTimeout(() => {
      const seen = evidence();
      child.kill();
      reject(new Error(`packaged Electron smoke timed out after 90s\n${seen}`));
    }, 90_000);
    child.once("error", reject);
    child.once("exit", (code) => {
      clearTimeout(timeout);
      resolveExit(code);
    });
  });
  if (exitCode !== 0) throw new Error(`packaged Electron exited with ${exitCode}\n${evidence()}`);
  if (!existsSync(resultPath)) throw new Error("packaged Electron did not write a smoke result");
  const result = JSON.parse(readFileSync(resultPath, "utf8"));
  if (!result.packaged || !result.backendHealthy || !result.rendererLoaded || !result.desktopBridgeReady) {
    throw new Error(`incomplete packaged startup: ${JSON.stringify(result)}`);
  }
  // 安装版没有任何人替它设 MOSAEL_CLOUD_URL:默认就得接上官方 MosaelCloud(ADR 0088 §0)。此前默认空串,
  // 每一个安装版的设置页都写着「去设环境变量」。这里只看后端报的配置,不连云端(CI 不出网)。
  if (result.cloud !== "configured") {
    throw new Error(`packaged backend is not connected to MosaelCloud by default: cloud=${JSON.stringify(result.cloud)}`);
  }
  if (process.platform === "darwin" && !result.platformAuthenticatorConfigured) {
    throw new Error(`signed macOS build did not configure Touch ID: ${JSON.stringify(result)}`);
  }

  // 成片由随包的浏览器画(ADR 0132)。让打包的后端真画一帧:浏览器、导出页、Playwright 的驱动少带一样,或者签名之后
  // 浏览器起不来,都在这里露出来。
  const resources = resolve(updaterConfig, "..");
  const backendName = process.platform === "win32" ? "mosael-backend.exe" : "mosael-backend";
  const film = spawnSync(join(resources, "backend", "mosael-backend", backendName), ["check-film"], {
    env: {
      ...process.env,
      MOSAEL_DATA_DIR: dataDir,
      PLAYWRIGHT_BROWSERS_PATH: join(resources, "film-browser"),
      MOSAEL_FRONTEND_DIST: join(resources, "app.asar.unpacked", "frontend", "dist"),
    },
    encoding: "utf8",
    timeout: 90_000,
  });
  if (film.status !== 0) throw new Error(`packaged app cannot draw a film:\n${film.stdout}\n${film.stderr}`);
  console.log(film.stdout.trim());

  const verified = spawnSync(python, [fixture, "verify", dataDir], { stdio: "inherit" });
  if (verified.status !== 0) throw new Error("database upgrade verification failed");
  console.log(`bundle smoke passed (${process.platform}, app ${result.version})`);
  console.log(`WebAuthn configured=${result.platformAuthenticatorConfigured}, device available=${result.platformAuthenticatorAvailable}`);
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
