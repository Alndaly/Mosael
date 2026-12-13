/**
 * 提示缓存到底发出去了什么(ADR 0126 决定 2)—— 断言**真实请求体**,拦 fetch(和 thinking-wire 同一个做法)。
 *
 * 留多久来自模型设置(`provider.promptCache`),路由键是这段对话的 id(`promptCacheKey`)。
 * OpenAI 官方端点上，路由键落成 `prompt_cache_key`,长档落成 `prompt_cache_retention: "24h"`;「关」两样都不带。
 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "pi.prompt-cache.mjs");
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "pi.ts")],
  outfile,
  format: "esm",
  bundle: true,
  platform: "node",
  packages: "external",
  ignoreAnnotations: true,
});
const { runPiTurn, withPromptCache } = await import(pathToFileURL(outfile).href);

/** 跑一轮，把发往供应商的第一个请求体截下来。响应故意给个错，我们只要 body。 */
async function captureRequest({ promptCache, promptCacheKey }) {
  const original = globalThis.fetch;
  let captured = null;
  globalThis.fetch = async (_url, init) => {
    if (captured === null && init?.body) captured = JSON.parse(String(init.body));
    return new Response("nope", { status: 500, statusText: "stubbed" });
  };
  try {
    await runPiTurn(
      {
        systemPrompt: "s",
        prompt: "1+1",
        provider: { baseUrl: "https://api.openai.com/v1", apiKey: "k", promptCache },
        model: "gpt-5.4",
        tools: [],
        apiBase: "http://127.0.0.1:1",
        token: "t",
        promptCacheKey,
      },
      { onDelta: () => {}, onThinking: () => {}, onThinkingEnd: () => {}, onToolStart: () => {}, onToolEnd: () => {} },
    );
  } catch {
    // 供应商返回 500 —— 无所谓，请求体已经拿到了
  } finally {
    globalThis.fetch = original;
  }
  return captured;
}

test("自动:带这段对话的路由键，不要长档", async () => {
  const body = await captureRequest({ promptCacheKey: "session-1" });
  assert.equal(body.prompt_cache_key, "session-1");
  assert.equal(body.prompt_cache_retention, undefined);
});

test("长档:路由键 + 24h", async () => {
  const body = await captureRequest({ promptCache: "long", promptCacheKey: "session-1" });
  assert.equal(body.prompt_cache_key, "session-1");
  assert.equal(body.prompt_cache_retention, "24h");
});

test("关:路由键和时长都不带", async () => {
  const body = await captureRequest({ promptCache: "none", promptCacheKey: "session-1" });
  assert.equal(body.prompt_cache_key, undefined);
  assert.equal(body.prompt_cache_retention, undefined);
});

test("调用方自己给了的不覆盖;什么都没设就原样", () => {
  assert.deepEqual(withPromptCache({ cacheRetention: "none", sessionId: "own" }, { retention: "long", key: "k" }), {
    cacheRetention: "none",
    sessionId: "own",
  });
  assert.deepEqual(withPromptCache({ maxTokens: 5 }, {}), { maxTokens: 5 });
});
