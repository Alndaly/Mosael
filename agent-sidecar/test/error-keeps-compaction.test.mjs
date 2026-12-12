/**
 * 失败的一轮也要把「压过了」说出来。
 *
 * `error` 是第三种终态:`turn_done` / `aborted` 都带 `TurnPayload`(含 `compaction`),而 `error`
 * 曾经只带 sessionState/usage/context。于是一轮「轮前水位压缩 → 随后失败」的对话:记忆回存的是
 * 压缩后的消息(对的),但「早期消息已经被摘要掉了」这句话在后端没有落点 —— 用户只看到失败,
 * 下一轮模型像失忆,谁也不知道这是压缩造成的。压缩必须被看见,失败时也一样。
 *
 * 这里驱动**打包后的入口**、走真的 stdin/stdout:一台永远 `finish_reason: length` 的假供应商,
 * 让轮前压缩真的发生(摘要用它的正文),再让这一轮在续过一次之后仍被截断 —— 那正是
 * `errorCode: output_limit` 的失败路径。要看到的是 `error` 帧里带着非空的 `compaction`。
 *
 * 跑法:node agent-sidecar/test/error-keeps-compaction.test.mjs
 */
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import test from "node:test";
import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const bundle = path.join(outdir, "sidecar.error-compaction.cjs");
// 和 package.json 的 build 一致:依赖一起打进来。`packages: "external"` 会让 pi-ai 的
// `./bun-oauth` 子路径在 CJS 解析时炸掉(它不在 exports 里),进程还没发 ready 就退了。
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "index.ts")],
  outfile: bundle,
  format: "cjs",
  bundle: true,
  platform: "node",
  ignoreAnnotations: true,
});

/** 永远「被输出额度截断」的供应商:正文有内容,但 finish_reason 是 length。 */
const COLON = "我先看看现在的状态:视频素材还在不在、项目里有没有时间线、画板列表是否恢复了:";

function startUpstream() {
  const server = http.createServer((req, res) => {
    req.resume();
    const chunk = (delta, finish) =>
      `data: ${JSON.stringify({
        id: "c",
        object: "chat.completion.chunk",
        created: 0,
        model: "m",
        choices: [{ index: 0, delta, finish_reason: finish }],
        ...(finish ? { usage: { prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 } } : {}),
      })}\n\n`;
    res.writeHead(200, { "content-type": "text/event-stream" });
    res.write(chunk({ role: "assistant" }, null));
    res.write(chunk({ content: COLON }, null));
    res.write(chunk({}, "length"));
    res.write("data: [DONE]\n\n");
    res.end();
  });
  return server;
}

/**
 * 轮前那段对话:足够长,压缩之后确定更小(否则 compact 会如实报「没压」)。
 * 形状照 pi 自己序列化出来的那份写 —— 助手消息的 `content` 是块数组,不是字符串
 * (pi 的历史里从来没有字符串形式的助手正文,自己编一份会在下一轮请求之前就炸)。
 */
const conversation = [
  { role: "user", content: "把上周拍的素材按时间线排好,竖屏,15 秒。".repeat(12), timestamp: 1 },
  { role: "assistant", content: [{ type: "text", text: "好,我先看素材库。".repeat(20) }], usage: { input: 9000, output: 900 }, timestamp: 2 },
  { role: "user", content: "顺便把水印去了。".repeat(12), timestamp: 3 },
  { role: "assistant", content: [{ type: "text", text: "水印去掉了,时间线也建好了。".repeat(20) }], usage: { input: 9000, output: 900 }, timestamp: 4 },
];

test("失败的一轮也带 compaction —— 压缩过之后才失败的那一轮,用户照样要知道", async () => {
  const upstream = startUpstream();
  await new Promise((resolve) => upstream.listen(0, "127.0.0.1", resolve));
  const modelBase = `http://127.0.0.1:${upstream.address().port}/v1`;

  // 假供应商在回环地址上:开发机的 HTTP(S)_PROXY 不该把它也送进代理(见 src/proxy.ts)。
  const child = spawn(process.execPath, [bundle], {
    stdio: ["pipe", "pipe", "pipe"],
    env: { ...process.env, NO_PROXY: "127.0.0.1,localhost", no_proxy: "127.0.0.1,localhost" },
  });
  const events = [];
  let buffer = "";
  child.stdout.on("data", (chunk) => {
    buffer += chunk;
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines) {
      try {
        events.push(JSON.parse(line));
      } catch {
        /* 非协议行 */
      }
    }
  });
  child.stderr.on("data", () => {});
  const exited = new Promise((resolve) => child.on("exit", (code) => resolve(code)));

  try {
    child.stdin.write(
      JSON.stringify({
        type: "run_turn",
        turnId: "turn",
        prompt: "接着做",
        systemPrompt: "s",
        workspaceId: "w",
        apiBase: "http://127.0.0.1:1",
        token: "t",
        provider: { baseUrl: modelBase, apiKey: "k", contextWindow: 128000, maxOutputTokens: 8192 },
        model: "m",
        sessionState: conversation,
        forceCompact: true,
        thinkingLevel: "off",
      }) + "\n",
    );

    const deadline = Date.now() + 20000;
    let frame;
    for (;;) {
      frame = events.find((event) => event.type === "error" || event.type === "turn_done");
      if (frame) break;
      if (Date.now() > deadline) throw new Error(`等不到终态帧;收到的是 ${JSON.stringify(events)}`);
      await new Promise((resolve) => setTimeout(resolve, 50));
    }

    assert.equal(frame.type, "error", `这一轮该失败(供应商永远截断),实际收到 ${JSON.stringify(frame)}`);
    assert.equal(frame.code, "output_limit", "失败原因该是 output_limit");
    assert.ok(frame.compaction, `失败的那一轮压过了,error 帧里却没有 compaction: ${JSON.stringify(frame)}`);
    assert.ok(frame.compaction.droppedMessages > 0, "compaction 里要说得清压掉了多少条");
    assert.ok(Array.isArray(frame.sessionState) && frame.sessionState.length > 0, "失败也要把记忆交出来");
  } finally {
    child.kill("SIGKILL");
    await exited;
    await new Promise((resolve) => upstream.close(resolve));
  }
});
