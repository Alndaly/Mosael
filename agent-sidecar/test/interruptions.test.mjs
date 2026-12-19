/**
 * 供应商中途断一下,一轮要接着跑完,而不是作废(见 src/interruptions.ts)。
 *
 * 真机:智能体按反馈改片子,第 8 步时 Kimi 在流的末尾给了 `finish_reason: "server_interrupted"`,整轮就停在
 * 「执行失败,请稍后重试」,前面查出来的东西没人接着用。
 *
 * 驱动的是真的 runPiTurn / runSubagent,拦的是 fetch:供应商的每次回应按脚本给(OpenAI 兼容的 SSE 流)。
 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "pi.interruptions.mjs");
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "pi.ts")],
  outfile,
  format: "esm",
  bundle: true,
  platform: "node",
  packages: "external",
  ignoreAnnotations: true,
});
const { runPiTurn } = await import(pathToFileURL(outfile).href);

const BROKEN = "server_interrupted";

/** 一次回应:先吐正文,再(可选)吐工具调用,最后给 finish_reason;`status` 不是 200 时只回一个错误。 */
function respond({ text = "", toolCalls = [], finish = "stop", status = 200, error = "" }) {
  if (status !== 200) return new Response(JSON.stringify({ error: { message: error } }), { status });
  const chunk = (delta, finishReason = null, usage) =>
    `data: ${JSON.stringify({
      id: "c",
      object: "chat.completion.chunk",
      created: 0,
      model: "m",
      choices: [{ index: 0, delta, finish_reason: finishReason }],
      ...(usage ? { usage } : {}),
    })}\n\n`;
  let body = chunk({ role: "assistant" });
  if (text) body += chunk({ content: text });
  toolCalls.forEach((call, index) => {
    body += chunk({ tool_calls: [{ index, id: call.id, type: "function", function: { name: call.name, arguments: "{}" } }] });
  });
  body += chunk({}, finish, { prompt_tokens: 100, completion_tokens: 20, total_tokens: 120 });
  return new Response(`${body}data: [DONE]\n\n`, { status: 200, headers: { "content-type": "text/event-stream" } });
}

/** 跑一轮;`script` 是供应商依次给出的回应,用完了就一直给最后一条。`wasStopped` 收到已发的请求数。 */
async function turn(script, { wasStopped = () => false } = {}) {
  const original = globalThis.fetch;
  const requests = [];
  const ran = { count: 0 };
  globalThis.fetch = async (_url, init) => {
    requests.push(JSON.parse(String(init.body)));
    return respond(script[Math.min(requests.length - 1, script.length - 1)]);
  };
  const tool = {
    name: "edit_timeline",
    label: "改时间线",
    description: "改",
    parameters: { type: "object", properties: {} },
    execute: async () => {
      ran.count += 1;
      return { content: [{ type: "text", text: "ok" }], details: {} };
    },
  };
  let text = "";
  try {
    const result = await runPiTurn(
      {
        systemPrompt: "s",
        prompt: "把标题挪开再导出",
        provider: { baseUrl: "https://api.example.com/v1", apiKey: "k", contextWindow: 128000, maxOutputTokens: 8192 },
        model: "m",
        tools: [tool],
        apiBase: "http://127.0.0.1:1",
        token: "t",
        thinkingLevel: "off",
        wasStopped: () => wasStopped(requests.length),
      },
      { onDelta: (delta) => (text += delta), onThinking: () => {}, onThinkingEnd: () => {}, onToolStart: () => {}, onToolEnd: () => {} },
    );
    return { result, requests, text, edits: ran.count };
  } finally {
    globalThis.fetch = original;
  }
}

const CALL = { toolCalls: [{ id: "call-1", name: "edit_timeline" }], finish: "tool_calls" };

test("工具跑完之后断了:从那一步接着跑,工具不重跑,断掉的那次照样计费", async () => {
  const { result, requests, text, edits } = await turn([CALL, { finish: BROKEN }, { text: "改好了。" }]);
  assert.equal(requests.length, 3);
  assert.deepEqual(requests[2].messages, requests[1].messages, "没说出字来的那次,应该原样重发");
  assert.equal(edits, 1);
  assert.equal(text, "改好了。");
  assert.equal(result.errorMessage, undefined);
  assert.equal(result.usage.requests, 3);
});

test("说到一半断了:说过的留着,只让它接着说", async () => {
  const { result, requests, text } = await turn([{ text: "标题已经挪开,", finish: BROKEN }, { text: "正在导出。" }]);
  assert.equal(text, "标题已经挪开,正在导出。");
  const [said, nudge] = requests[1].messages.slice(-2);
  assert.equal(said.role, "assistant");
  assert.match(JSON.stringify(said.content), /标题已经挪开/);
  assert.match(JSON.stringify(nudge.content), /从断处/);
  assert.equal(result.errorMessage, undefined);
});

test("隔一阵断一次:中间跑成过就重新计数,不攒着算", async () => {
  const breakThenCall = (n) => [{ finish: BROKEN }, { toolCalls: [{ id: `call-${n}`, name: "edit_timeline" }], finish: "tool_calls" }];
  const { result, edits } = await turn([1, 2, 3, 4, 5].flatMap(breakThenCall).concat({ text: "好了。" }));
  assert.equal(edits, 5);
  assert.equal(result.errorMessage, undefined);
});

test("一直断:试三次就停,原因照常报出来", async () => {
  const { result, requests } = await turn([{ finish: BROKEN }]);
  assert.equal(requests.length, 4);
  assert.match(result.errorMessage, /server_interrupted/);
  assert.equal(result.usage.requests, 4);
});

test("钥匙不对:重试没有用,一次都不试", async () => {
  const { result, requests } = await turn([{ status: 401, error: "Invalid API key" }]);
  assert.equal(requests.length, 1);
  assert.match(result.errorMessage, /401|Invalid API key/);
});

test("等着重试时用户按了停止:不再发请求", async () => {
  const { result, requests } = await turn([{ finish: BROKEN }], { wasStopped: (sent) => sent >= 1 });
  assert.equal(requests.length, 1);
  assert.equal(result.aborted, true);
  assert.equal(result.errorMessage, undefined);
});
