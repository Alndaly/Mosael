/** 超长工具结果落盘(ADR 0126 决定 6):存全文、模型只看头尾 + result_id;存不下就原样给。 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "spill.test.mjs");
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "spill.ts")],
  outfile, format: "esm", bundle: true, platform: "node", packages: "external",
});
const { HEAD_CHARS, SPILL_CHARS, TAIL_CHARS, spillLargeResults, spillResult } = await import(pathToFileURL(outfile).href);

const textResult = (text, details = { data: { text } }) => ({ content: [{ type: "text", text }], details });
const memoryStore = () => {
  const saved = [];
  const store = async (text) => {
    saved.push(text);
    return { result_id: `r${saved.length}`, chars: text.length, lines: text.split("\n").length };
  };
  return { saved, store };
};

test("不超过门槛的结果原样返回,不存", async () => {
  const { saved, store } = memoryStore();
  const result = textResult("x".repeat(SPILL_CHARS));
  assert.equal(await spillResult(result, store), result);
  assert.equal(saved.length, 0);
});

test("超长的存全文,模型看到开头、结尾和 result_id;界面那份 details 不动、多一个 spilled", async () => {
  const { saved, store } = memoryStore();
  const text = `HEAD${"a".repeat(SPILL_CHARS * 2)}MIDDLE${"b".repeat(SPILL_CHARS)}TAIL`;
  const result = await spillResult(textResult(text), store);
  assert.deepEqual(saved, [text]);
  const seen = result.content[0].text;
  assert.ok(seen.startsWith("HEAD"));
  assert.ok(seen.includes("TAIL"));
  assert.ok(!seen.includes("MIDDLE"), "中间那段不进上下文");
  assert.ok(seen.includes('result_id="r1"') && seen.includes("read_tool_result"));
  assert.ok(seen.length < HEAD_CHARS + TAIL_CHARS + 1_000);
  assert.equal(result.details.data.text, text);
  assert.deepEqual(result.details.spilled, { result_id: "r1", chars: text.length, lines: 1 });
});

test("带图的结果只换文字,图片照旧跟在后面", async () => {
  const { store } = memoryStore();
  const image = { type: "image", data: "abc", mimeType: "image/png" };
  const result = await spillResult({ content: [{ type: "text", text: "y".repeat(SPILL_CHARS + 1) }, image], details: {} }, store);
  assert.equal(result.content.length, 2);
  assert.deepEqual(result.content[1], image);
});

test("存不下(后端报错)就原样给 —— 发送前那道闸照旧兜底", async () => {
  const result = textResult("z".repeat(SPILL_CHARS + 1));
  const failing = async () => {
    throw new Error("POST /api/agent/tool-results -> 500");
  };
  assert.equal(await spillResult(result, failing), result);
});

test("spillLargeResults 给每个工具都套上,名字和其余字段不变", async () => {
  const { saved, store } = memoryStore();
  const tool = { name: "list_jobs", label: "list_jobs", readOnly: true, execute: async () => textResult("q".repeat(SPILL_CHARS + 5)) };
  const [wrapped] = spillLargeResults([tool], store);
  assert.equal(wrapped.name, "list_jobs");
  assert.equal(wrapped.readOnly, true);
  const result = await wrapped.execute("call-1", {});
  assert.equal(saved.length, 1);
  assert.equal(result.details.spilled.result_id, "r1");
});
