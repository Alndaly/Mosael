/**
 * 系统提示和工具表每一次请求都在,而且是**这一轮**的那份。
 *
 * pi 1.7 起把两者做成消息列表里的第一条 `system` 消息。两处因此悄悄坏了:
 *   · 一轮(或一段对话)超过 120 条消息时,「丢掉早先的」把它一起丢了 —— 模型突然没有规则、也没有一个工具,
 *     想调工具时供应商直接掐断(Kimi 回 `server_interrupted`),这段对话从此接不下去;
 *   · 它跟着会话记忆存了下来,下一轮 pi 看到开头已有 `system` 消息就不再放新的:记忆、技能、项目信息怎么变,
 *     模型读到的都是第一轮那份。
 *
 * 驱动的是真的 runPiTurn,拦的是 fetch。
 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "pi.system-and-tools.mjs");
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

function answer({ text = "", call } = {}) {
  const chunk = (delta, finishReason = null) =>
    `data: ${JSON.stringify({ id: "c", object: "chat.completion.chunk", created: 0, model: "m", choices: [{ index: 0, delta, finish_reason: finishReason }] })}\n\n`;
  let body = chunk({ role: "assistant" });
  if (text) body += chunk({ content: text });
  if (call) body += chunk({ tool_calls: [{ index: 0, id: call, type: "function", function: { name: "look", arguments: "{}" } }] });
  body += chunk({}, call ? "tool_calls" : "stop");
  return new Response(`${body}data: [DONE]\n\n`, { status: 200, headers: { "content-type": "text/event-stream" } });
}

const toolNamed = (name) => ({
  name,
  label: name,
  description: name,
  parameters: { type: "object", properties: {} },
  execute: async () => ({ content: [{ type: "text", text: "ok" }], details: {} }),
});

/** 跑一轮:先调 `steps` 次工具再答完。回每次请求的 body 和存下来的记忆。 */
async function turn({ systemPrompt = "规则甲", tools = ["look"], steps = 0, sessionState = null } = {}) {
  const original = globalThis.fetch;
  const requests = [];
  globalThis.fetch = async (_url, init) => {
    requests.push(JSON.parse(String(init.body)));
    return answer(requests.length <= steps ? { call: `call-${requests.length}` } : { text: "好了。" });
  };
  try {
    const result = await runPiTurn(
      {
        systemPrompt,
        prompt: "剪一支片子",
        sessionState,
        provider: { baseUrl: "https://api.example.com/v1", apiKey: "k", contextWindow: 1_000_000, maxOutputTokens: 8192 },
        model: "m",
        tools: tools.map(toolNamed),
        apiBase: "http://127.0.0.1:1",
        token: "t",
        thinkingLevel: "off",
      },
      { onDelta: () => {}, onThinking: () => {}, onThinkingEnd: () => {}, onToolStart: () => {}, onToolEnd: () => {} },
    );
    return { requests, state: result.sessionState, context: result.context };
  } finally {
    globalThis.fetch = original;
  }
}

const systemText = (body) => JSON.stringify(body.messages.filter((m) => m.role === "system" || m.role === "developer"));
const toolNames = (body) => (body.tools ?? []).map((tool) => tool.function.name);

test("一轮调了八十次工具:每一次请求都带着规则和工具", async () => {
  const { requests } = await turn({ steps: 80 });
  assert.equal(requests.length, 81);
  for (const [index, body] of requests.entries()) {
    assert.match(systemText(body), /规则甲/, `第 ${index + 1} 次请求没有系统提示`);
    assert.ok(toolNames(body).includes("look"), `第 ${index + 1} 次请求没有工具`);
  }
});

test("攒到一百多条消息的对话,下一轮照样带着规则和工具", async () => {
  const { state } = await turn({ steps: 80 });
  const { requests } = await turn({ sessionState: state, steps: 1 });
  for (const body of requests) {
    assert.match(systemText(body), /规则甲/);
    assert.ok(toolNames(body).includes("look"));
  }
});

test("下一轮的规则和工具变了:模型读到的是新的,旧的不留", async () => {
  const first = await turn({ systemPrompt: "规则甲", tools: ["look", "old_tool"] });
  const second = await turn({ systemPrompt: "规则乙", tools: ["look", "new_tool"], sessionState: first.state });
  assert.match(systemText(second.requests[0]), /规则乙/);
  assert.doesNotMatch(systemText(second.requests[0]), /规则甲/);
  assert.ok(toolNames(second.requests[0]).includes("new_tool"));
  assert.ok(!toolNames(second.requests[0]).includes("old_tool"));
});

test("存下来的记忆只有对话,不带系统提示和工具表", async () => {
  const { state } = await turn({ steps: 1 });
  assert.deepEqual(state.map((message) => message.role), ["user", "assistant", "toolResult", "assistant"]);
});
