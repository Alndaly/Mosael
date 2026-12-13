/**
 * `collectUsage` 的判据。
 *
 * 它决定后端是记**真实 token 用量**还是退回按字符数估算 —— 而估算值会直接进用量图表和费用统计。
 * 三条容易写错、且错了不会有人立刻发现的地方:
 *   1. 一轮可能有多条助手消息(每次工具调用都会触发后续 LLM 调用),必须累加而不是取最后一条;
 *   2. 一条都没读到时**不能硬报 0** —— 那会让后端以为拿到了真实用量而跳过估算,费用恒为 0,
 *      比估算更糟;
 *   3. cacheRead/cacheWrite 不能压平进 input:它们计价不同,压平会让费用偏高。
 *
 * 子智能体的账(ADR 0126 决定 1)用 `spentIn`:没读到就是空的 —— 子智能体没花钱就不该多出一条「估算」的账。
 *
 * 跑法:node agent-sidecar/test/usage.test.mjs
 */
import assert from "node:assert/strict";
import { mkdirSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

import { build } from "esbuild";

// 打包 src/usage.ts 再导入:和 sidecar 跑的是同一份源码(此前从 dist 里用正则抠函数体,函数一拆就抠不到了)。
const outdir = path.join(import.meta.dirname, "..", "dist");
mkdirSync(outdir, { recursive: true });
const outfile = path.join(outdir, "usage.test-build.mjs");
await build({
  entryPoints: [path.join(import.meta.dirname, "..", "src", "usage.ts")],
  outfile,
  format: "esm",
  bundle: true,
  platform: "node",
});
const { collectUsage, mergeUsage, spentIn } = await import(pathToFileURL(outfile).href);

const assistant = (usage) => ({ role: "assistant", usage });

// 1) 多条助手消息累加
{
  const out = collectUsage([
    assistant({ input: 100, output: 20, cacheRead: 0, cacheWrite: 0 }),
    { role: "user" },
    assistant({ input: 300, output: 50, cacheRead: 0, cacheWrite: 0 }),
  ]);
  assert.equal(out.input_tokens, 400, "多条助手消息应当累加 input");
  assert.equal(out.output_tokens, 70);
  assert.equal(out.total_tokens, 470);
  assert.equal(out.requests, 2);
}

// 2) 没有可用用量时退回 { requests: 1 },让后端去估算
{
  const out = collectUsage([{ role: "user" }, { role: "assistant" }]);
  assert.deepEqual(out, { requests: 1 }, "读不到用量时必须退回估算,不能硬报 0");
  assert.equal(out.input_tokens, undefined);
}

// 3) 缓存 token 单独记,不并进 input
{
  const out = collectUsage([assistant({ input: 10, output: 5, cacheRead: 900, cacheWrite: 40 })]);
  assert.equal(out.input_tokens, 10, "cacheRead 不能被并进 input(计价不同)");
  assert.equal(out.cache_read_tokens, 900);
  assert.equal(out.cache_write_tokens, 40);
}

// 4) 非助手消息不计入(工具结果也可能带 usage)
{
  const out = collectUsage([{ role: "tool", usage: { input: 999, output: 999 } }]);
  assert.deepEqual(out, { requests: 1 }, "非助手消息的 usage 不该被计入本轮");
}

// 5) 历史消息只用于上下文，不能重复记到本轮账单里
{
  const out = collectUsage(
    [
      assistant({ input: 10_000, output: 500 }),
      { role: "user" },
      assistant({ input: 300, output: 50 }),
    ],
    2,
  );
  assert.equal(out.input_tokens, 300, "本轮用量不能累计历史 assistant 的 usage");
  assert.equal(out.output_tokens, 50);
  assert.equal(out.requests, 1);
}

// 6) 子智能体那份:没读到用量就是空的,不退回估算;几个子智能体逐字段相加
{
  assert.deepEqual(spentIn([{ role: "user" }, { role: "assistant" }]), {}, "没花钱的子智能体不该多出一条估算的账");
  const total = mergeUsage(
    spentIn([assistant({ input: 100, output: 10, cacheRead: 50 })]),
    spentIn([assistant({ input: 7, output: 3 })]),
  );
  assert.deepEqual(total, { requests: 2, input_tokens: 107, output_tokens: 13, total_tokens: 120, cache_read_tokens: 50 });
}

console.log("PASS  collectUsage / spentIn 6 组断言全过");
