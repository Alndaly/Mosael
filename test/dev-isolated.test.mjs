import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, symlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { test } from "node:test";

import { isolatedDevEnv } from "../scripts/dev-isolated.mjs";

const home = resolve("test-home");

test("开发版的后端、页面和发布执行器共用独立端口，数据和桌面会话独立", () => {
  const env = isolatedDevEnv({}, home);
  assert.equal(env.MOSAEL_DATA_DIR, join(home, ".mosael-dev"));
  assert.equal(env.MOSAEL_DEV_USER_DATA, join(home, ".mosael-dev", "electron-user-data"));
  assert.equal(env.MOSAEL_BACKEND_PORT, "8801");
  assert.equal(env.MOSAEL_FRONTEND_URL, "http://127.0.0.1:5173");
  assert.equal(env.VITE_MOSAEL_API_URL, "http://127.0.0.1:8801");
  assert.equal(env.MOSAEL_BACKEND_URL, env.VITE_MOSAEL_API_URL);
});

test("自选目录和端口时同步所有本机入口，不改父环境及自建 Cloud 地址", () => {
  const parent = Object.freeze({
    MOSAEL_DATA_DIR: "~/scratch",
    MOSAEL_BACKEND_PORT: "8833",
    MOSAEL_FRONTEND_URL: "http://127.0.0.1:5291",
    VITE_MOSAEL_API_URL: "http://127.0.0.1:8800",
    MOSAEL_BACKEND_URL: "http://127.0.0.1:8800",
    MOSAEL_CLOUD_URL: "http://localhost:3100/api/cloud/v1",
  });
  const env = isolatedDevEnv(parent, home);
  assert.equal(env.MOSAEL_DATA_DIR, join(home, "scratch"));
  assert.equal(env.MOSAEL_DEV_USER_DATA, join(home, "scratch", "electron-user-data"));
  assert.equal(env.MOSAEL_FRONTEND_URL, "http://127.0.0.1:5173");
  assert.equal(env.VITE_MOSAEL_API_URL, "http://127.0.0.1:8833");
  assert.equal(env.MOSAEL_BACKEND_URL, env.VITE_MOSAEL_API_URL);
  assert.equal(env.MOSAEL_CLOUD_URL, parent.MOSAEL_CLOUD_URL);
});

test("隔离启动拒绝使用正式版默认目录、正式版端口或开发服务器端口", () => {
  assert.throws(() => isolatedDevEnv({ MOSAEL_DATA_DIR: "~/.mosael" }, home), /MOSAEL_DATA_DIR/);
  for (const port of ["8800", "5173", "08800", "0", "abc", "65536"]) {
    assert.throws(() => isolatedDevEnv({ MOSAEL_BACKEND_PORT: port }, home), /MOSAEL_BACKEND_PORT/);
  }
});

test("开发目录经符号链接指向正式版时也拒绝启动", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "mosael-isolation-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  mkdirSync(join(dir, ".mosael"));
  symlinkSync(join(dir, ".mosael"), join(dir, ".mosael-dev"), "junction");
  assert.throws(() => isolatedDevEnv({}, dir), /MOSAEL_DATA_DIR/);
});
