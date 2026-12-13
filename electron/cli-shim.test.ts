import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { tmpdir } from "node:os";

import { afterEach, describe, expect, it } from "vitest";

// CommonJS is intentional: Electron main loads this exact module.
// eslint-disable-next-line @typescript-eslint/no-require-imports
const shim = require("./cli-shim.cjs") as {
  MARKER: string;
  shimFile: (options: { platform?: string; home: string; env?: Record<string, string> }) => string;
  shimScript: (target: string, platform?: string) => string;
  cliStatus: (options: { target: string; file: string; pathEnv: string; platform?: string }) => Status;
  installCli: (options: { target: string; file: string; pathEnv: string; platform?: string }) => Status;
};

type Status = { file: string; dir: string; onPath: boolean; installed: boolean; outdated: boolean; foreign: boolean };

const roots: string[] = [];
afterEach(() => {
  for (const root of roots.splice(0)) fs.rmSync(root, { recursive: true, force: true });
});

function sandbox() {
  const root = fs.mkdtempSync(path.join(tmpdir(), "mosael-cli-shim-"));
  roots.push(root);
  // 一个假的「打包后端」:把收到的参数打出来,看脚本是不是原样转过去的。路径里故意带空格和单引号。
  const appDir = path.join(root, "Mo's App", "backend");
  fs.mkdirSync(appDir, { recursive: true });
  const target = path.join(appDir, "mosael-backend");
  fs.writeFileSync(target, '#!/bin/sh\nprintf "%s|" "$@"\n', { mode: 0o755 });
  const file = shim.shimFile({ platform: "darwin", home: path.join(root, "home") });
  return { root, target, file };
}

describe("安装命令行工具", () => {
  it("放在 ~/.local/bin(Windows 在 LOCALAPPDATA 下),不要管理员", () => {
    expect(shim.shimFile({ platform: "darwin", home: "/Users/a" })).toBe("/Users/a/.local/bin/mosael");
    expect(shim.shimFile({ platform: "win32", home: "C:\\Users\\a", env: { LOCALAPPDATA: "C:\\Users\\a\\AppData\\Local" } })).toBe(
      "C:\\Users\\a\\AppData\\Local\\Mosael\\bin\\mosael.cmd",
    );
  });

  it.skipIf(process.platform === "win32")("装上的 mosael 把参数原样交给打包的后端(路径带空格和引号也行)", () => {
    const { target, file } = sandbox();
    const status = shim.installCli({ target, file, pathEnv: "/usr/bin" });
    expect(status).toMatchObject({ installed: true, outdated: false, foreign: false, onPath: false });
    expect(execFileSync(file, ["agent", "run", "整理 一下 'x'"], { encoding: "utf8" })).toBe("agent|run|整理 一下 'x'|");
  });

  it("目录在 PATH 上就说在;Mosael 挪了位置就是过期,再装一次就好", () => {
    const { target, file } = sandbox();
    shim.installCli({ target, file, pathEnv: "" });
    const moved = shim.cliStatus({ target: target + "-moved", file, pathEnv: `/usr/bin:${path.dirname(file)}/` });
    expect(moved).toMatchObject({ installed: false, outdated: true, onPath: true });
    expect(shim.installCli({ target: target + "-moved", file, pathEnv: "" }).installed).toBe(true);
  });

  it("同名的 mosael 不是我们写的:一个字节不动", () => {
    const { target, file } = sandbox();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, "#!/bin/sh\necho someone else\n");
    const status = shim.installCli({ target, file, pathEnv: "" });
    expect(status).toMatchObject({ foreign: true, installed: false });
    expect(fs.readFileSync(file, "utf8")).toBe("#!/bin/sh\necho someone else\n");
  });

  it("Windows 的脚本是 .cmd,带标记,%* 转参数", () => {
    const script = shim.shimScript("C:\\Program Files\\Mosael\\mosael-backend.exe", "win32");
    expect(script).toContain(shim.MARKER);
    expect(script).toContain('"C:\\Program Files\\Mosael\\mosael-backend.exe" %*');
  });
});
