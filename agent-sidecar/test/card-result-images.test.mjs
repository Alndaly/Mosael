/**
 * 确认卡执行完之后，结果里记着的截图作为**视觉输入**交给模型(ADR 0123:computer_act 做完直接看见做完之后的样子)。
 *
 *   1. 卡执行完，sidecar 取一次 `GET /api/confirmations/<id>/images`,有图就随工具结果一起发给模型;
 *   2. 没有图(空列表)或取图出错：结果照常是文字，不因为图失败。
 *
 * 跑法:node agent-sidecar/test/card-result-images.test.mjs
 */
import { spawn } from "node:child_process";
import assert from "node:assert/strict";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const bundle = path.join(here, "..", "dist", "sidecar.cjs");
const PIXELS = "aW1hZ2UtYWZ0ZXItdGhlLWFjdA==";

/** 假后端：一个开卡工具;卡一读就是执行完;`images` 决定取图那一下回什么(null = 出错)。 */
function backend(images) {
  const state = { imageReads: 0 };
  const server = http.createServer((req, res) => {
    const json = (body, status = 200) => {
      res.writeHead(status, { "Content-Type": "application/json" });
      res.end(JSON.stringify(body));
    };
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      if (req.url === "/api/agent/tools") {
        return json([{ name: "computer_act", description: "动手", parameters: { type: "object", properties: {} }, confirmation: true }]);
      }
      if (req.url === "/api/agent/tools/computer_act") return json({ result: { confirmation_id: "c1", status: "pending" } });
      if (req.url === "/api/confirmations/c1/images") {
        state.imageReads += 1;
        return images === null ? json({ detail: "boom" }, 500) : json({ images });
      }
      if (req.url === "/api/confirmations/c1") {
        return json({ id: "c1", status: "executed", result: { completed: true, screenshot_asset_id: "a1", frame: { frame_id: "f2" } } });
      }
      res.writeHead(404);
      res.end("{}");
    });
  });
  return { server, state };
}

/** 假模型:第一次请求要调 create_workflow,之后回一句话。 */
function provider() {
  let requests = 0;
  const seen = [];
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      requests += 1;
      seen.push(JSON.parse(body || "{}"));
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      const chunk = (delta, finish = null) =>
        res.write(`data: ${JSON.stringify({ id: "c", object: "chat.completion.chunk", created: 0, model: "m", choices: [{ index: 0, delta, finish_reason: finish }] })}\n\n`);
      if (requests === 1) {
        chunk({ role: "assistant", tool_calls: [{ index: 0, id: "call-1", type: "function", function: { name: "computer_act", arguments: "{}" } }] });
        chunk({}, "tool_calls");
      } else {
        chunk({ role: "assistant", content: "点好了。" });
        chunk({}, "stop");
      }
      res.end("data: [DONE]\n\n");
    });
  });
  return { server, seen };
}

async function listen(server) {
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return `http://127.0.0.1:${server.address().port}`;
}

function sidecar(env = {}) {
  const child = spawn(process.execPath, [bundle], { stdio: ["pipe", "pipe", "pipe"], env: { ...process.env, ...env } });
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
        /* 日志行 */
      }
    }
  });
  const send = (frame) => child.stdin.write(JSON.stringify(frame) + "\n");
  const waitFor = (predicate, label, timeout = 10_000) =>
    new Promise((resolve, reject) => {
      const started = Date.now();
      const tick = setInterval(() => {
        const hit = events.find(predicate);
        if (hit) {
          clearInterval(tick);
          resolve(hit);
        } else if (Date.now() - started > timeout) {
          clearInterval(tick);
          reject(new Error(`等不到${label};收到的是 ${JSON.stringify(events.map((e) => e.type))}`));
        }
      }, 20);
    });
  return { child, events, send, waitFor };
}

async function turn(images) {
  const api = backend(images);
  const model = provider();
  const apiBase = await listen(api.server);
  const modelBase = await listen(model.server);
  const { child, send, waitFor } = sidecar();
  try {
    send({
      type: "run_turn",
      turnId: "t1",
      prompt: "点一下保存",
      systemPrompt: "s",
      provider: { baseUrl: `${modelBase}/v1`, apiKey: "k", vision: true },
      model: "m",
      apiBase,
      token: "t",
      workspaceId: "w",
    });
    const end = await waitFor((e) => e.type === "tool_end" && e.toolCallId === "call-1", "工具调用结束");
    const done = await waitFor((e) => e.type === "turn_done" || e.type === "error", "这一轮收尾");
    assert.equal(done.type, "turn_done");
    return { end, api, sent: JSON.stringify(model.seen.at(-1)) };
  } finally {
    child.kill();
    api.server.close();
    model.server.close();
  }
}

// ① 有图：模型下一次请求里带着这张图;工具行的记录只记张数，不存图本身。
{
  const { end, api, sent } = await turn([{ view: "computer", mime_type: "image/png", data: PIXELS }]);
  assert.equal(api.state.imageReads, 1, "卡执行完要取一次图");
  assert.equal(end.isError, false);
  assert.equal(end.result.details.images, 1);
  assert.ok(sent.includes(PIXELS), "模型没有收到做完之后那一帧的图");
  assert.ok(sent.includes("f2"), "结果的文字(frame_id 等)也要在");
}

// ② 没有图、或取图出错：照常交回文字。
for (const images of [[], null]) {
  const { end, sent } = await turn(images);
  assert.equal(end.isError, false, `取图${images === null ? "出错" : "为空"}不该让工具失败`);
  assert.ok(!sent.includes(PIXELS));
  assert.ok(sent.includes("f2"));
}

console.log("PASS  卡执行完，结果里的截图随工具结果交给模型;没有图或取图出错时照常交回文字");
