#!/usr/bin/env node
/**
 * `pnpm dev` 开跑之前先看一眼端口。
 *
 * 踩过两次:上次退出的后端还占着 8800,这次 `uvicorn` 起不来(`[Errno 48] Address already in use`),
 * `concurrently -k` 于是把 vite / electron 一起带走 —— 屏幕上看起来像"App 莫名退出",
 * 真正的原因埋在几十行日志中间。先列出占用端口的进程，再提示如何与正式版并行。
 *
 * 判"有没有人在听"用 TCP 连一下,不用 `lsof`:lsof 在有些 PATH 下找不到,
 * 而"找不到就当端口空着"是这里最危险的失败方式(检查通过、启动照旧失败)。PID 只用来补充说明。
 */

import { execFileSync } from "node:child_process";
import { connect } from "node:net";

const BACKEND_PORT = process.env.MOSAEL_BACKEND_PORT || "8800";
const VITE_PORT = "5173";

/** 连得上就是有人在听。 */
function listening(port) {
  return new Promise((resolve) => {
    const socket = connect({ host: "127.0.0.1", port: Number(port) });
    const done = (answer) => {
      socket.destroy();
      resolve(answer);
    };
    socket.setTimeout(600);
    socket.once("connect", () => done(true));
    socket.once("timeout", () => done(false));
    socket.once("error", () => done(false));
  });
}

/** 谁在听(拿不到就算了,只说端口). */
function listeners(port) {
  try {
    return execFileSync("lsof", ["-nP", `-iTCP:${port}`, "-sTCP:LISTEN", "-t"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    })
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
  } catch {
    return [];
  }
}

function commandOf(pid) {
  try {
    return execFileSync("ps", ["-p", pid, "-o", "command="], { encoding: "utf8" }).trim();
  } catch {
    return "";
  }
}

const problems = [];
for (const [name, port] of [
  ["桌面后端", BACKEND_PORT],
  ["vite", VITE_PORT],
]) {
  if (await listening(port)) problems.push({ name, port });
}

if (problems.length === 0) process.exit(0);

console.error("\n开发版启动失败，以下端口已被占用。\n");
for (const { name, port } of problems) {
  console.error(`  ${name} :${port}`);
  for (const pid of listeners(port)) {
    const command = commandOf(pid);
    console.error(`    pid ${pid}${command ? `  ${command.slice(0, 110)}` : ""}`);
  }
}
if (problems.some(({ port }) => port === VITE_PORT)) {
  console.error("请先退出占用 5173 的开发服务器，再启动开发版。");
}
if (problems.some(({ port }) => port === BACKEND_PORT)) {
  console.error(BACKEND_PORT === "8800"
    ? "要与正式版同时运行，请在仓库根目录执行 pnpm dev:isolated。"
    : "请将 MOSAEL_BACKEND_PORT 设为空闲端口，再运行 pnpm dev:isolated。");
}
process.exit(1);
