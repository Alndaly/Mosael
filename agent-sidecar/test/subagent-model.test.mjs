/**
 * 子智能体用人在设置里定的模型与思考档,花掉的另报一份(ADR 0126 决定 1)。
 *
 * 两个假上游:主对话一个、子智能体一个。断言**真实请求**:
 *   1. 设了模型:子智能体的请求打到它自己的连接上、用它自己的模型名、带它自己的思考档;主对话一个都没收到子智能体的请求;
 *   2. 没设模型:子智能体跟随这一轮的模型(同一个上游),思考档照设置;
 *   3. 两种情况下,子智能体花掉的都作为 `subagentUsage` 交回来,且**不并进**主对话的 `usage`(账要记在实际用的模型上);
 *   4. 子智能体的模型建不起来:这次派发失败、主智能体读到原因,这一轮照常结束。
 *
 * 跑法:node agent-sidecar/test/subagent-model.test.mjs
 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "pi.subagent-model.mjs");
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

/** 一个假的 OpenAI 兼容上游。主智能体第一次请求派一个子智能体(wait=true),之后作答;子智能体直接给结论。 */
async function upstream(tokens) {
  const requests = [];
  const server = http.createServer((req, res) => {
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      const parsed = JSON.parse(body || "{}");
      const isSubagent = String(parsed.messages?.[0]?.content ?? "").includes("子智能体");
      requests.push({ isSubagent, model: parsed.model, reasoningEffort: parsed.reasoning_effort });
      const sawTool = (parsed.messages ?? []).some((m) => m.role === "tool");
      res.writeHead(200, { "Content-Type": "text/event-stream" });
      const chunk = (delta, finish = null) =>
        res.write(
          `data: ${JSON.stringify({
            id: "c",
            object: "chat.completion.chunk",
            created: 0,
            model: parsed.model,
            choices: [{ index: 0, delta, finish_reason: finish }],
            ...(finish ? { usage: { prompt_tokens: tokens, completion_tokens: 10, total_tokens: tokens + 10 } } : {}),
          })}\n\n`,
        );
      if (!isSubagent && !sawTool) {
        chunk({ role: "assistant", tool_calls: [{ index: 0, id: "d1", type: "function", function: { name: "run_subagent", arguments: JSON.stringify({ task: "看一遍素材", wait: true }) } }] });
        chunk({}, "tool_calls");
      } else {
        chunk({ role: "assistant", content: isSubagent ? "结论:素材 a1 最适合做片头。" : "子智能体说 a1 最适合。" });
        chunk({}, "stop");
      }
      res.end("data: [DONE]\n\n");
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  return {
    requests,
    baseUrl: `http://127.0.0.1:${server.address().port}/v1`,
    close: () => {
      server.closeAllConnections();
      server.close();
    },
  };
}

const HANDLERS = { onDelta: () => {}, onThinking: () => {}, onThinkingEnd: () => {}, onToolStart: () => {}, onToolEnd: () => {} };
/** 认得出 reasoning_effort 的连接(后端查证过才会给 thinkingLevelMap)。 */
const THINKS = { reasoning: true, thinkingLevelMap: { off: null, low: "low", medium: "medium", high: "high" } };

function turn(main, subagent, toolResults) {
  return runPiTurn(
    {
      systemPrompt: "s",
      prompt: "哪个素材适合做片头",
      provider: { baseUrl: main.baseUrl, apiKey: "k", contextWindow: 64_000, maxOutputTokens: 4096 },
      model: "main-model",
      tools: [],
      apiBase: "http://127.0.0.1:1",
      token: "t",
      thinkingLevel: "off",
      promptCacheKey: "session-1",
      subagent,
    },
    { ...HANDLERS, onToolEnd: (_id, result) => toolResults?.push(result) },
  );
}

test("设了模型:子智能体打到它自己的连接、用它自己的模型和思考档,花掉的另报一份", async () => {
  const main = await upstream(1000);
  const cheap = await upstream(100);
  try {
    const result = await turn(main, {
      provider: { baseUrl: cheap.baseUrl, apiKey: "k2", contextWindow: 64_000, maxOutputTokens: 4096, ...THINKS },
      model: "cheap-model",
      thinkingLevel: "high",
    });
    assert.equal(result.errorMessage, undefined, result.errorMessage);
    assert.ok(main.requests.every((one) => !one.isSubagent), "子智能体的请求不该打到主对话的连接上");
    const sub = cheap.requests.filter((one) => one.isSubagent);
    assert.equal(sub.length, 1, `子智能体应当在自己的连接上请求一次,实际 ${JSON.stringify(cheap.requests)}`);
    assert.equal(sub[0].model, "cheap-model");
    assert.equal(sub[0].reasoningEffort, "high", "子智能体的思考档要照设置发出去");
    assert.deepEqual(result.subagentUsage, { requests: 1, input_tokens: 100, output_tokens: 10, total_tokens: 110 });
    assert.equal(result.usage.input_tokens, 2000, "主对话的用量只算主对话的两次请求,不能并进子智能体的");
  } finally {
    main.close();
    cheap.close();
  }
});

test("没设模型:子智能体跟随这一轮的模型,思考档照设置", async () => {
  const main = await upstream(1000);
  try {
    const result = await runPiTurn(
      {
        systemPrompt: "s",
        prompt: "哪个素材适合做片头",
        provider: { baseUrl: main.baseUrl, apiKey: "k", contextWindow: 64_000, maxOutputTokens: 4096, ...THINKS },
        model: "main-model",
        tools: [],
        apiBase: "http://127.0.0.1:1",
        token: "t",
        thinkingLevel: "off",
        subagent: { provider: null, model: null, thinkingLevel: "medium" },
      },
      HANDLERS,
    );
    assert.equal(result.errorMessage, undefined, result.errorMessage);
    const sub = main.requests.filter((one) => one.isSubagent);
    assert.equal(sub.length, 1);
    assert.equal(sub[0].model, "main-model");
    assert.equal(sub[0].reasoningEffort, "medium");
    assert.equal(main.requests.find((one) => !one.isSubagent).reasoningEffort, undefined, "主对话的思考档不受子智能体那格影响");
    assert.equal(result.subagentUsage.input_tokens, 1000);
  } finally {
    main.close();
  }
});

test("一个子智能体都没派:不报 subagentUsage", async () => {
  const main = await upstream(1000);
  try {
    // 主对话这次直接作答:上游看见工具结果才作答,所以给它一段已经派过的历史不现实 —— 换成一个不派的上游。
    const quiet = http.createServer((req, res) => {
      req.resume();
      req.on("end", () => {
        res.writeHead(200, { "Content-Type": "text/event-stream" });
        res.write(`data: ${JSON.stringify({ id: "c", object: "chat.completion.chunk", created: 0, model: "m", choices: [{ index: 0, delta: { role: "assistant", content: "好" }, finish_reason: "stop" }] })}\n\n`);
        res.end("data: [DONE]\n\n");
      });
    });
    await new Promise((resolve) => quiet.listen(0, "127.0.0.1", resolve));
    const result = await turn({ baseUrl: `http://127.0.0.1:${quiet.address().port}/v1` }, undefined);
    quiet.close();
    assert.equal(result.errorMessage, undefined, result.errorMessage);
    assert.equal(result.subagentUsage, undefined);
  } finally {
    main.close();
  }
});

test("子智能体的模型建不起来:这次派发失败、原因交给主智能体,这一轮照常结束", async () => {
  const main = await upstream(1000);
  const toolResults = [];
  try {
    const result = await turn(
      main,
      // 订阅连接要的凭据存储连不上后端(apiBase 是个死地址),模型建不起来。
      { provider: { baseUrl: "", apiKey: "", piProvider: "no-such-provider" }, model: "ghost", thinkingLevel: "off" },
      toolResults,
    );
    assert.equal(result.errorMessage, undefined, `主对话不该跟着失败:${result.errorMessage}`);
    const dispatched = JSON.stringify(toolResults);
    assert.match(dispatched, /"ok": ?false/, `派发结果应当是失败,实际 ${dispatched}`);
    assert.equal(result.subagentUsage, undefined, "一次都没调成就没有账");
  } finally {
    main.close();
  }
});
