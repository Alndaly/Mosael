/** DSML 兜底:模型把工具调用写进正文时,解析成 toolCall、从流里扣掉、结束时让 Agent 照常执行。 */
import assert from "node:assert/strict";
import path from "node:path";

import { build } from "esbuild";

const root = path.join(import.meta.dirname, "..");
const outfile = path.join(root, "dist", "dsml.test.mjs");
await build({
  entryPoints: [path.join(root, "src", "dsml.ts")],
  outfile,
  bundle: true,
  platform: "node",
  format: "esm",
  external: ["@earendil-works/pi-ai"],
});
const { DsmlTextFilter, dsmlStream, normalizeDsmlMessage, parseDsml } = await import(new URL(`file://${outfile}`).href);

const C = `<｜｜​DSML｜｜ calls>
<｜｜​DSML｜｜ invoke name="analyze_asset">
<｜｜​DSML｜｜ parameter name="asset_id" string="true">a1</｜｜​DSML｜｜ parameter>
<｜｜​DSML｜｜ parameter name="question" string="true">这是什么？</｜｜​DSML｜｜ parameter>
</｜｜​DSML｜｜ invoke>
<｜｜​DSML｜｜ invoke name="analyze_asset">
<｜｜​DSML｜｜ parameter name="asset_id" string="true">a2</｜｜​DSML｜｜ parameter>
</｜｜​DSML｜｜ invoke>
</｜｜​DSML｜｜ calls>`;


// OMP 同款修复覆盖的两种坏形状:只有 invoke、没有 calls 外壳;V4 的 `tool_calls` 外壳。
const BARE = `<｜｜​DSML｜｜ invoke name="read">
<｜｜​DSML｜｜ parameter name="path" string="true">/tmp/a.md</｜｜​DSML｜｜ parameter>
</｜｜​DSML｜｜ invoke>`;
const bare = parseDsml(BARE);
assert.equal(bare.calls.length, 1);
assert.equal(bare.calls[0].name, "read");
assert.equal(bare.calls[0].arguments.path, "/tmp/a.md");
const toolCalls = parseDsml(`<｜｜​DSML｜｜ tool_calls>${BARE}</｜｜​DSML｜｜ tool_calls>`);
assert.equal(toolCalls.calls.length, 1);
const bareFilter = new DsmlTextFilter();
assert.equal(bareFilter.push(`前${BARE}后`) + bareFilter.flush(), "前后");

const parsed = parseDsml(`先说一句。\n${C}\n最后一句。`);
assert.equal(parsed.calls.length, 2);
assert.equal(parsed.calls[0].name, "analyze_asset");
assert.deepEqual(parsed.calls[0].arguments, { asset_id: "a1", question: "这是什么？" });
assert.equal(parsed.calls[1].arguments.asset_id, "a2");
assert(parsed.text.includes("先说一句") && parsed.text.includes("最后一句"));

const filter = new DsmlTextFilter();
let shown = "";
for (let at = 0; at < `前${C}后`.length; at += 3) shown += filter.push(`前${C}后`.slice(at, at + 3));
shown += filter.flush();
assert.equal(shown, "前后", "DSML 不能漏到正文流里");

const base = (content, stopReason = "stop") => ({
  role: "assistant", content, stopReason, timestamp: Date.now(),
  api: "openai-completions", provider: "mosael", model: "m",
  usage: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
});
const normalized = normalizeDsmlMessage(base([{ type: "text", text: `前${C}后` }]));
assert.equal(normalized.stopReason, "toolUse");
assert.deepEqual(normalized.content.map((one) => one.type), ["text", "toolCall", "toolCall", "text"]);

const events = [
  { type: "start", partial: base([]) },
  { type: "text_delta", contentIndex: 0, delta: `前${C.slice(0, 20)}`, partial: base([{ type: "text", text: "前" }]) },
  { type: "text_delta", contentIndex: 0, delta: `${C.slice(20)}后`, partial: base([{ type: "text", text: "前后" }]) },
  { type: "done", reason: "stop", message: base([{ type: "text", text: `前${C}后` }]) },
];
const fake = {
  async *[Symbol.asyncIterator]() { for (const event of events) yield event; },
  async result() { return events.at(-1).message; },
};
const stream = dsmlStream(fake);
let visible = "";
let done;
for await (const event of stream) {
  if (event.type === "text_delta") visible += event.delta;
  if (event.type === "done") done = event.message;
}
assert.equal(visible, "前后");
assert.equal(done.stopReason, "toolUse");
assert.equal(done.content.filter((one) => one.type === "toolCall").length, 2);
console.log("dsml: ok");

// 端到端:pi 的 Agent 必须真的执行 DSML 里解析出的工具,而不是把它当正文收尾。
{
  const { Agent } = await import("@earendil-works/pi-agent-core");
  const calls = [];
  let request = 0;
  const spec = {
    name: "analyze_asset", label: "分析素材",
    description: "分析一张素材",
    parameters: { type: "object", properties: { asset_id: { type: "string" }, question: { type: "string" } }, required: ["asset_id"] },
    readOnly: true,
    execute: async (_id, args) => { calls.push(args); return { content: [{ type: "text", text: "你看的是一张面包照片" }] }; },
  };
  const model = { id: "m", name: "m", api: "openai-completions", provider: "mosael", baseUrl: "", input: ["text"], cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: 100000, maxTokens: 4096 };
  const streamFn = () => {
    request += 1;
    if (request === 1) {
      const message = base([{ type: "text", text: `先看两张。\n${C}` }]);
      const events = [
        { type: "start", partial: base([]) },
        { type: "text_delta", contentIndex: 0, delta: `先看两张。\n${C}`, partial: message },
        { type: "done", reason: "stop", message },
      ];
      return dsmlStream({ async *[Symbol.asyncIterator]() { for (const event of events) yield event; }, async result() { return message; } });
    }
    const answer = base([{ type: "text", text: "分析完了。" }]);
    const events = [
      { type: "start", partial: base([]) },
      { type: "text_delta", contentIndex: 0, delta: "分析完了。", partial: answer },
      { type: "done", reason: "stop", message: answer },
    ];
    return dsmlStream({ async *[Symbol.asyncIterator]() { for (const event of events) yield event; }, async result() { return answer; } });
  };
  const agent = new Agent({
    initialState: { systemPrompt: "test", model, tools: [spec], messages: [], thinkingLevel: "off" },
    streamFn,
  });
  await agent.prompt("开始");
  assert.equal(calls.length, 2, "两个 DSML 调用都要真的执行");
  assert.equal(calls[0].asset_id, "a1");
  assert.equal(calls[1].asset_id, "a2");
  console.log("dsml-agent: ok");
}
