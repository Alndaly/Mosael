/**
 * 「安装命令行工具」(ADR 0125 决定 5):在用户自己的 bin 目录放一个 `mosael`,它就是打包进来的后端二进制
 * (`mosael-backend`,见 backend/app/cli)。装好之后终端里 `mosael agent run "…"`、宿主配置里 `mosael mcp` 都能用。
 *
 * - **放哪**:macOS / Linux 放 `~/.local/bin`(用户自己能写,不要管理员密码;uv、pipx 也放这里),
 *   Windows 放 `%LOCALAPPDATA%\Mosael\bin`。**不改 PATH**:那是用户 shell 配置里的事;不在 PATH 上就告诉他加哪一行;
 * - **放什么**:一个两行的脚本,`exec` 打包版里那份二进制 —— 不是软链:PyInstaller 的启动器按它自己的位置找
 *   旁边的库,软链在不同平台上解析得不一样;脚本只认一个绝对路径,清楚。Mosael 挪了位置、装到别处,再点一次就好;
 * - **不覆盖别人的**:同名文件不是我们写的(没有 `MARKER`)就不动,回的状态里 `foreign` 为真,界面说给人听。
 *
 * 开发模式不提供(主进程回 null):dev 下没有打包的二进制,开发者用 `uv run python -m app.cli`。
 */
const fs = require("node:fs");
const path = require("node:path");

//: 写进脚本的一行注释,认得出「这是 Mosael 写的」。
const MARKER = "Mosael command line";

function shimFile({ platform = process.platform, home, env = process.env }) {
  if (platform === "win32") {
    const base = env.LOCALAPPDATA || path.join(home, "AppData", "Local");
    return path.win32.join(base, "Mosael", "bin", "mosael.cmd");
  }
  return path.posix.join(home, ".local", "bin", "mosael");
}

function shimScript(target, platform = process.platform) {
  if (platform === "win32") {
    return `@echo off\r\nrem ${MARKER} (written by Mosael; reinstall from Settings after moving Mosael)\r\n"${target}" %*\r\n`;
  }
  // 单引号里只有单引号本身要处理:'…'\''…'。
  const quoted = `'${target.replace(/'/g, `'\\''`)}'`;
  return `#!/bin/sh\n# ${MARKER} (written by Mosael; reinstall from Settings after moving Mosael)\nexec ${quoted} "$@"\n`;
}

/**
 * 此刻的状态。`installed`:装着、且指向这一份 Mosael;`outdated`:装着、但指向别处(挪过 Mosael、或是别的安装);
 * `foreign`:同名文件不是 Mosael 写的;`onPath`:所在目录在用户终端的 PATH 上(macOS 取登录 shell 的那份)。
 */
function cliStatus({ target, file, pathEnv, platform = process.platform }) {
  const dir = path.dirname(file);
  const delimiter = platform === "win32" ? ";" : ":";
  const onPath = String(pathEnv || "")
    .split(delimiter)
    .some((entry) => samePath(entry, dir, platform));
  let content = null;
  try {
    content = fs.readFileSync(file, "utf8");
  } catch {
    // 没装
  }
  const ours = content !== null && content.includes(MARKER);
  return {
    file,
    dir,
    onPath,
    installed: ours && content === shimScript(target, platform),
    outdated: ours && content !== shimScript(target, platform),
    foreign: content !== null && !ours,
  };
}

/** 写脚本(可执行),回写完之后的状态。同名文件不是我们的就一个字节不动,原样回状态(`foreign`)。 */
function installCli({ target, file, pathEnv, platform = process.platform }) {
  const before = cliStatus({ target, file, pathEnv, platform });
  if (before.foreign) return before;
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, shimScript(target, platform), { mode: 0o755 });
  if (platform !== "win32") fs.chmodSync(file, 0o755);
  return cliStatus({ target, file, pathEnv, platform });
}

function samePath(a, b, platform) {
  const strip = (value) => value.replace(/[\\/]+$/, "");
  return platform === "win32" ? strip(a).toLowerCase() === strip(b).toLowerCase() : strip(a) === strip(b);
}

module.exports = { MARKER, cliStatus, installCli, shimFile, shimScript };
